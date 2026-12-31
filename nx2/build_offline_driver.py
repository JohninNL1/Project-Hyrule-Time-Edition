"""Build the real runtime pipeline compiler using the pinned PS5 host ICD."""
import argparse
import runpy
import concurrent.futures
import ctypes.util
import struct
import shutil
import tempfile
import threading
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'nx2'));import translator_files,driver_recipe,fsr4_sets
spec=importlib.util.spec_from_file_location('offline_driver',root/'ps5/offline_driver.py');driver=importlib.util.module_from_spec(spec);spec.loader.exec_module(driver)
spec=importlib.util.spec_from_file_location('driver_profile',root/'ps5/driver_profile.py');driver_profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(driver_profile)
PROOF_INPUT_FILES=('hyrule_programs.zst.bin','hyrule_programs.zst.idx','hyrule_programs.meta.bin','hyrule_programs.meta.idx','known_states.bin')

def effective_pipeline_profile(env):
 # These are the exact driver-option values included by program_identity in the frozen frontend.
 return driver_profile.from_environment(env)

def require_compose_identity(compiler,saved,profile,frontend_sha256):
 if 'strict_binding_composition' in compiler:raise ValueError('reuse the complete prepared package to retain its strict binding proof')
 if compiler.get('library_sha256')!=saved['library_sha256'] or compiler.get('recipe_sha256')!=driver_recipe.stamp(root):raise ValueError('driver proof compiler or recipe differs')
 if compiler.get('frontend_sha256')!=frontend_sha256:raise ValueError('driver proof frontend differs')
 if compiler.get('pipeline_profile')!=profile:raise ValueError('driver proof effective pipeline profile differs')
 if compiler.get('pipeline_profile_sha256')!=driver_profile.fingerprint(profile):raise ValueError('driver proof pipeline profile fingerprint differs')

def preparation_environment(saved,profile,executable):
 env={k:v for k,v in driver.clean_environment().items() if not k.startswith(('RX_', 'EDEN_', 'HOS_'))};env.update(saved['runtime_environment'])
 for line in Path(profile).read_text().splitlines():
  line=line.strip()
  if line and not line.startswith('#') and '=' in line:
   key,value=line.split('=',1);env[key]=value
 env['RX_VK_GP_LAYOUT']='ps5';env['RX_VK_PROGRAM_CACHE_ZSTD']='1';env['RX_VK_GPL']='1';env['RX_VK_LAZY_MODULES']='0';env['RX_VK_PIPELINE_PACK']='0';env['MESA_SHADER_CACHE_DISABLE']='false';env['MESA_SHADER_CACHE_DIR']=str(root/'work/startup-driver/disk-cache'/saved['library_sha256']);env['MESA_SHADER_CACHE_MAX_SIZE']='8G';env['HYRULE_DRIVER_POOL']=str(root/'work/startup-driver/cache-pool'/saved['library_sha256']);env['HYRULE_DRIVER_FRONTEND_SHA']=driver.sha256(executable)
 if effective_pipeline_profile(env)!=driver_profile.from_profile(profile):raise ValueError('effective pinned pipeline profile differs')
 return env

def require_same_program_inputs(directory,expected):
 if not isinstance(expected,dict) or set(expected)!=set(PROOF_INPUT_FILES):raise ValueError('driver proof program inputs are incomplete')
 actual={name:driver.sha256(Path(directory)/name) for name in PROOF_INPUT_FILES}
 if actual!=expected:raise ValueError('driver proof program inputs differ')
 return actual

def reuse_package(saved,source,package,profile,frontend_sha256):
 source=source.resolve();prepared=package.resolve()/'prepared'
 if not (source/'programs.manifest').exists():source=source/'prepared'
 package_tools=runpy.run_path(str(root/'ps5/prepared_cache.py'))
 inventory=package_tools['validate_programs'](prepared,package.resolve()/'hyrule_shaders.bin')
 data=package_tools['validate_driver'](source)
 compiler=data['compiler'];stats=data['statistics']
 require_compose_identity(compiler,saved,profile,frontend_sha256)
 if stats.get('stamp')!=inventory['stamp'] or stats.get('programs')!=inventory['records']:raise ValueError('driver proof program inventory differs')
 require_same_program_inputs(prepared,compiler.get('program_inputs'))
 for name in ('hyrule_driver.pack','hyrule_driver.pack.idx'):
  if source/name==prepared/name:continue
  temporary=prepared/(name+'.tmp');shutil.copyfile(source/name,temporary);temporary.replace(prepared/name)
 compiler=dict(compiler,reused_proof_manifest_sha256=driver.sha256(source/'driver.manifest.json'))
 driver.validate_host_icd(saved)
 spec=importlib.util.spec_from_file_location('offline_cache',root/'ps5/offline_cache.py');cache=importlib.util.module_from_spec(spec);spec.loader.exec_module(cache)
 cache.publish(prepared,stats,compiler)
 print(json.dumps({'driver_proofs_reused':stats['programs'],'known_completed':stats['known_completed'],'program_stamp':stats['stamp']}))

def build():
 out=root/'work/startup-driver';out.mkdir(parents=True,exist_ok=True)
 recipe=driver_recipe.stamp(root)
 deps=Path(os.environ.get('PS5_DEPS') or root/'deps')
 flags=['-std=c++23','-O1','-w','-Wno-c++11-narrowing','-DNDEBUG','-DHYRULE_OFFLINE_DRIVER','-DVK_NO_PROTOTYPES','-ffunction-sections','-fdata-sections','-pthread','-DHYRULE_SHADER_STAMP=0x'+translator_files.stamp(str(root/'gpu/vk'))+'ull','-DHYRULE_DRIVER_RECIPE="'+recipe+'"']
 for d in ['host/posix','gpu/vk','gpu/vk/compat','gpu/compat','gpu/vk/eden','gpu/third_party/suyu','gpu/vk/sirit/include','gpu/vk/sirit/src','deps/cpm/spirv-headers/vulkan-sdk-1.4.341.0/include','deps/cpm/spirv-headers/vulkan-sdk-1.4.341.0/include/spirv/unified1','deps/cpm/vulkanheaders/v1.4.345/include','deps/zstd/include']:flags+=['-I'+str(deps/d[5:] if d.startswith('deps/') else root/d)]
 for h in ['algorithm','cstdio','cstdlib','cstring','functional','string','vector']:flags+=['-include',h]
 objs=[]
 for name,source in [('pipelines','gpu/offline_driver_pipelines.cpp'),('frontend','gpu/offline_driver_cache.cpp'),('texture','gpu/offline_driver_formats.cpp'),('kernels','gpu/offline_driver_kernels.cpp'),*((Path(m).stem,m) for m in fsr4_sets.RENDERER)]:
  # Include source bodies and all shared declarations in the compilation identity.
  content=b''.join(p.read_bytes() for p in sorted((root/'gpu/vk').glob('*.h')))
  # (the renderer's modules also have their shaders and the shared declarations of the tool)
  if source in fsr4_sets.RENDERER:content+=b''.join(p.read_bytes() for p in [*sorted((root/'gpu/vk/shaders').glob('*_spv.h')),*sorted((root/'gpu/vk/host_shaders').glob('*_spv.h')),root/'gpu/vk/shaders/fsr1/shaders.h',root/'gpu/vk/vk_fsr1_loader.cpp'])
  content+=(root/'gpu/renderer_kernels.h').read_bytes()
  for extra in ['gpu/vk/vk_draw.cpp','gpu/vk/vk_shader.cpp','gpu/vk/vk_fsr4_lite.cpp','gpu/offline_state_requests.h','host/nvn_depth_mode.h']:content+=(root/extra).read_bytes()
  key=hashlib.sha256((root/source).read_bytes()+repr(flags).encode()+content).hexdigest();obj=out/(name+'.o');marker=out/(name+'.key')
  if not obj.exists() or not marker.exists() or marker.read_text()!=key:
   print('CC',source,flush=True);subprocess.run(['clang++',*flags,'-c',str(root/source),'-o',str(obj)],check=True);marker.write_text(key)
  objs.append(str(obj))
 bank=root/'work/startup-bank/tool'
 shared=[p for p in bank.glob('*.o') if p.name!='gpu_offline_program_bank.cpp.o']
 if not shared:raise ValueError('Build nx2/build_offline_bank.py first: real translator/cache reader objects are missing')
 executable=out/'offline_driver_cache';temporary=out/'offline_driver_cache.next'
 zstd=os.environ.get('HYRULE_HOST_ZSTD')
 if not zstd:
  found=ctypes.util.find_library('zstd')
  if not found:raise ValueError('Host zstd runtime unavailable; install it or set HYRULE_HOST_ZSTD to its full path')
  zstd=found if os.path.isabs(found) else '-Wl,-l:'+found
 subprocess.run(['clang++','-pthread','-Wl,--gc-sections',*map(str,shared),*objs,zstd,'-ldl','-o',str(temporary)],check=True)
 if recipe!=driver_recipe.stamp(root):raise ValueError('driver recipe changed during frontend build; run again')
 temporary.replace(executable)
 (out/'frontend-build.json').write_text(json.dumps({'recipe_sha256':recipe,'executable_sha256':driver.sha256(executable),'flags':flags},indent=2)+'\n')
 return executable

def compile_kernels(executable,saved,package,env):
 """The renderer's own kernels (AMD FSR 4 Lite) into prepared/hyrule_kernels.pack, then all of them asked for again from that file by a
 second process with no disk cache and compiling forbidden, before it is published"""
 prepared=package.resolve()/'prepared';sets=root/fsr4_sets.SETS;identity=fsr4_sets.kernels_identity(str(root))
 target=prepared/'hyrule_kernels.pack';fresh=prepared/'hyrule_kernels.pack.next'
 command=[str(executable),saved['library'],str(package.resolve()),'--kernels',str(fresh),str(sets),identity]
 try:
  compiled=json.loads(subprocess.check_output(command,env=env,text=True).strip().splitlines()[-1])
  command[3]='--verify-kernels'
  with tempfile.TemporaryDirectory(prefix='cold-kernels-',dir=root/'work/startup-driver') as empty:
   cold=dict(env,MESA_SHADER_CACHE_DISABLE='true',MESA_SHADER_CACHE_DIR=empty)
   verified=json.loads(subprocess.check_output(command,env=cold,text=True).strip().splitlines()[-1])
  if compiled!=verified or not verified['kernels'] or verified['cache_misses']:raise ValueError('cold kernel verification differs from compilation')
  if identity!=fsr4_sets.kernels_identity(str(root)):raise ValueError('kernel sources changed during compilation; run again')
  fresh.replace(target)
 finally:fresh.unlink(missing_ok=True)
 print(json.dumps({'kernels':verified['kernels'],'bytes':target.stat().st_size,'cache_misses':0}),flush=True)


def run_parts(run,chunks,workers):
 """Every part's result, in order. One the system (or ps5/container/shader-blocks.sh) ended for want of memory does not end the
 others: it is compiled again after them, two at once, then alone. What it had finished is in the pool, so only the rest is new."""
 def ended_for_memory(part):
  try:return part,run(part)
  except subprocess.CalledProcessError as error:
   if error.returncode not in (-9,137):raise
   return part,None
 done={};left=list(range(chunks))
 for at_once in (workers,2,1,1):
  with concurrent.futures.ThreadPoolExecutor(max_workers=min(at_once,workers)) as pool:done.update(pool.map(ended_for_memory,left))
  left=[part for part in left if done[part] is None]
  if not left:return [done[part] for part in range(chunks)]
  print(json.dumps({'driver_parts_again':left}),flush=True)
 raise ValueError('there is not enough memory for these parts of the shaders, also one at a time: '+', '.join(map(str,left)))

def compile_package(executable,saved,package,env,workers):
 package=package.resolve();prepared=package/'prepared'
 env=dict(env,HYRULE_DRIVER_PROGRAM_ROOT=str(package))
 identity={name:driver.sha256(prepared/name) for name in ('programs.manifest','known_states.bin')}
 executable_hash=driver.sha256(executable)
 recipe=driver_recipe.stamp(root)
 pipeline_profile=effective_pipeline_profile(env)
 proof=json.loads((root/'work/startup-driver/frontend-build.json').read_text())
 if proof['recipe_sha256']!=recipe or proof['executable_sha256']!=executable_hash:raise ValueError('driver frontend recipe differs from current source')
 fields=('programs','pipelines','libraries_expected','libraries_completed','compute_expected','compute_completed','known_expected','known_completed','substituted_networks','failed','cache_misses')
 # (some 5 GB each: one of a build that was stopped is of no use, what it had finished is in the pool)
 for old in (root/'work/startup-driver').glob('driver-generation-*'):shutil.rmtree(old,ignore_errors=True)
 with tempfile.TemporaryDirectory(prefix='driver-generation-',dir=root/'work/startup-driver',delete=False) as temporary:
  work=Path(temporary)
  (work/'generation-inputs.json').write_text(json.dumps({'frontend_sha256':executable_hash,'recipe_sha256':recipe,'compiler_library_sha256':saved['library_sha256'],'pipeline_profile':pipeline_profile,'pipeline_profile_sha256':driver_profile.fingerprint(pipeline_profile),'inputs':identity},indent=2)+'\n')
  # Finish and cold-check each bounded chunk while other chunks still compile.
  # Reusable per-record proofs make unchanged seed records a data copy only.
  chunks=workers*16
  # Search twins compile their base's known states too (ps5/twin_driver_cache.py preparation_known_rows): the frontend reads
  # each chunk's known_states.bin, so the chunks get the package's rows with the twins' added; the package's file is unchanged.
  twin_rows=runpy.run_path(str(root/'ps5/twin_driver_cache.py'))['preparation_known_rows'](prepared)
  known_input=prepared/'known_states.bin'
  if twin_rows:
   base_known=(prepared/'known_states.bin').read_bytes();count=struct.unpack_from('<Q',base_known,8)[0]
   known_input=work/'known_states.with-twins.bin'
   known_input.write_bytes(b'OBKNOWN1'+struct.pack('<Q',count+len(twin_rows))+base_known[16:]+b''.join(struct.pack('<QQ528s',*row) for row in twin_rows))
  print(json.dumps({'twin_known_states':len(twin_rows),'twin_records':len({(k,v) for k,v,_ in twin_rows})}),flush=True)
  budget_file=os.environ.get('HYRULE_DRIVER_WORKER_BUDGET')
  budget_lock=threading.Condition();active=0
  def run_chunk(part):
   stage=work/str(part);shutil.rmtree(stage,ignore_errors=True);(stage/'prepared').mkdir(parents=True)
   for name in ('hyrule_programs.zst.bin','hyrule_programs.zst.idx','hyrule_programs.meta.bin','hyrule_programs.meta.idx','programs.manifest','known_states.bin'):
    (stage/'prepared'/name).symlink_to(known_input if name=='known_states.bin' else prepared/name)
   (stage/'hyrule_shaders.bin').symlink_to(package/'hyrule_shaders.bin')
   command=[str(executable),saved['library'],str(stage),'--compile','0',str(part),str(chunks)]
   with (work/f'worker-{part}.log').open('w') as log:
    compiled=json.loads(subprocess.check_output(command,env=env,text=True,stderr=log).strip().splitlines()[-1])
    command[3]='--verify'
    with tempfile.TemporaryDirectory(prefix='cold-',dir=work) as empty:
     verification_env=dict(env,MESA_SHADER_CACHE_DISABLE='true',MESA_SHADER_CACHE_DIR=empty)
     verified=json.loads(subprocess.check_output(command,env=verification_env,text=True,stderr=log).strip().splitlines()[-1])
   if any(compiled.get(key)!=verified.get(key) for key in (*fields,'stamp')):raise ValueError('driver cold verification coverage differs from compilation')
   (stage/'verified-driver.json').write_text(json.dumps({'complete_package':False,'frontend_sha256':executable_hash,'recipe_sha256':recipe,'compiler_library_sha256':saved['library_sha256'],'pipeline_profile':pipeline_profile,'pipeline_profile_sha256':driver_profile.fingerprint(pipeline_profile),'inputs':identity,'statistics':verified,'files':{name:driver.sha256(stage/'prepared'/name) for name in ('hyrule_driver.pack','hyrule_driver.pack.idx')}},indent=2)+'\n')
   print(json.dumps({'driver_chunk_verified':part,'chunks':chunks,'programs':verified['programs'],'known_completed':verified['known_completed'],'cache_misses':verified['cache_misses']}),flush=True)
   return stage,verified
  def run(part):
   nonlocal active
   with budget_lock:
    while True:
     budget=int(Path(budget_file).read_text()) if budget_file else workers
     if not 1<=budget<=workers:raise ValueError('driver worker budget must be between 1 and --workers')
     if active<budget:active+=1;break
     budget_lock.wait(timeout=.5)
   try:return run_chunk(part)
   finally:
    with budget_lock:active-=1;budget_lock.notify_all()
  results=run_parts(run,chunks,workers)
  stats={key:sum(item[key] for _,item in results) for key in fields};stats['stamp']=results[0][1]['stamp']
  # The package's known-state coverage counts its own rows; the twins' copies are in the pipelines, which the selection check
  # compares record by record with their bases'.
  stats['known_expected']-=len(twin_rows);stats['known_completed']-=len(twin_rows)
  if any(item['stamp']!=stats['stamp'] for _,item in results):raise ValueError('driver workers used different program identities')
  packtemp=prepared/'hyrule_driver.pack.tmp';indextemp=prepared/'hyrule_driver.pack.idx.tmp'
  spec=importlib.util.spec_from_file_location('driver_pack',root/'ps5/driver_pack.py');packer=importlib.util.module_from_spec(spec);spec.loader.exec_module(packer)
  packing=packer.merge([stage/'prepared' for stage,_ in results],packtemp,indextemp,int(stats['stamp'],16))
  if identity!={name:driver.sha256(prepared/name) for name in identity} or driver.sha256(executable)!=executable_hash or recipe!=driver_recipe.stamp(root):raise ValueError('driver generation inputs changed')
  packtemp.replace(prepared/'hyrule_driver.pack');indextemp.replace(prepared/'hyrule_driver.pack.idx')
  spec=importlib.util.spec_from_file_location('offline_cache',root/'ps5/offline_cache.py');cache=importlib.util.module_from_spec(spec);spec.loader.exec_module(cache)
  compiler=dict(saved,recipe_sha256=recipe,packing=packing,frontend_sha256=executable_hash,pipeline_profile=pipeline_profile,pipeline_profile_sha256=driver_profile.fingerprint(pipeline_profile),frontend_sources={name:driver.sha256(root/name) for name in ('gpu/offline_driver_pipelines.cpp','gpu/offline_driver_cache.cpp','gpu/offline_driver_formats.cpp','gpu/vk/vk_draw.cpp','gpu/vk/vk_texture.cpp')})
  driver.validate_host_icd(saved)
  package_tools=runpy.run_path(str(root/'ps5/prepared_cache.py'))
  package_tools['validate_programs'](prepared,package/'hyrule_shaders.bin')
  cache.publish(prepared,stats,compiler)
  shutil.rmtree(work,ignore_errors=True)
  print(json.dumps(stats,sort_keys=True))


def compile_shard(executable,saved,folder,env):
 folder=folder.resolve();proof=json.loads((folder/'verified.json').read_text())
 names=('hyrule_programs.zst.bin','hyrule_programs.zst.idx')
 actual={name:driver.sha256(folder/'cache'/name) for name in names}
 if actual[names[0]]!=proof['bank_sha256'] or actual[names[1]]!=proof['index_sha256']:raise ValueError('verified translator shard contents changed')
 stage=Path(tempfile.mkdtemp(prefix='driver-shard-',dir=root/'work/startup-driver'));(stage/'cache').mkdir();(stage/'prepared').mkdir()
 for name in names:shutil.copyfile(folder/'cache'/name,stage/'cache'/name)
 (stage/'hyrule_shaders.bin').symlink_to((folder/'hyrule_shaders.bin').resolve())
 with (stage/'compile.log').open('w') as log:
  result=subprocess.check_output([str(executable),saved['library'],str(stage),'--compile-shard','0'],env=env,text=True,stderr=log)
 stats=json.loads(result.strip().splitlines()[-1])
 if not stats['programs'] or stats['failed'] or stats['cache_misses']:raise ValueError('verified shard produced no complete driver work; inspect '+str(stage/'compile.log'))
 if actual!={name:driver.sha256(folder/'cache'/name) for name in names}:raise ValueError('translator shard changed during driver compilation')
 # This is deliberately work progress only: no prepared manifest/completion marker.
 (stage/'progress.json').write_text(json.dumps({'source':str(folder),'proof':proof,'compiler_library_sha256':saved['library_sha256'],'statistics':stats,'complete_package':False},indent=2)+'\n')
 verify_shard(executable,saved,stage,env)
 print(json.dumps({'driver_shard':folder.name,**stats}),flush=True)
 return stats


def verify_shard(executable,saved,stage,env):
 """Cold-check an immutable completed chunk while other chunks still compile."""
 stage=Path(stage);progress=json.loads((stage/'progress.json').read_text())
 proof=progress['proof'];stats=progress['statistics']
 if progress['compiler_library_sha256']!=saved['library_sha256']:raise ValueError('driver shard compiler changed')
 names=('hyrule_programs.zst.bin','hyrule_programs.zst.idx')
 bank={name:driver.sha256(stage/'cache'/name) for name in names}
 if bank[names[0]]!=proof['bank_sha256'] or bank[names[1]]!=proof['index_sha256']:raise ValueError('driver shard program snapshot changed')
 files={name:driver.sha256(stage/'prepared'/name) for name in ('hyrule_driver.pack','hyrule_driver.pack.idx')}
 identity={'schema':1,'programs':bank,'driver_files':files,'program_stamp':stats['stamp'],'compiler_library_sha256':saved['library_sha256'],'recipe_sha256':driver_recipe.stamp(root),'frontend_sha256':driver.sha256(executable)}
 marker=stage/'verified-driver.json'
 if marker.exists():
  previous=json.loads(marker.read_text())
  if previous.get('identity')==identity and previous.get('statistics')==stats:return previous
 with tempfile.TemporaryDirectory(prefix='cold-driver-',dir=root/'work/startup-driver') as empty:
  cold=dict(env,MESA_SHADER_CACHE_DISABLE='true',MESA_SHADER_CACHE_DIR=empty)
  with (stage/'verify.log').open('w') as log:
   output=subprocess.check_output([str(executable),saved['library'],str(stage),'--verify-sample','0'],env=cold,text=True,stderr=log)
 verified=json.loads(output.strip().splitlines()[-1])
 fields=('programs','pipelines','libraries_expected','libraries_completed','compute_expected','compute_completed','known_expected','known_completed','substituted_networks','failed','cache_misses','stamp')
 if any(stats.get(key)!=verified.get(key) for key in fields) or verified['failed'] or verified['cache_misses']:raise ValueError('cold driver shard verification differs from compilation')
 if bank!={name:driver.sha256(stage/'cache'/name) for name in names} or files!={name:driver.sha256(stage/'prepared'/name) for name in files} or identity['frontend_sha256']!=driver.sha256(executable) or identity['recipe_sha256']!=driver_recipe.stamp(root):raise ValueError('driver shard changed during cold verification')
 result={'identity':identity,'statistics':stats,'complete_package':False,'verification':'Separate process, empty disabled Mesa disk cache, FAIL_ON_PIPELINE_COMPILE_REQUIRED on every shader stage/compute pipeline, and actual new-state GPL links.'}
 temporary=stage/'verified-driver.json.tmp';temporary.write_text(json.dumps(result,indent=2)+'\n');temporary.replace(marker)
 print(json.dumps({'driver_shard_verified':Path(progress['source']).name,'programs':stats['programs'],'cache_misses':verified['cache_misses']}),flush=True)
 return result


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--self-test',action='store_true');p.add_argument('--export-states',type=Path);p.add_argument('--compile-shards',type=Path);p.add_argument('--verify-shards',type=Path);p.add_argument('--reuse-driver',type=Path);p.add_argument('--output',type=Path);p.add_argument('--package',type=Path);p.add_argument('--kernels',type=Path,metavar='PACKAGE',help='compile only the renderer\'s own kernels (FSR 4 Lite) into this package');p.add_argument('--verify',action='store_true');p.add_argument('--profile',type=Path,default=root/'PREMADE-PROFILES/4K-FSR1-30.txt');p.add_argument('--limit',type=int,default=0);p.add_argument('--workers',type=int,default=2);args=p.parse_args()
 if args.reuse_driver:
  if not args.package:p.error('--reuse-driver requires --package')
  saved=driver.ensure_host_icd(Path(os.environ.get('PS5_MESA_FORK') or root.parent/'PS5_Mesa'),root/'work/ps5-offline-driver')
  executable=root/'work/startup-driver/offline_driver_cache'
  proof=json.loads((root/'work/startup-driver/frontend-build.json').read_text())
  frontend_sha256=driver.sha256(executable)
  if proof.get('executable_sha256')!=frontend_sha256 or proof.get('recipe_sha256')!=driver_recipe.stamp(root):raise ValueError('current driver frontend proof differs')
  env=preparation_environment(saved,args.profile,executable)
  reuse_package(saved,args.reuse_driver,args.package,effective_pipeline_profile(env),frontend_sha256);return
 executable=build()
 if args.self_test or args.package or args.kernels or args.export_states or args.compile_shards or args.verify_shards:
  saved=driver.ensure_host_icd(Path(os.environ.get('PS5_MESA_FORK') or root.parent/'PS5_Mesa'),root/'work/ps5-offline-driver');env=preparation_environment(saved,args.profile,executable)
  env['MESA_SHADER_CACHE_DISABLE']='true' if args.self_test or args.verify or args.export_states else 'false'
  if args.self_test:
   package=root/'work/startup-driver/self-test';package.mkdir(exist_ok=True)
   subprocess.run([str(executable),saved['library'],str(package),'--self-test'],env=env,check=True)
  elif args.kernels:compile_kernels(executable,saved,args.kernels,env)
  elif args.verify_shards:
   for proof in sorted(args.verify_shards.glob('driver-shard-*/progress.json')):verify_shard(executable,saved,proof.parent,env)
  elif args.compile_shards:
   for folder in sorted(args.compile_shards.glob('shard-*')):
    if (folder/'verified.json').is_file():compile_shard(executable,saved,folder,env)
  elif args.export_states:
   if not args.output:p.error('--export-states requires --output')
   subprocess.run([str(executable),saved['library'],str(args.output.parent),'--export-states',str(args.export_states),str(args.output)],env=env,check=True)
  else:
   if not args.verify and not args.limit:
    if not 1<=args.workers<=16:p.error('--workers must be between 1 and 16')
    compile_package(executable,saved,args.package,env,args.workers)
   else:
    subprocess.run([str(executable),saved['library'],str(args.package),'--verify' if args.verify else '--compile',str(args.limit)],env=env,check=True)

 else:print(executable)
if __name__=='__main__':main()
