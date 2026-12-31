"""Prepare the entire owner seed in resumable validated CPU shards; never publishes partial completion."""
import argparse,collections,concurrent.futures,ctypes,hashlib,json,os,pathlib,re,shutil,struct,subprocess,sys,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'nx2'));import translator_files
import merge_program_banks
import program_bank_metadata
from offline_build_inputs import producer_identity

def digest(path):
 h=hashlib.sha256()
 with open(path,'rb') as f:
  while b:=f.read(4<<20):h.update(b)
 return h.hexdigest()

def reference_identity(seed,requests,tool,source,target):
 return {'schema':3,'seed_sha256':digest(seed),'requests_sha256':digest(requests),'producer_source_sha256':producer_identity(ROOT),'producer_binary_sha256':digest(tool),'translator':source,'target_cache_stamp':target['cache_stamp'],'metadata_wire_version':target['metadata_wire_version'],'profile':'handle-tables-off-reference-only'}

def reference_keys(plans,rows,requests):
 raw=pathlib.Path(requests).read_bytes()
 if len(raw)<16 or raw[:8]!=b'OBSTATE1':raise ValueError('invalid state requests')
 count=struct.unpack_from('<Q',raw,8)[0]
 if len(raw)!=16+528*count:raise ValueError('incomplete state requests')
 keys=[]
 with pathlib.Path(plans).open('rb') as f:
  header=f.read(16)
  if len(header)!=16 or header[:8]!=b'OBPLAN01':raise ValueError('invalid reference plans')
  n=struct.unpack_from('<Q',header,8)[0]
  if n>1000000:raise ValueError('reference plan count exceeds bounds')
  for _ in range(n):
   size=f.read(8)
   if len(size)!=8:raise ValueError('incomplete reference plan')
   size=struct.unpack('<Q',size)[0]
   if size<24 or size>16<<20:raise ValueError('reference plan size invalid')
   payload=f.read(size)
   if len(payload)!=size:raise ValueError('incomplete reference plan')
   key=struct.unpack_from('<Q',payload)[0]
   if not key:raise ValueError('reference program key missing')
   keys.append(key)
  if f.read(1):raise ValueError('unexpected reference plan tail')
 mapping=pathlib.Path(rows).read_bytes()
 if len(mapping)!=16+16*count or mapping[:8]!=b'OBPROWS1' or struct.unpack_from('<Q',mapping,8)[0]!=count:raise ValueError('reference rows differ from requests')
 expected={}
 for i in range(count):
  row,plan=struct.unpack_from('<QQ',mapping,16+16*i)
  if row!=i or plan>=len(keys):raise ValueError('invalid reference row association')
  request=raw[16+528*i:16+528*(i+1)];key=keys[plan]
  if request in expected and expected[request]!=key:raise ValueError('duplicate request has inconsistent reference key')
  expected[request]=key
 return expected

def admit_reference(plans,rows,requests,expected_identity):
 plans,rows=pathlib.Path(plans),pathlib.Path(rows)
 if plans.parent.resolve()!=rows.parent.resolve():raise ValueError('reference plan and rows must share provenance')
 proof=json.loads((plans.parent/'complete.json').read_text())
 if proof.get('identity')!=expected_identity or proof.get('plans_sha256')!=digest(plans) or proof.get('rows_sha256')!=digest(rows):raise ValueError('reference provenance is stale, mismatched or corrupt; regenerate with the current owner seed, requests and target')
 return reference_keys(plans,rows,requests)

def admit_known_part(part,semantic_identity):
 part=pathlib.Path(part);proof=json.loads((part/'verified.json').read_text())
 if proof.get('semantic_identity')!=semantic_identity or proof.get('bank_sha256')!=digest(part/'cache/hyrule_programs.zst.bin') or proof.get('index_sha256')!=digest(part/'cache/hyrule_programs.zst.idx') or proof.get('known_sha256')!=digest(part/'known_states.bin'):raise ValueError('known-state part is stale, unverified or corrupt: '+str(part))
 return proof

def known_coverage(requests,parts,output,expected_keys):
 """Every exported graphics state must occur exactly once in the actual translated mapping."""
 raw=pathlib.Path(requests).read_bytes()
 if len(raw)<16 or raw[:8]!=b'OBSTATE1':raise ValueError('invalid resolved state requests')
 count=struct.unpack_from('<Q',raw,8)[0]
 if len(raw)!=16+528*count:raise ValueError('incomplete resolved state requests')
 expected=collections.Counter(raw[16+n*528:16+(n+1)*528] for n in range(count));actual=collections.Counter();records=[]
 for folder in parts:
  data=(pathlib.Path(folder)/'known_states.bin').read_bytes()
  if len(data)<16 or data[:8]!=b'OBKNOWN1':raise ValueError('known state mapping is missing')
  n=struct.unpack_from('<Q',data,8)[0]
  if len(data)!=16+n*544:raise ValueError('known state mapping is incomplete')
  for offset in range(16,len(data),544):
   row=data[offset:offset+544];key,variant=struct.unpack_from('<QQ',row)
   if key!=expected_keys.get(row[16:]):raise ValueError('known state resolved to a different shader program than the current engine reference')
   actual[row[16:]]+=1;records.append(row)
 if actual!=expected:raise ValueError('known graphics states are missing, duplicated or changed')
 with pathlib.Path(output).open('wb') as f:
  f.write(b'OBKNOWN1'+struct.pack('<Q',count))
  for row in records:f.write(row)
 return count

def finalize(seed,coverage,known_parts,requests,prepared,tool,env,expected_keys):
 semantic_identity=coverage.get('semantic_known_preparation')
 if not semantic_identity:raise ValueError('known-state preparation provenance is required')
 for part in known_parts:admit_known_part(part,semantic_identity)
 prepared=pathlib.Path(prepared);stage=prepared.with_name(prepared.name+'.stage')
 if stage.exists():shutil.rmtree(stage)
 stage.mkdir(parents=True)
 roots=[pathlib.Path(coverage['root'])/f"shard-{row['lo']:05d}-{row['hi']:05d}" for row in coverage['shards']]
 for folder in [*roots,*map(pathlib.Path,known_parts)]:
  with (folder/'final-verify.log').open('w') as log:
   proc=subprocess.run([str(tool),'--verify',str(folder.resolve())],env=env,stdout=log,stderr=subprocess.STDOUT)
  if proc.returncode:raise ValueError('runtime reader rejected '+str(folder))
 for part in known_parts:admit_known_part(part,semantic_identity)
 known_count=known_coverage(requests,known_parts,stage/'known_states.bin',expected_keys)
 result=merge_program_banks.merge([folder/'cache' for folder in [*roots,*map(pathlib.Path,known_parts)]],stage)
 with pathlib.Path(seed).open('rb') as f:header=f.read(16)
 programs,stages=struct.unpack('<II',header[8:])
 # The full-seed marker is produced only after every disjoint seed range passes the actual runtime reader.
 want=0
 for row in sorted(coverage['shards'],key=lambda r:r['lo']):
  if row['lo']!=want or row['hi']<=want:raise ValueError('seed coverage has a gap or overlap')
  want=row['hi']
 if want!=programs:raise ValueError('seed inventory incomplete')
 metadata=program_bank_metadata.build(stage)
 with tempfile.TemporaryDirectory(prefix='program-metadata-verify-',dir=stage.parent) as verification:
  verification=pathlib.Path(verification);(verification/'cache').symlink_to(stage.resolve())
  with (stage/'metadata-validation.log').open('w') as log:
   proc=subprocess.run([str(tool),'--verify-lazy',str(verification)],env=env,stdout=log,stderr=subprocess.STDOUT)
  if proc.returncode:raise ValueError('actual lazy metadata reader rejected the final bank')
 text=(f"HYRULE_PROGRAM_BANK_2\ncache_stamp {result['stamp']}\nseed_programs {programs}\nseed_stages {stages}\nseed_sha256 {digest(seed)}\nrecords {result['records']}\nfailed 0\nskipped 0\ncapped 0\nbank_sha256 {result['bank_sha256']}\nindex_sha256 {result['index_sha256']}\nmetadata_sha256 {metadata['metadata_sha256']}\nmetadata_index_sha256 {metadata['metadata_index_sha256']}\ncomplete 1\n")
 for part in known_parts:admit_known_part(part,semantic_identity)
 (stage/'programs.manifest').write_text(text)
 (stage/'program-generation.json').write_text(json.dumps({'seed':coverage,'known_states':known_count,'requests_sha256':digest(requests),'merge':result},indent=2)+'\n')
 if prepared.exists():raise ValueError('prepared destination already exists; preserve it and select a fresh path')
 stage.replace(prepared)
 return prepared

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seed',type=pathlib.Path,required=True);p.add_argument('--environment',type=pathlib.Path,required=True);p.add_argument('--out',type=pathlib.Path,required=True);p.add_argument('--jobs',type=int,default=3);p.add_argument('--chunk',type=int,default=1000);p.add_argument('--requests',type=pathlib.Path);p.add_argument('--prepared-out',type=pathlib.Path);p.add_argument('--known-part',type=pathlib.Path,action='append',default=[]);p.add_argument('--reference-plans',type=pathlib.Path);p.add_argument('--reference-rows',type=pathlib.Path);a=p.parse_args()
 a.out.mkdir(parents=True,exist_ok=True)
 tool=ROOT/'work/startup-bank/tool/offline_program_bank'
 if not tool.exists():raise SystemExit('Build nx2/build_offline_bank.py first')
 env={k:v for k,v in os.environ.items() if not k.startswith(('RX_VK_','EDEN_'))}
 for line in a.environment.read_text().splitlines():
  line=line.strip()
  if line and not line.startswith('#') and '=' in line:
   k,v=line.split('=',1);env[k]=v
 env.update(RX_VK_GP_LAYOUT='ps5',RX_VK_PROGRAM_CACHE_ZSTD='1')
 seed=a.seed.resolve()
 with seed.open('rb') as f:header=f.read(16)
 if header[:8]!=b'HKSEED01':raise SystemExit('not an owner seed')
 nprograms,nstages=struct.unpack('<II',header[8:])
 source=translator_files.stamp(str(ROOT/'gpu/vk'))
 actual_identity=json.loads(subprocess.check_output([str(tool),'--identity'],env=env,text=True))
 target_profile=json.loads((ROOT/'ps5/driver/manifest.json').read_text())['runtime_profile']
 if actual_identity.get('depth_minus_w')!=int(target_profile['depth_minus_w']):raise ValueError('offline depth convention differs from the calibrated PS5 runtime')
 identity={'producer_source_sha256':producer_identity(ROOT),'cache_stamp':actual_identity['cache_stamp'],'metadata_wire_version':actual_identity['metadata_wire_version'],'translator':source,'seed_sha256':digest(seed),'seed_programs':nprograms,'seed_stages':nstages,'environment':{k:v for k,v in env.items() if k.startswith(('RX_VK_','EDEN_'))},'serializer_sha256':digest(ROOT/'gpu/vk/program_info_wire.h'),'cache_source_sha256':digest(ROOT/'gpu/vk/vk_progcache.cpp'),'program_header_sha256':digest(ROOT/'gpu/vk/vk_shader.h')}
 identity['target_runtime']=actual_identity
 if a.reference_plans or a.reference_rows:
  if not a.requests or not a.reference_plans or not a.reference_rows:raise ValueError('explicit references require requests, plans and rows')
  # Reject stale/wrong manual associations before starting any expensive seed translation.
  admit_reference(a.reference_plans,a.reference_rows,a.requests,reference_identity(seed,a.requests,tool,source,actual_identity))
 identity_path=a.out/'generation-identity.json'
 if identity_path.exists():
  previous=json.loads(identity_path.read_text())
  # Cache scheduling/hash validation is outside the translation identity. Preserve its original provenance.
  previous.setdefault('cache_stamp',actual_identity['cache_stamp']);previous.setdefault('metadata_wire_version',actual_identity['metadata_wire_version']);previous.pop('cache_source_sha256',None);previous.pop('program_header_sha256',None);previous.pop('environment',None);current=dict(identity);current.pop('cache_source_sha256',None);current.pop('program_header_sha256',None);current.pop('environment',None)
  if previous!=current:raise SystemExit('generation identity changed: select a new output directory')
 identity_path.write_text(json.dumps(identity,indent=2)+'\n')
 started=time.time();done=[]
 def run(bounds):
  lo,hi=bounds;folder=a.out/f'shard-{lo:05d}-{hi:05d}';folder.mkdir(exist_ok=True);(folder/'cache').mkdir(exist_ok=True)
  link=folder/'hyrule_shaders.bin'
  if not link.exists():link.symlink_to(seed)
  complete=folder/'verified.json'
  if complete.exists():
   old=json.loads(complete.read_text())
   with (folder/'cache/hyrule_programs.zst.bin').open('rb') as cached_bank:cached_header=cached_bank.read(16)
   if cached_header!=struct.pack('<IIQ',0x32505348,0,int(actual_identity['cache_stamp'],16)):raise RuntimeError('completed shard compilation identity differs')
   if old['bank_sha256']!=digest(folder/'cache/hyrule_programs.zst.bin') or old['index_sha256']!=digest(folder/'cache/hyrule_programs.zst.idx'):raise RuntimeError('corrupt completed shard '+str(folder))
  else:
   # Interrupted outputs have no success marker and are rebuilt from the complete seed range.
   for name in ['hyrule_programs.zst.bin','hyrule_programs.zst.idx']:(folder/'cache'/name).unlink(missing_ok=True)
   with (folder/'translate.log').open('w') as log:
    proc=subprocess.run([str(tool),str(folder.resolve()),str(hi),str(lo)],env=env,stdout=log,stderr=subprocess.STDOUT)
   if proc.returncode:raise RuntimeError('translation failed; inspect '+str(folder/'translate.log'))
   with (folder/'verify.log').open('w') as log:
    proc=subprocess.run([str(tool),'--verify',str(folder.resolve())],env=env,stdout=log,stderr=subprocess.STDOUT)
   if proc.returncode:raise RuntimeError('runtime reader rejected shard; inspect '+str(folder/'verify.log'))
   old={'lo':lo,'hi':hi,'bank_sha256':digest(folder/'cache/hyrule_programs.zst.bin'),'index_sha256':digest(folder/'cache/hyrule_programs.zst.idx')}
   complete.write_text(json.dumps(old,indent=2)+'\n')
  return old
 ranges=[(lo,min(lo+a.chunk,nprograms)) for lo in range(0,nprograms,a.chunk)]
 with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
  futures=[pool.submit(run,b) for b in ranges]
  for future in concurrent.futures.as_completed(futures):
   result=future.result();done.append(result)
   progress={'total_programs':nprograms,'verified_programs':sum(r['hi']-r['lo'] for r in done),'total_shards':len(ranges),'verified_shards':len(done),'elapsed_seconds':round(time.time()-started,1)}
   (a.out/'progress.json').write_text(json.dumps(progress,indent=2)+'\n');print(json.dumps(progress),flush=True)
 # This marker proves full seed coverage only. Required graphics states and pinned driver output are independent gates.
 coverage={'root':str(a.out.resolve()),'identity':identity,'shards':sorted(done,key=lambda r:r['lo']),'complete_seed':True,'ready_for_package':False}
 (a.out/'seed-coverage.json').write_text(json.dumps(coverage,indent=2)+'\n')
 if a.requests:
  if bool(a.reference_plans)!=bool(a.reference_rows):raise ValueError('supply both reference plan files')
  reference_proof=reference_identity(seed,a.requests,tool,source,actual_identity)
  if not a.reference_plans:
   reference=a.out/'reference-plans';reference.mkdir(exist_ok=True);(reference/'cache').mkdir(exist_ok=True)
   link=reference/'hyrule_shaders.bin'
   if not link.exists():link.symlink_to(seed)
   marker=reference/'complete.json';request_hash=digest(a.requests)
   valid=False
   if marker.exists():
    info=json.loads(marker.read_text());valid=info.get('identity')==reference_proof and info.get('plans_sha256')==digest(reference/'plans.bin') and info.get('rows_sha256')==digest(reference/'rows.bin')
   if not valid:
    reference_env=dict(env);reference_env['RX_VK_HANDLE_TABLES']='0'
    with (reference/'translate.log').open('w') as log:
     proc=subprocess.run([str(tool),'--reference-export',str(reference.resolve()),str(a.requests.resolve())],env=reference_env,stdout=log,stderr=subprocess.STDOUT)
    if proc.returncode:raise ValueError('semantic reference export failed; inspect '+str(reference/'translate.log'))
    marker.write_text(json.dumps({'identity':reference_proof,'plans_sha256':digest(reference/'plans.bin'),'rows_sha256':digest(reference/'rows.bin')},indent=2)+'\n')
   a.reference_plans=reference/'plans.bin';a.reference_rows=reference/'rows.bin'
  expected_keys=admit_reference(a.reference_plans,a.reference_rows,a.requests,reference_proof)
  semantic_identity={'version':3,'requests_sha256':digest(a.requests),'plans_sha256':digest(a.reference_plans),'rows_sha256':digest(a.reference_rows),'producer_sha256':digest(tool)}
  parts=a.known_part
  if not parts:
   folder=a.out/'known-states';folder.mkdir(exist_ok=True);(folder/'cache').mkdir(exist_ok=True)
   link=folder/'hyrule_shaders.bin'
   if not link.exists():link.symlink_to(seed)
   marker=folder/'verified.json'
   if marker.exists() and json.loads(marker.read_text()).get('semantic_identity')!=semantic_identity:marker.unlink()
   if not marker.exists():
    for name in ['hyrule_programs.zst.bin','hyrule_programs.zst.idx']:(folder/'cache'/name).unlink(missing_ok=True)
    with (folder/'translate.log').open('w') as log:
     proc=subprocess.run([str(tool),'--states',str(folder.resolve()),str(a.requests.resolve()),'--reference-plans',str(a.reference_plans.resolve()),'--reference-rows',str(a.reference_rows.resolve()),'--seed-banks',str(a.out.resolve())],env=env,stdout=log,stderr=subprocess.STDOUT)
    if proc.returncode:raise ValueError('known state translation failed; inspect '+str(folder/'translate.log'))
    marker.write_text(json.dumps({'requests_sha256':digest(a.requests),'bank_sha256':digest(folder/'cache/hyrule_programs.zst.bin'),'index_sha256':digest(folder/'cache/hyrule_programs.zst.idx'),'known_sha256':digest(folder/'known_states.bin'),'semantic_identity':semantic_identity},indent=2)+'\n')
   else:
    old=json.loads(marker.read_text())
    if old['requests_sha256']!=digest(a.requests) or old['bank_sha256']!=digest(folder/'cache/hyrule_programs.zst.bin') or old.get('index_sha256')!=digest(folder/'cache/hyrule_programs.zst.idx') or old.get('known_sha256')!=digest(folder/'known_states.bin'):raise ValueError('completed known-state input changed')
   parts=[folder]
  for part in map(pathlib.Path,parts):admit_known_part(part,semantic_identity)
  coverage['semantic_known_preparation']=semantic_identity
  result=finalize(seed,coverage,parts,a.requests,a.prepared_out or a.out/'prepared',tool,env,expected_keys)
  print('Program bank complete and validated: '+str(result)+'; pinned driver preparation remains.',flush=True)
 else:
  print('Full seed translated and runtime-reader verified; supply --requests and --prepared-out to finalize.',flush=True)
if __name__=='__main__':main()
