"""Exercise bulk/fragmented SHA-256 against hashlib and require the x86 SHA path."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = r'''
#include "sha256.h"
#include <chrono>
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc, char** argv) {
 std::ifstream input(argv[1], std::ios::binary);
 std::vector<char> bytes{std::istreambuf_iterator<char>(input), {}};
 const size_t chunk = std::stoull(argv[2]);
 mkwvk::asset_hash::Sha256 hash;
 for(size_t at=0; at<bytes.size();) {
  const size_t n=std::min(chunk, bytes.size()-at);
  hash.update(bytes.data()+at,n); at+=n;
 }
 std::puts(hash.finish().c_str());
}
'''
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        (d / 'test.cpp').write_text(source)
        executables = []
        for mode, flags in [('native', []), ('portable', ['-DHYRULE_SHA256_PORTABLE'])]:
            exe = d / mode
            subprocess.run(['clang++', '-std=c++20', '-O2', *flags,
                            '-I' + str(ROOT / 'gpu/vk'), str(d / 'test.cpp'), '-o', str(exe)], check=True)
            executables.append(exe)
        for length in (0, 1, 55, 56, 63, 64, 65, 127, 128, 129, 1000000, 4194421):
            data = (bytes(range(256)) * ((length + 255) // 256))[:length]
            path = d / 'input'
            path.write_bytes(data)
            expected = hashlib.sha256(data).hexdigest()
            for exe in executables:
                for chunk in (1, 63, 64, 65, 4093, 4194304):
                    result = subprocess.check_output([str(exe), str(path), str(chunk)], text=True).strip()
                    assert result == expected, (exe.name, length, chunk, result, expected)
        objdump = ROOT / 'deps/llvm/bin/llvm-objdump'
        tool = str(objdump) if objdump.exists() else shutil.which('objdump')
        assert tool, 'An object disassembler is required for the SHA instruction check'
        native = subprocess.check_output([tool, '-d', str(executables[0])], text=True)
        portable = subprocess.check_output([tool, '-d', str(executables[1])], text=True)
        assert 'sha256rnds2' in native and 'sha256msg1' in native and 'sha256msg2' in native, \
            'Bulk checksum still uses scalar SHA-256; no hardware SHA round/message instructions'
        assert 'sha256rnds2' not in portable
    print('PASS: bulk and fragmented native/portable SHA-256 match hashlib at padding and block boundaries')


if __name__ == '__main__':
    main()
