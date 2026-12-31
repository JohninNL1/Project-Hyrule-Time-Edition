"""Require a complete native PS5 shader-selection proof before release publication."""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
FILE='selection-coverage.json'
POLICIES={'ps5-canonical-v1','ps5-strict-capture-off-v1'}
SMALL=('programs.manifest','driver.manifest','driver.manifest.json','known_states.bin',
       'hyrule_programs.zst.idx','hyrule_programs.meta.bin','hyrule_programs.meta.idx',
       'hyrule_driver.pack.idx','records.manifest','hyrule_programs.records.sha256','hyrule_driver.records.sha256')


def require(value,reason):
 if not value:raise ValueError('selection coverage: '+reason)


def sha(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def record(path):
 path=Path(path);require(path.is_file() and not path.is_symlink(),'missing or redirected input '+path.name)
 return {'size':path.stat().st_size,'sha256':sha(path)}


# Selection proof contract. Schema 2 adds compute search coverage: every compute base the runtime
# global-table path can reach (gpu/vk/global_table_eligibility.h) carries a prepared twin. Schema 1
# proofs predate that check and passed packages that exit on PS5, so they are not accepted.
SCHEMA=2
NATIVE_SCHEMA=2


def record_classes(kinds):
 return {'compute':sum(bool(kind&1) and not kind&64 for kind in kinds),
         'search':sum(bool(kind&32) and not kind&64 for kind in kinds),
         'compute_search':sum(kind&33==33 and not kind&64 for kind in kinds),
         'variants':sum(not kind&32 and not kind&64 for kind in kinds),
         'substituted':sum(bool(kind&64) for kind in kinds)}


def matching_policy(env):
 on=lambda name:env.get(name,'').strip().lower() not in ('','0','false','off','no')
 capture=env.get('RX_VK_CAPTURE')
 number=re.match(r'^\s*([+-]?\d+)',capture or '')
 strict=on('RX_VK_HANDLES_LIVE') or on('RX_VK_REGISTER_AT_ONCE') or (capture is not None and (int(number[1]) if number else 0)==0)
 return 'ps5-strict-capture-off-v1' if strict else 'ps5-canonical-v1'


def environment(profile):
 clean=runpy.run_path(str(ROOT/'ps5/offline_driver.py'))['clean_environment']()
 env={k:v for k,v in clean.items() if not k.startswith(('RX_','HOS_','EDEN_','HYRULE_'))}
 for line in Path(profile).read_text().splitlines():
  line=line.strip()
  if line and not line.startswith('#') and '=' in line:
   key,value=line.split('=',1);env[key]=value
 env.update(RX_VK_GP_LAYOUT='ps5',RX_VK_PROGRAM_CACHE_ZSTD='1',RX_VK_GPL='1')
 return env


def builder():
 path=ROOT/'nx2/build_prepared_selection_check.py'
 spec=importlib.util.spec_from_file_location('prepared_selection_builder',path)
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module


def validated_builder():
 # Standalone certification must refresh the reader/translator objects just as
 # fresh preparation does; hashing stale objects is not source validation.
 clean=runpy.run_path(str(ROOT/'ps5/offline_driver.py'))['clean_environment']()
 subprocess.run([sys.executable,'-I','-B',str(ROOT/'nx2/build_offline_bank.py'),'--jobs','2'],
                cwd=ROOT,env=clean,check=True,stdout=sys.stderr)
 return builder()


def reference_provenance(seed,requests,plans,rows,target):
 plans,rows=Path(plans),Path(rows)
 require(plans.parent.resolve()==rows.parent.resolve(),'reference files have different origins')
 try:data=json.loads((plans.parent/'complete.json').read_text())
 except (OSError,ValueError) as error:raise ValueError('selection coverage: reference producer proof is required') from error
 identity=data.get('identity',{})
 source=runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT)
 require(identity.get('schema')==3 and identity.get('seed_sha256')==sha(seed) and
         identity.get('requests_sha256')==sha(requests) and identity.get('producer_source_sha256')==source and
         identity.get('translator')==target['translator_stamp'] and identity.get('target_cache_stamp')==target['cache_stamp'] and
         identity.get('metadata_wire_version')==2 and identity.get('profile')=='handle-tables-off-reference-only' and
         re.fullmatch('[0-9a-f]{64}',identity.get('producer_binary_sha256','')) and
         data.get('plans_sha256')==sha(plans) and data.get('rows_sha256')==sha(rows),'reference plan provenance differs')
 return data


@contextmanager
def classified_sources(requests,env):
 api=runpy.run_path(str(ROOT/'ps5/state_provenance.py'))
 exporter=ROOT/'work/startup-driver/offline_driver_cache'
 icd=ROOT/'work/ps5-offline-driver/build/src/amd/vulkan/libvulkan_radeon.so'
 require(exporter.is_file() and icd.is_file(),'pinned state exporter and host ICD are required')
 with tempfile.TemporaryDirectory(prefix='selection-provenance-') as temp:
  flags,proof=Path(temp)/'flags.bin',Path(temp)/'proof.json'
  settings=dict(env,RADV_DEBUG='nongg',MESA_SHADER_CACHE_DISABLE='true')
  data=api['generate'](requests,flags,proof,exporter=exporter,icd=icd,env=settings)
  yield flags,data


def validate_classification(data,requests_sha256,count):
 api=runpy.run_path(str(ROOT/'ps5/state_provenance.py'))
 product=api['shipped_product'](ROOT)
 with tempfile.TemporaryDirectory(prefix='selection-provenance-') as temp:
  flags,proof=Path(temp)/'flags.bin',Path(temp)/'proof.json'
  flags.write_bytes(product.flags);proof.write_text(json.dumps(data))
  return api['validate_sealed'](flags,proof,requests_sha256=requests_sha256,count=count)


def inputs(directory,seed,profile,target,*,scope='map'):
 directory=Path(directory);manifest=dict(line.split(' ',1) for line in (directory/'programs.manifest').read_text().splitlines() if ' ' in line)
 driver=json.loads((directory/'driver.manifest.json').read_text())
 with Path(seed).open('rb') as stream:header=stream.read(16)
 require(header[:8]==b'HKSEED01' and len(header)==16,'invalid seed header')
 programs,stages=struct.unpack('<II',header[8:])
 require(programs==int(manifest['seed_programs']) and stages==int(manifest['seed_stages']),'seed inventory differs')
 env=environment(profile)
 state=record(directory/'known_states.bin')
 require(state['size']==16+544*driver['coverage']['known_expected'],'incomplete known-state inventory')
 expected={'states':driver['coverage']['known_expected'],'seed':programs,'records':int(manifest['records']),
           'scope':scope,'cache_stamp':target['cache_stamp'],'translator_stamp':target['translator_stamp'],'matching_policy':matching_policy(env)}
 index=(directory/'hyrule_programs.zst.idx').read_bytes()
 require(len(index)==16+20*expected['records'],'program index count differs')
 kinds=[kind for _,_,kind in struct.iter_unpack('<QQI',index[16:])]
 expected.update(record_classes(kinds))
 with (directory/'hyrule_driver.pack.idx').open('rb') as stream:catalog=stream.read(24)
 require(len(catalog)==24 and catalog[:8]==b'OBDIX001','driver catalog header differs')
 expected['driver']=struct.unpack_from('<Q',catalog,16)[0]
 origins=runpy.run_path(str(ROOT/'ps5/state_provenance.py'))['shipped_product'](ROOT)
 require(len(origins.graphics)==expected['states'],'source classification inventory differs')
 expected['recipes']=sum(kind==1 for kind in origins.flags[16:])
 identity={'target':target,'expected':expected,'files':{name:record(directory/name) for name in SMALL},
           'seed':{'size':Path(seed).stat().st_size,'sha256':manifest['seed_sha256']},
           'payloads':{name:{'size':(directory/name).stat().st_size,'sha256':digest} for name,digest in
                       [('hyrule_programs.zst.bin',manifest['bank_sha256']),('hyrule_driver.pack',driver['files']['hyrule_driver.pack']['sha256'])]},
           'known_state_sources_sha256':runpy.run_path(str(ROOT/'ps5/prepared_cache.py'))['known_state_identity'](ROOT)}
 return identity,expected,env


def check_result(result,expected,*,scope=None):
 scope=expected.get('scope','all') if scope is None else scope
 require(result.get('schema')==NATIVE_SCHEMA and result.get('complete') is True and result.get('failed')==0,'native validation is incomplete or failed')
 require(result.get('scope')==scope,'native check has the wrong scope')
 for name in ('cache_stamp','translator_stamp','matching_policy'):
  require(result.get(name)==expected[name],'native '+name+' differs')
 for key,name in (('seed','seed'),):
  require(type(result.get(name+'_expected')) is int and result[name+'_expected']==expected[key] and result.get(name+'_checked')==expected[key],name+' inventory is incomplete')
 require(result.get('states_expected')==expected['states'],'historical state inventory differs')
 if scope in ('map','map-programs'):
  for field,count in [('maps',expected['states']),('variants',expected['variants'])]:
   require(result.get(field+'_expected')==count and result.get(field+'_checked')==count,field+' inventory is incomplete')
  require(result.get('capture_match_failures')==0,'a known captured binding has no compatible shader')
 else:require(result.get('states_checked')==expected['states'],'captured state inventory is incomplete')
 require(result.get('records_checked')==expected['records'],'program record inventory is incomplete')
 for name in ('compute','substituted','driver'):
  if scope in ('programs','map-programs') and name=='driver':continue
  require(type(result.get(name+'_checked')) is int and result[name+'_checked']==expected[name],name+' inventory is incomplete')
 require(type(result.get('search_records_checked')) is int and result['search_records_checked']==expected['search'],'search record inventory is incomplete')
 # The native checker counts the compute bases the runtime table path can reach, from their own
 # metadata; each needs exactly one prepared twin, and the bank holds no other compute twin.
 reachable=result.get('compute_search_expected')
 require(type(reachable) is int and result.get('compute_search_checked')==reachable,'a reachable compute program has no prepared search twin')
 require(reachable==expected['compute_search'],'compute search records differ from the reachable compute programs')
 if 'recipes' in expected:
  for kind,count in [('recipe',expected['recipes']),('captured',expected['states']-expected['recipes'])]:
   require(result.get(kind+'_expected')==count,kind+' state inventory differs')
   if kind=='captured' and scope in ('map','map-programs'):
    checked,unresolved=result.get('captured_checked'),result.get('capture_unresolved')
    require(type(checked) is int and type(unresolved) is int and checked>=0 and unresolved>=0 and checked+unresolved==count,
            'historical binding gaps are not fully accounted for')
   else:require(result.get(kind+'_checked')==count,kind+' state inventory is incomplete')
  require(result.get('states_checked')==result['recipe_checked']+result['captured_checked'],'historical coverage totals differ')


def preflight(directory,seed,profile,target_identity,*,requests,plans,rows):
 """Check every mapping before starting expensive driver preparation."""
 directory=Path(directory);module=validated_builder();tool=module.build()
 manifest=dict(line.split(' ',1) for line in (directory/'programs.manifest').read_text().splitlines() if ' ' in line)
 with Path(requests).open('rb') as stream:header=stream.read(16)
 require(len(header)==16 and header[:8]==b'OBSTATE1','invalid source requests')
 states=struct.unpack_from('<Q',header,8)[0]
 require(Path(requests).stat().st_size==16+528*states,'incomplete source requests')
 index=(directory/'hyrule_programs.zst.idx').read_bytes()
 require(len(index)==16+20*int(manifest['records']),'program index differs')
 kinds=[kind for _,_,kind in struct.iter_unpack('<QQI',index[16:])]
 env=environment(profile)
 reference_provenance(seed,requests,plans,rows,target_identity)
 expected={'states':states,'seed':int(manifest['seed_programs']),'records':int(manifest['records']),'driver':0,
           'cache_stamp':target_identity['cache_stamp'],'translator_stamp':target_identity['translator_stamp'],
           'matching_policy':matching_policy(env),'scope':'map-programs',**record_classes(kinds)}
 with tempfile.TemporaryDirectory(prefix='selection-seed-',dir=directory.parent) as temp, classified_sources(requests,env) as (flags,origin):
  expected['recipes']=origin['coverage']['plain_recipe']
  (Path(temp)/'hyrule_shaders.bin').symlink_to(Path(seed).resolve())
  proc=subprocess.run([str(tool),str(directory.resolve()),str(Path(temp)),str(Path(requests).resolve()),
                       str(Path(plans).resolve()),str(Path(rows).resolve()),'--map-only','--program-only','--state-provenance',str(flags)],
                      env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 (directory/'selection-preflight.log').write_text(proc.stderr)
 candidates=[line for line in proc.stdout.splitlines() if line.startswith('{')]
 try:result=json.loads(candidates[-1])
 except (ValueError,IndexError) as error:raise ValueError('selection coverage: preflight produced no report') from error
 (directory/'selection-preflight.json').write_text(json.dumps(result,indent=2)+'\n')
 require(proc.returncode==0,'program mappings failed before driver preparation; inspect selection-preflight.log')
 check_result(result,expected)
 return result


def generate(directory,seed,profile,target_identity,*,requests,plans,rows,scope='map'):
 directory=Path(directory);module=validated_builder();tool=module.build();before=module.source_identity()
 require(scope in ('map','all'),'unsupported release coverage scope')
 identity,expected,env=inputs(directory,seed,profile,target_identity,scope=scope)
 source_files={name:record(path) for name,path in [('requests',requests),('plans',plans),('rows',rows)]}
 reference=reference_provenance(seed,requests,plans,rows,target_identity)
 with Path(requests).open('rb') as stream:header=stream.read(16)
 require(header==b'OBSTATE1'+struct.pack('<Q',expected['states']) and Path(requests).stat().st_size==16+528*expected['states'],'source request inventory differs')
 proof=json.loads(module.PROOF.read_text());require(proof['sources_sha256']==before and proof['executable_sha256']==sha(tool),'checker build proof differs')
 with tempfile.TemporaryDirectory(prefix='selection-seed-',dir=directory.parent) as temp, classified_sources(requests,env) as (flags,origin):
  (Path(temp)/'hyrule_shaders.bin').symlink_to(Path(seed).resolve())
  proc=subprocess.run([str(tool),str(directory.resolve()),str(Path(temp)),str(Path(requests).resolve()),str(Path(plans).resolve()),str(Path(rows).resolve()),'--state-provenance',str(flags),*(['--map-only'] if scope=='map' else [])],
                      env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 (directory/'selection-coverage.log').write_text(proc.stderr)
 candidates=[line for line in proc.stdout.splitlines() if line.startswith('{')]
 try:result=json.loads(candidates[-1])
 except (ValueError,IndexError) as error:raise ValueError('selection coverage: native checker produced no report; inspect selection-coverage.log') from error
 if proc.returncode or not result.get('complete'):
  (directory/'selection-coverage.failure.json').write_text(json.dumps(result,indent=2)+'\n')
  raise ValueError('selection coverage: native check failed; inspect selection-coverage.log and selection-coverage.failure.json')
 check_result(result,expected)
 require(module.source_identity()==before and sha(tool)==proof['executable_sha256'],'checker changed during validation')
 require(inputs(directory,seed,profile,target_identity,scope=scope)[0]==identity,'prepared inputs changed during validation')
 require(all(record(path)==source_files[name] for name,path in [('requests',requests),('plans',plans),('rows',rows)]),'captured/reference inputs changed during validation')
 data={'schema':SCHEMA,'complete':True,'identity':identity,'native':result,'checker':proof,'sources':source_files,
       'reference':reference,'state_provenance':origin}
 temporary=directory/(FILE+'.tmp');temporary.write_text(json.dumps(data,sort_keys=True,indent=2)+'\n');temporary.chmod(0o666);temporary.replace(directory/FILE)
 return data


def validate(directory,seed,profile,target_identity):
 directory=Path(directory)
 try:data=json.loads((directory/FILE).read_text())
 except (OSError,ValueError) as error:raise ValueError('complete selection coverage proof is required') from error
 require(data.get('schema')==SCHEMA and data.get('complete') is True,'missing complete native proof (schema 1 proofs predate compute search coverage)')
 scope=data.get('identity',{}).get('expected',{}).get('scope')
 require(scope in ('map','all'),'release proof has no supported scope')
 identity,expected,_=inputs(directory,seed,profile,target_identity,scope=scope)
 require(data.get('identity')==identity,'proof names different prepared inputs or runtime policy')
 check_result(data.get('native',{}),expected)
 proof=data.get('checker',{});module=builder()
 require(proof.get('schema')==1 and proof.get('sources_sha256')==module.source_identity(),'native checker sources changed; rerun validation')
 require(proof.get('translator_stamp')==target_identity['translator_stamp'],'native translator differs')
 for name in ('requests','plans','rows'):
  entry=data.get('sources',{}).get(name,{})
  require(type(entry.get('size')) is int and entry['size']>16 and re.fullmatch('[0-9a-f]{64}',entry.get('sha256','')),'reference provenance is incomplete')
 validate_classification(data.get('state_provenance'),data['sources']['requests']['sha256'],expected['states'])
 reference=data.get('reference',{});ref=reference.get('identity',{})
 require(reference.get('plans_sha256')==data['sources']['plans']['sha256'] and
         reference.get('rows_sha256')==data['sources']['rows']['sha256'] and
         ref.get('requests_sha256')==data['sources']['requests']['sha256'] and
         ref.get('seed_sha256')==identity['seed']['sha256'] and ref.get('target_cache_stamp')==target_identity['cache_stamp'] and
         ref.get('translator')==target_identity['translator_stamp'] and
         ref.get('producer_source_sha256')==runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT),
         'reference producer evidence differs from the selection proof')
 return data


def main():
 parser=argparse.ArgumentParser(description=__doc__)
 for name in ('directory','seed','profile','target-identity','requests','plans','rows'):parser.add_argument('--'+name,required=True,type=Path)
 args=vars(parser.parse_args());args['target_identity']=json.loads(args['target_identity'].read_text());print(json.dumps(generate(**args),sort_keys=True))

if __name__=='__main__':main()
