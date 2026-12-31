"""Both PC frontends must use the game's actual initial NVN depth convention."""
import pathlib
import re
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    runtime = (ROOT / 'host/nvn_native.c').read_text()
    initial = re.search(r'static volatile LONG depth_minus_w = ([^;]+);', runtime)[1]
    callback = re.search(r'int nvn_depth_minus_w\(void\)\s*\{[^}]+\}', runtime)[0]
    source = '#include <cassert>\n'
    header = ROOT / 'host/nvn_depth_mode.h'
    if header.exists():
        source += '#include "host/nvn_depth_mode.h"\n'
    source += 'using LONG = long;\nstatic volatile LONG depth_minus_w = ' + initial + ';\n' + callback + '\n'
    for name in ('program_bank', 'driver_cache'):
        text = (ROOT / ('gpu/offline_' + name + '.cpp')).read_text()
        function = re.search(r'int depth\(\)\s*\{[^}]+\}', text)[0]
        source += 'namespace ' + name + ' { ' + function + ' }\n'
    source += '''int main() {
        assert(nvn_depth_minus_w() == 1); // Observed on the target PS5 before cache admission.
        assert(program_bank::depth() == nvn_depth_minus_w());
        assert(driver_cache::depth() == nvn_depth_minus_w());
    }'''
    with tempfile.TemporaryDirectory() as temp:
        src = pathlib.Path(temp) / 'depth.cpp'
        exe = pathlib.Path(temp) / 'depth'
        src.write_text(source)
        subprocess.run(['c++', '-std=c++20', '-I' + str(ROOT), str(src), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print('PASS: both PC frontends match the actual initial NVN depth callback')


if __name__ == '__main__':
    main()
