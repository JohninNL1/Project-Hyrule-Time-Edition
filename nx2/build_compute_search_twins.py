"""Build the PS5 compute search-twin preparer from the host preparer's objects.

The tool (gpu/compute_search_twins.cpp) includes the seed producer unchanged and links the same translator,
serializer and zstd objects as nx2/build_offline_bank.py, so its twins come from the sealed target model.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import subprocess
import tempfile

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[1]
SOURCE = ROOT / 'gpu/compute_search_twins.cpp'


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_identity():
    files = [SOURCE, SCRIPT, ROOT / 'nx2/build_prepared_selection_check.py', ROOT / 'nx2/offline_build_inputs.py',
             ROOT / 'nx2/build_offline_bank.py', ROOT / 'nx2/translator_files.py', ROOT / 'gpu/offline_program_bank.cpp',
             ROOT / 'gpu/vk/vk_progcache.cpp', ROOT / 'gpu/vk/vk_shader.cpp', ROOT / 'gpu/vk/vk_bank.cpp',
             ROOT / 'host/nvn_depth_mode.h', *sorted((ROOT / 'gpu').glob('offline*.h')), *sorted((ROOT / 'gpu/vk').glob('*.h'))]
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(ROOT).as_posix().encode() + b'\0' + bytes.fromhex(sha256(path)))
    return digest.hexdigest()


def build(tool_objects=ROOT / 'work/startup-bank/tool', out=ROOT / 'work/compute-search/twins'):
    """Compile into out/compute_search_twins with a frontend-build.json proof; reuse an unchanged build."""
    tool_objects, out = Path(tool_objects), Path(out)
    translator = runpy.run_path(str(ROOT / 'nx2/translator_files.py'))['stamp'](str(ROOT / 'gpu/vk'))
    deps = Path(os.environ.get('PS5_DEPS', ROOT / 'deps'))
    flags = ['-std=c++23', '-O1', '-Wno-c++11-narrowing', '-DNDEBUG', '-DVK_NO_PROTOTYPES', '-ffunction-sections',
             '-fdata-sections', '-pthread', f'-DHYRULE_SHADER_STAMP=0x{translator}ull']
    for name in ('host/posix', 'gpu/vk', 'gpu/vk/compat', 'gpu/compat', 'gpu/vk/eden', 'gpu/third_party/suyu',
                 'gpu/vk/sirit/include', 'gpu/vk/sirit/src'):
        flags.append('-I' + str(ROOT / name))
    for name in ('cpm/spirv-headers/vulkan-sdk-1.4.341.0/include', 'cpm/spirv-headers/vulkan-sdk-1.4.341.0/include/spirv/unified1',
                 'cpm/vulkanheaders/v1.4.345/include', 'zstd/include'):
        flags.append('-I' + str(deps / name))
    for header in ('algorithm', 'cstdio', 'cstdlib', 'cstring', 'functional', 'string', 'vector'):
        flags.extend(('-include', header))
    shared = sorted(p for p in tool_objects.glob('*.o') if p.name != 'gpu_offline_program_bank.cpp.o')
    if not any(p.name == 'gpu_vk_vk_progcache.cpp.o' for p in shared):
        raise ValueError('Build nx2/build_offline_bank.py before building the compute search-twin preparer')
    zstd = os.environ.get('HYRULE_HOST_ZSTD')
    if not zstd:
        import ctypes.util
        library = ctypes.util.find_library('zstd')
        if not library:
            raise ValueError('Install the host zstd library, or set HYRULE_HOST_ZSTD to its full path')
        zstd = library if os.path.isabs(library) else '-Wl,-l:' + library
    compiler = shlex.split(os.environ.get('HYRULE_HOST_CXX', 'clang++'))
    key = hashlib.sha256(repr((compiler, flags, zstd, [sha256(p) for p in shared])).encode()).hexdigest()
    sources = source_identity()
    out.mkdir(parents=True, exist_ok=True)
    executable, proof_path = out / 'compute_search_twins', out / 'frontend-build.json'
    if executable.is_file() and proof_path.is_file():
        proof = json.loads(proof_path.read_text())
        if proof.get('key') == key and proof.get('sources_sha256') == sources and proof.get('executable_sha256') == sha256(executable):
            return executable
    with tempfile.TemporaryDirectory(prefix='build-', dir=out) as temporary:
        temporary = Path(temporary)
        obj, binary = temporary / 'twins.o', temporary / 'compute_search_twins'
        subprocess.run([*compiler, *flags, '-c', str(SOURCE), '-o', str(obj)], check=True)
        subprocess.run([*compiler, '-pthread', '-Wl,--gc-sections', str(obj), *map(str, shared), zstd, '-o', str(binary)], check=True)
        if source_identity() != sources:
            raise ValueError('Compute search-twin preparer sources changed during build')
        proof = dict(schema=1, key=key, sources_sha256=sources, executable_sha256=sha256(binary), translator_stamp=translator)
        (temporary / proof_path.name).write_text(json.dumps(proof, indent=2, sort_keys=True) + '\n')
        binary.replace(executable)
        (temporary / proof_path.name).replace(proof_path)
    return executable


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--objects', type=Path, default=ROOT / 'work/startup-bank/tool')
    parser.add_argument('--out', type=Path, default=ROOT / 'work/compute-search/twins')
    args = parser.parse_args()
    print(build(args.objects, args.out))
