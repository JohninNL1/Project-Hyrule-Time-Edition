"""Check both physical guest layouts against host/hos.h and NVN's 4 GiB virtual window.
The runtime and emitter share guest_page_layout.h. test_global_table_ir.py verifies the
window constants in PC-emitted PS5 SPIR-V, including the 1 TiB virtual base.
"""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile
ROOT = Path(__file__).resolve().parents[1]


def layout(hos, ps5):
    """HOS_HEAP_BASE and the end of the guest window for that platform, from host/hos.h"""
    def pick(name):
        found = list(re.finditer(r'^#define ' + name + r' (.+)$', hos, re.M))
        ok = len(found) == 2 and '#else' in hos[found[0].end():found[1].start()]
        if ok:   # (the first under #ifdef __PROSPERO__, the second under its #else)
            before = [m.group(0) for m in re.finditer(r'^#(?:ifdef|ifndef|if|else|endif).*$', hos[:found[0].start()], re.M)]
            ok = bool(before) and before[-1].startswith('#ifdef __PROSPERO__')
        if not ok:
            raise SystemExit('FAIL: host/hos.h no longer defines %s per platform as this test reads it' % name)
        text = found[0 if ps5 else 1].group(1).split('/*')[0].strip()
        return eval(text.replace('ULL', ''))
    return pick('HOS_HEAP_BASE'), pick('HOS_GUEST_SPACE')


FIXTURE = r"""
#include "page_table_census.h"
#include <cstdio>
#include <cstdlib>
using namespace mkwvk;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d %s\n", __LINE__, #x); std::exit(1); } } while (0)
int main() {
    const uint64_t heap = HEAP_BASE, end = SPACE_END;
    CHECK(sizeof kPageWindows / sizeof kPageWindows[0] == 3);
    const PageWindow& a = kPageWindows[0];
    const PageWindow& b = kPageWindows[1];
    CHECK(a.base == heap);                    // (window one: from the heap's base)
    CHECK(b.base + b.bytes == end);           // (window two: up to the end of the guest's space)
    CHECK(a.base + a.bytes <= b.base);        // (apart)
    CHECK(a.bytes == (8ull << 30) && b.bytes == (4ull << 30));
    CHECK(a.first == 0 && b.first == a.bytes >> 12);
    const PageWindow& v = kPageWindows[2];
    CHECK(v.base == (1ull << 40) && v.bytes == (4ull << 30));
    CHECK(v.first == ((a.bytes+b.bytes)>>12));
    CHECK(kPageTableEntries == (a.bytes + b.bytes + v.bytes) >> 12);
    CHECK(page_table_outside(heap, heap + 0x1000) == 0);
    CHECK(page_table_outside(heap - 0x1000, heap) == 0x1000);
    CHECK(page_table_outside(end - 0x1000, end) == 0);
    CHECK(page_table_outside(end, end + 0x1000) == 0x1000);
#ifdef __PROSPERO__
    // (addresses the console's log gave OoT's culling buffers and a region near the top, 2026-11-16)
    CHECK(page_table_outside(0x578860000ull, 0x578861000ull) == 0);
    CHECK(page_table_outside(0x57fc0e000ull, 0x57fc0f000ull) == 0);
    CHECK(page_table_outside(0xfd8000000ull, 0xfd8001000ull) == 0);
    CHECK(page_table_outside(heap, heap + (6894ull << 20)) == 0);   // (the whole heap the game asks for: 6894 MB)
#endif
    std::puts("PASS");
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--cxx', default='clang++')
    a = parser.parse_args()
    vk = a.source / 'gpu/vk'
    hos = (a.source / 'host/hos.h').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='page-windows-') as tmp:
        folder = Path(tmp)
        cpp = folder / 'fixture.cpp'
        cpp.write_text(FIXTURE, encoding='utf-8')
        for ps5 in (False, True):
            who = 'the console' if ps5 else 'the PC'
            heap, end = layout(hos, ps5)
            exe = folder / ('fixture_ps5' if ps5 else 'fixture_pc')
            cmd = [a.cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', '-I' + str(vk), '-DHEAP_BASE=%dull' % heap,
                   '-DSPACE_END=%dull' % end]
            cmd += (['-D__PROSPERO__'] if ps5 else []) + [str(cpp), '-o', str(exe)]
            subprocess.run(cmd, cwd=folder, check=True)
            if subprocess.run([str(exe)]).returncode:
                raise SystemExit('FAIL: %s: the page table\'s windows are not its guest layout (heap %#x, end %#x)' % (who, heap, end))
            print('PASS: %s: the table maps the heap from %#x and the 4 GB below %#x' % (who, heap, end))


if __name__ == '__main__':
    main()
