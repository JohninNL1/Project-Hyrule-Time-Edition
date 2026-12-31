"""Prepare and validate all target shaders on the PC before assembling a PS5 title."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
PACKAGES=runpy.run_path(str(ROOT/'ps5/prepared_cache.py'))


def profile_environment(profile):
    env={k:v for k,v in os.environ.items() if not k.startswith(('RX_VK_','EDEN_','HOS_'))}
    # The target compiler bundle may be LLVM18; the driver compiler needs its pinned host tools.
    if env.get('PS5_HOST_PATH'):env['PATH']=env['PS5_HOST_PATH']
    for line in Path(profile).read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            name,value=line.split('=',1);env[name]=value
    env.update(RX_VK_GP_LAYOUT='ps5',RX_VK_PROGRAM_CACHE_ZSTD='1',RX_VK_GPL='1')
    return env


def run(script,*args,env):
    subprocess.run([sys.executable,'-I','-B',str(ROOT/script),*map(str,args)],cwd=ROOT,env=env,check=True)


def reference_inputs(work,seed,requests,tool,env,identity):
    folder=work/'reference-plans';plans=folder/'plans.bin';rows=folder/'rows.bin'
    try:
        PACKAGES['SELECTION']['reference_provenance'](seed,requests,plans,rows,identity)
        return {'requests':requests,'plans':plans,'rows':rows}
    except (OSError,ValueError):
        pass
    folder.mkdir(parents=True,exist_ok=True);(folder/'cache').mkdir(exist_ok=True)
    link=folder/'hyrule_shaders.bin'
    if link.exists() or link.is_symlink():
        if not link.is_file() or PACKAGES['digest'](link)!=PACKAGES['digest'](seed):
            raise ValueError('reference workspace contains a different owner shader seed')
    else:link.symlink_to(seed)
    reference_env=dict(env,RX_VK_HANDLE_TABLES='0')
    with (folder/'translate.log').open('w') as log:
        subprocess.run([str(tool),'--reference-export',str(folder),str(requests)],env=reference_env,
                       stdout=log,stderr=subprocess.STDOUT,check=True)
    model=runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT)
    proof={'schema':3,'seed_sha256':PACKAGES['digest'](seed),'requests_sha256':PACKAGES['digest'](requests),
           'producer_source_sha256':model,'producer_binary_sha256':PACKAGES['digest'](tool),
           'translator':identity['translator_stamp'],'target_cache_stamp':identity['cache_stamp'],
           'metadata_wire_version':identity['metadata_wire_version'],'profile':'handle-tables-off-reference-only'}
    (folder/'complete.json').write_text(json.dumps({'identity':proof,'plans_sha256':PACKAGES['digest'](plans),
                                                 'rows_sha256':PACKAGES['digest'](rows)},indent=2)+'\n')
    PACKAGES['SELECTION']['reference_provenance'](seed,requests,plans,rows,identity)
    return {'requests':requests,'plans':plans,'rows':rows}


def add_compute_twins(prepared,seed,env,jobs):
    run('nx2/build_compute_search_twins.py',env=env)
    return runpy.run_path(str(ROOT/'ps5/compute_search_cache.py'))['append_twins'](
        prepared,seed,env,ROOT/'work/compute-search/twins/compute_search_twins',max(1,jobs))


def add_kernels(app,profile,env):
    """The renderer's own kernels (AMD FSR 4 Lite) compiled into an otherwise complete package. True: a new pack"""
    if PACKAGES['kernels_current'](app/'prepared'):return False
    run('nx2/build_offline_driver.py','--kernels',app,'--profile',profile,env=env)
    PACKAGES['validate_kernels'](app/'prepared'/PACKAGES['KERNELS'])
    return True


def prepare(seed,profile,workspace,jobs):
    seed,profile,workspace=Path(seed).resolve(),Path(profile).resolve(),Path(workspace).resolve()
    if not seed.is_file():raise ValueError('owner shader seed is missing: '+str(seed))
    if sys.platform!='linux':raise ValueError('Prepare this cache on Linux/WSL, then use --prepared-cache DIR on native Windows')
    env=profile_environment(profile)
    run('nx2/build_offline_bank.py',env=env)
    tool=ROOT/'work/startup-bank/tool/offline_program_bank'
    identity=json.loads(subprocess.check_output([str(tool),'--identity'],cwd=ROOT,env=env,text=True))
    stamp=identity['cache_stamp']
    seed_hash=PACKAGES['digest'](seed)
    recipe=runpy.run_path(str(ROOT/'nx2/driver_recipe.py'))['stamp'](ROOT)
    producer=runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT)
    key=stamp+'-'+seed_hash[:16]+'-'+producer[:16]
    sources=PACKAGES['source_identity'](profile)
    identity_key=hashlib.sha256(json.dumps(sources,sort_keys=True).encode()).hexdigest()[:16]
    app=workspace/(key+'-'+recipe[:16]+'-'+identity_key);prepared=app/'prepared'
    reuse_driver=False
    if (prepared/'completion.json').is_file():
        result=PACKAGES['validate_inputs'](prepared,seed,profile,stale_kernels=True)
        if result['programs']['stamp']!=stamp:raise ValueError('prepared program identity differs from the current target compiler')
        try:
            PACKAGES['validate'](prepared,seed,profile,stale_kernels=True)
        except ValueError:
            # Compatible completed GPU products can receive a new selection
            # certificate without repeating shader or driver compilation.
            reuse_driver=True
        else:
            # (a package from before FSR 4 Lite, or with other kernels: only those are compiled and the seal made again)
            if add_kernels(app,profile,env):
                PACKAGES['seal'](prepared,seed,profile,identity)
                print('Added the FSR 4 kernels to the PC shader package',flush=True)
            PACKAGES['validate'](prepared,seed,profile)
            print('Reusing validated PC shader package: '+str(prepared),flush=True)
            return prepared
    app.mkdir(parents=True,exist_ok=True)
    local_seed=app/'hyrule_shaders.bin'
    if local_seed.exists():
        if PACKAGES['digest'](local_seed)!=seed_hash:raise ValueError('preparation workspace contains a different owner seed')
    else:
        local_seed.symlink_to(seed)
    work=workspace/('program-work-'+key)
    work.mkdir(parents=True,exist_ok=True)
    states=work/'pipeline_states.bin';requests=work/'state_requests.bin'
    run('nx2/pipeline_states.py','merge','--dir',ROOT/'assets/pipeline_states','--out',states,env=env)
    run('nx2/build_offline_driver.py','--export-states',states,'--output',requests,'--profile',profile,env=env)
    if not (prepared/'programs.manifest').is_file():
        run('nx2/prepare_program_bank.py','--seed',seed,'--environment',profile,'--out',work,
            '--jobs',jobs,'--requests',requests,'--prepared-out',prepared,env=env)
    PACKAGES['validate_programs'](prepared,seed)
    # The seed producer makes search twins for graphics programs only; add the compute ones the PS5 table
    # path can request (ps5/compute_search_cache.py). New twins need their driver products compiled.
    twins=add_compute_twins(prepared,seed,env,jobs)
    if twins:
        print(f'Added {twins} compute search twins; their driver products will be compiled',flush=True)
        reuse_driver=False
        PACKAGES['validate_programs'](prepared,seed)
    coverage_inputs=reference_inputs(work,seed,requests,tool,env,identity)
    PACKAGES['SELECTION']['preflight'](prepared,seed,profile,identity,**coverage_inputs)
    if not reuse_driver:
        run('nx2/build_offline_driver.py','--package',app,'--profile',profile,'--workers',jobs,env=env)
    add_kernels(app,profile,env)
    if PACKAGES['source_identity'](profile)!=sources:
        raise ValueError('preparation sources or translated profile changed while generating; run again')
    PACKAGES['seal'](prepared,seed,profile,identity,coverage_inputs=coverage_inputs)
    result=PACKAGES['validate'](prepared,seed,profile)
    if result['programs']['stamp']!=stamp:raise ValueError('prepared target identity changed during generation')
    print('Complete PC shader package: '+str(prepared),flush=True)
    return prepared


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seed',required=True,type=Path);p.add_argument('--profile',required=True,type=Path)
    p.add_argument('--workspace',type=Path,default=ROOT/'work/prepared-cache');p.add_argument('--jobs',type=int,default=2)
    p.add_argument('--path-file',type=Path,help='write the admitted cache directory for the build worker')
    a=p.parse_args()
    # (every job is a process of its own with its own cold check: more of them change the time and the memory, not the package)
    if not 1<=a.jobs<=16:p.error('--jobs must be between 1 and 16')
    try:
        result=prepare(a.seed,a.profile,a.workspace,a.jobs)
        if a.path_file:
            a.path_file.parent.mkdir(parents=True,exist_ok=True);temp=a.path_file.with_suffix('.tmp')
            temp.write_text(str(result)+'\n');temp.replace(a.path_file)
    except (OSError,ValueError,subprocess.CalledProcessError) as error:p.exit(1,'PC shader preparation failed: '+str(error)+'\n')
if __name__=='__main__':main()
