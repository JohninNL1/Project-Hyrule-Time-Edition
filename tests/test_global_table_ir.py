"""Emit shaders with Oberon's real translator and validate each load mode."""
from pathlib import Path
import hashlib
import sys
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# The offline bake's object names follow nx2/bake_mimo.py::build_shaderbatch.
# Compile sources newer than the bake in isolation, including the TUs affected by this ABI.
def main():
    bake = ROOT / 'work/bake'
    vk = ROOT / 'gpu/vk'
    include = next((ROOT / 'deps/cpm/spirv-headers').glob('*/include'))
    flags = ['-std=c++23', '-O1', '-DNDEBUG', '-w'] + [
        '-I' + str(d) for d in (vk/'eden', vk/'sirit/include', vk/'sirit/src', vk/'compat', ROOT/'gpu/compat', include)]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        objs = []
        for src in sorted((*((vk/'eden').rglob('*.cpp')), *((vk/'sirit/src').rglob('*.cpp')))):
            key = hashlib.sha1(str(src.relative_to(ROOT)).encode()).hexdigest()[:16] + '.o'
            obj = bake/'obj'/key
            if (not obj.exists() or obj.stat().st_mtime < src.stat().st_mtime
                    or src.name in {'spirv_emit_context.cpp','translate_program.cpp','collect_shader_info_pass.cpp'}):
                obj = tmp/key
                subprocess.run(['g++',*flags,'-c',src,'-o',obj], check=True)
            objs.append(obj)
        exe = tmp/'emit'
        subprocess.run(['g++',*flags,ROOT/'tests/global_table_ir.cpp',*objs,'-o',exe],check=True)
        subprocess.run([exe,tmp],check=True)
        subprocess.run([exe,tmp,'probe'],check=True)
        for mod in sorted(tmp.glob('*.spv')):
            subprocess.run(['spirv-val','--target-env','vulkan1.3','--uniform-buffer-standard-layout',mod], check=True)
        if sys.platform.startswith('linux'):
            gpu = tmp/'execute'
            vulkan = next((ROOT/'deps/cpm/vulkanheaders').glob('*/include'))
            subprocess.run(['g++',*flags,'-I'+str(vulkan),ROOT/'tests/global_table_vulkan.cpp','-l:libvulkan.so.1','-o',gpu],check=True)
            for mod in sorted(tmp.glob('execution*.spv')):
                result = subprocess.run([gpu,mod])
                if result.returncode not in (0,77):
                    result.check_returncode()
        print('Validated', len(list(tmp.glob('*.spv'))), 'SPIR-V modules')
if __name__ == '__main__':
    main()
