"""HOS_OCB_PRELOAD (Longshot #2900): no neighbouring map preloaded during play, game-free, against host/oot_ocb_hold.h with a
fake manager in a byte array. Unset/0/other: the update goes on with no unit (-1); 1/on: the game's choice. A manager laid
out otherwise, or a direct request in (+0x28): the game's choice either way."""
from pathlib import Path
import shutil
import subprocess
import tempfile
ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "oot_ocb_hold.h"
static unsigned char mem[0x2000];
#define MGR 0x1000ULL
static uint64_t ld(void *ctx, uint64_t a, int size) { uint64_t v = 0; memcpy(&v, mem + (a - MGR), (size_t)size); return v; }
static void st(uint64_t a, uint64_t v, int size) { memcpy(mem + (a - MGR), &v, (size_t)size); }
int main(void) {
    assert(!oot_ocb_preload_on(NULL) && !oot_ocb_preload_on("") && !oot_ocb_preload_on("0") && !oot_ocb_preload_on("off"));
    assert(!oot_ocb_preload_on("10") && !oot_ocb_preload_on("onx"));
    assert(oot_ocb_preload_on("1") && oot_ocb_preload_on("on"));
    st(MGR, OCB_VTABLE, 8);
    st(MGR + OCB_CURRENT, MGR + OCB_CURRENT_BUF, 8); st(MGR + OCB_CURRENT_CAP, OCB_PATH_MAX, 4);
    st(MGR + OCB_PENDING, MGR + OCB_PENDING_BUF, 8); st(MGR + OCB_PENDING_CAP, OCB_PATH_MAX, 4);
    assert(oot_ocb_layout(ld, 0, MGR));
    assert(oot_ocb_none(ld, 0, MGR, 3) == -1);           /* a neighbour chosen: none goes on */
    assert(oot_ocb_none(ld, 0, MGR, -1) == -1);
    st(MGR + OCB_DIRECT, 1, 1);
    assert(oot_ocb_none(ld, 0, MGR, 3) == 3);            /* a direct request: the game's own */
    st(MGR + OCB_DIRECT, 0, 1);
    st(MGR, 0x1234, 8);
    assert(oot_ocb_none(ld, 0, MGR, 5) == 5);            /* another layout (vtable): the game's own */
    puts("ok");
    return 0;
}
'''


def main():
    cc = shutil.which('cc') or shutil.which('clang') or shutil.which('gcc')
    if not cc:
        print('SKIP: no C compiler'); return
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'ocb.c'; src.write_text(FIXTURE); exe = Path(tmp) / 'ocb'
        subprocess.run([cc, '-std=c11', '-Wall', '-Werror', '-I', str(ROOT / 'host'), str(src), '-o', str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        assert r.returncode == 0 and r.stdout.strip() == 'ok', r.stdout + r.stderr
    source = (ROOT / 'host/oot_ocb_hold.c').read_text()
    assert 'if (no_preload) out = oot_ocb_none(guest_load, c, mgr, want);' in source
    assert 'no_preload = !oot_ocb_preload_on(getenv("HOS_OCB_PRELOAD"));' in source
    print('PASS: no neighbouring map preloaded during play unless HOS_OCB_PRELOAD=1; direct requests and other layouts kept')


if __name__ == '__main__':
    main()
