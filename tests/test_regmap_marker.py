"""Build and run gpu/vk/tests/regmap_marker_test.cpp: the Ampere -> Maxwell lowering's register map, including a 128-bit
global load across the reserved R206 boundary (Plus #2179: frozen Zora's Domain's rocks flashed pink and green)."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
ROOT = Path(__file__).resolve().parents[1]


def main():
    cxx = shutil.which('clang++') or shutil.which('g++')
    if not cxx:
        print('SKIP: no C++ compiler'); return
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / 'regmap_marker_test'
        subprocess.run([cxx, '-std=c++20', '-I', str(ROOT / 'gpu/vk/eden'), '-I', str(ROOT / 'gpu/vk/compat'),
                        str(ROOT / 'gpu/vk/tests/regmap_marker_test.cpp'), '-o', str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print(r.stdout.strip())
        if r.returncode or r.stdout.strip().splitlines()[-1:] != ['ok']:
            sys.exit('FAIL: register map')
    print('PASS: register map, 128-bit loads across the reserved boundary included')


if __name__ == '__main__':
    main()
