"""Check actual PS5 job manifests select one generator and one VMA implementation.

The manifests hold names and flags alone, so empty files stand in for the lifted game (made from the owner's game file) and for
PS5_MihawkGen (an optional checkout beside this one): the same answer on every machine."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    code='''import importlib.util,json,os
from pathlib import Path
r=Path.cwd()
s=importlib.util.spec_from_file_location('ps5build',r/'ps5/build.py');b=importlib.util.module_from_spec(s);s.loader.exec_module(b)
b.GEN=os.environ['HYRULE_TEST_GEN']
jobs=b.jobs_for(str(r/'work/ps5/rt64'),str(r/'work/ps5/gen'))
print('MANIFEST:'+json.dumps([(Path(src).as_posix(),flags) for src,obj,flags,digest in jobs]))
'''
    env={**os.environ,'PS5_DEPS':str(ROOT/'deps'),'PS5_PAYLOAD_SDK':str(ROOT/'deps/ps5-payload-sdk'),
         'PS5_VULKAN':str(ROOT/'deps/PS5_Vulkan'),'PS5_CLANG':str(ROOT/'deps/llvm/bin/clang')}
    with tempfile.TemporaryDirectory() as work:
        gen,neural_root=Path(work)/'gen',Path(work)/'PS5_MihawkGen'
        for path in [gen/'code_0000.c',neural_root/'framegen/models/network.fgw',
                     *(neural_root/'framegen/src'/(n+'.cpp') for n in ('fg_common','fg_vulkan','fg_neural','fg_splat'))]:
            path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        check({**env,'HYRULE_TEST_GEN':str(gen),'PS5_MIHAWKGEN':str(neural_root)},code)


def check(env,code):
    for mode in ['lossless','mihawkgen']:
        result=subprocess.run([sys.executable,'-I','-c',code],cwd=ROOT,env={**env,'PS5_FRAMEGEN':mode},
                              capture_output=True,text=True)
        assert result.returncode==0, result.stderr
        jobs=json.loads(next(s[9:] for s in result.stdout.splitlines() if s.startswith('MANIFEST:')))
        vendor=[(src,flags) for src,flags in jobs if '/lsfg-vk/' in src]
        neural=[src for src,flags in jobs if '/PS5_MihawkGen/' in src]
        frame=next(flags for src,flags in jobs if src.endswith('/vk_framegen.cpp'))
        runtime=next(flags for src,flags in jobs if src.endswith('/vk_lossless.cpp'))
        if mode=='lossless':
            assert vendor and not neural, 'Lossless build does not select its native vendor sources exclusively'
            assert '-DHOOKSHOT_LOSSLESS' in frame and '-DHOOKSHOT_LOSSLESS' in runtime
            assert '-DHOOKSHOT_MIHAWKGEN' not in frame
            assert all('-DPS5_LOSSLESS_SOURCE' in flags for src,flags in vendor)
        else:
            assert neural and not vendor and '-DHOOKSHOT_MIHAWKGEN' in frame
            assert '-DHOOKSHOT_LOSSLESS' not in runtime
        assert not any('lossless_vma.cpp' in src for src,flags in jobs), 'Duplicate VMA implementation'
        assert sum(src.endswith('/vk_vma.cpp') for src,flags in jobs)==1
    print('PASS: PS5 native generator manifests, loader macros and single VMA implementation')


if __name__=='__main__':main()

# Execute the actual shell destination/creation statements with a spaced path.
linker=(ROOT/'ps5/tools/link.sh').read_text()
statements=linker.split('title_id=$(python3',1)[1].split('\n',1)[1].split('"$tool" self --sign',1)[0]
with tempfile.TemporaryDirectory() as work:
    root=Path(work)/'root';isolated=Path(work)/'candidate with spaces'
    subprocess.run(['bash','-eu','-c',statements],check=True,
                   env={**os.environ,'root':str(root),'PS5_DIST':str(isolated),'title_id':'PPSA93339'})
    assert (isolated/'PPSA93339/sce_module').is_dir(), 'POSIX linker ignores PS5_DIST'
    assert not (root/'dist').exists(), 'isolated build writes production dist'
