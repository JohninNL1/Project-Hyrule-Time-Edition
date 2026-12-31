"""Build the native PS5 shader-selection checker from the host preparer's objects."""
import argparse
import ctypes.util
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
OUT = ROOT / 'work/startup-bank/selection'
SOURCE = ROOT / 'gpu/prepared_selection_check.cpp'
PROOF = OUT / 'frontend-build.json'
DRIVER = ROOT / 'ps5/driver/manifest.json'

def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_identity():
    files = [
        SOURCE, SCRIPT, ROOT / 'nx2/offline_build_inputs.py',
        ROOT / 'nx2/build_offline_bank.py', ROOT / 'nx2/translator_files.py',
        ROOT / 'nx2/driver_recipe.py', ROOT / 'gpu/offline_program_bank.cpp',
        ROOT / 'gpu/vk/vk_progcache.cpp', ROOT / 'gpu/vk/vk_shader.cpp',
        ROOT / 'gpu/vk/vk_bank.cpp', ROOT / 'host/nvn_depth_mode.h',
        *sorted((ROOT / 'gpu').glob('offline*.h')),
        *sorted((ROOT / 'gpu/vk').glob('*.h')),
    ]
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(ROOT).as_posix().encode() + b'\0' + bytes.fromhex(sha256(path)))
    return digest.hexdigest()


def build():
    translator = runpy.run_path(str(ROOT / 'nx2/translator_files.py'))['stamp'](str(ROOT / 'gpu/vk'))
    recipe = runpy.run_path(str(ROOT / 'nx2/driver_recipe.py'))['stamp'](ROOT)
    driver = json.loads(DRIVER.read_text())['pipeline_cache']
    deps = Path(os.environ.get('PS5_DEPS', ROOT / 'deps'))
    flags = ['-std=c++23', '-O1', '-Wno-c++11-narrowing', '-DNDEBUG', '-DVK_NO_PROTOTYPES',
             '-ffunction-sections', '-fdata-sections', '-pthread', f'-DHYRULE_SHADER_STAMP=0x{translator}ull',
             f'-DHYRULE_DRIVER_RECIPE="{recipe}"', f'-DHYRULE_DRIVER_UUID="{driver["uuid"]}"',
             f'-DHYRULE_DRIVER_VENDOR={driver["vendor_id"]}', f'-DHYRULE_DRIVER_DEVICE={driver["device_id"]}']
    for name in ('host/posix', 'gpu/vk', 'gpu/vk/compat', 'gpu/compat', 'gpu/vk/eden',
                 'gpu/third_party/suyu', 'gpu/vk/sirit/include', 'gpu/vk/sirit/src'):
        flags.append('-I' + str(ROOT / name))
    for name in ('cpm/spirv-headers/vulkan-sdk-1.4.341.0/include',
                 'cpm/spirv-headers/vulkan-sdk-1.4.341.0/include/spirv/unified1',
                 'cpm/vulkanheaders/v1.4.345/include', 'zstd/include'):
        flags.append('-I' + str(deps / name))
    for header in ('algorithm', 'cstdio', 'cstdlib', 'cstring', 'functional', 'string', 'vector'):
        flags.extend(('-include', header))
    shared = sorted(path for path in (OUT.parent / 'tool').glob('*.o') if path.name != 'gpu_offline_program_bank.cpp.o')
    if not any(path.name == 'gpu_vk_vk_progcache.cpp.o' for path in shared):
        raise ValueError('Build nx2/build_offline_bank.py before building the shader-selection checker')
    OUT.mkdir(parents=True, exist_ok=True)
    executable = OUT / 'prepared_selection_check'
    zstd = os.environ.get('HYRULE_HOST_ZSTD')
    if not zstd:
        library = ctypes.util.find_library('zstd')
        if not library:
            raise ValueError('Install the host zstd library, or set HYRULE_HOST_ZSTD to its full path')
        zstd = library if os.path.isabs(library) else '-Wl,-l:' + library
    compiler = shlex.split(os.environ.get('HYRULE_HOST_CXX', 'clang++'))
    key = hashlib.sha256(repr((compiler, flags, zstd, [sha256(path) for path in shared])).encode()).hexdigest()
    sources = source_identity()
    if executable.is_file() and PROOF.is_file():
        proof = json.loads(PROOF.read_text())
        if (proof.get('key') == key and proof.get('sources_sha256') == sources and
                proof.get('executable_sha256') == sha256(executable)):
            return executable
    with tempfile.TemporaryDirectory(prefix='build-', dir=OUT) as temporary:
        temporary = Path(temporary)
        obj = temporary / 'checker.o'
        binary = temporary / 'prepared_selection_check'
        subprocess.run([*compiler, *flags, '-c', str(SOURCE), '-o', str(obj)], check=True)
        subprocess.run([*compiler, '-pthread', '-Wl,--gc-sections', str(obj), *map(str, shared),
                        zstd, '-o', str(binary)], check=True)
        if source_identity() != sources:
            raise ValueError('Shader-selection checker sources changed during build')
        proof = dict(schema=1, key=key, sources_sha256=sources, executable_sha256=sha256(binary),
                     translator_stamp=translator, recipe_sha256=recipe)
        proof_path = temporary / PROOF.name
        proof_path.write_text(json.dumps(proof, indent=2, sort_keys=True) + '\n')
        binary.replace(executable)
        proof_path.replace(PROOF)
    return executable


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(build())
