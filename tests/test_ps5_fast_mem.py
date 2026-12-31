"""host/ps5/fast_mem.c gives memcmp's results and reads no byte past either end; HOS_FAST_MEMCMP=0 gives the same results.

python -I -B tests/test_ps5_fast_mem.py [--cc clang]
"""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r'''
#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#include <signal.h>
#include <sys/mman.h>
static sigjmp_buf no_avx2;
static void ill(int s) { (void)s; siglongjmp(no_avx2, 1); }
int hyrule_memcmp(const void *a, const void *b, size_t n);
int hos_fast_mem_env(void);
static unsigned char *guarded(void) {   /* (two pages: the second may not be read) */
    unsigned char *p = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED || mprotect(p + 16384, 16384, PROT_NONE)) exit(3);
    return p;
}
static int slow(const unsigned char *a, const unsigned char *b, size_t n) {
    for (size_t i = 0; i < n; i++) if (a[i] != b[i]) return (int)a[i] - (int)b[i];
    return 0;
}
int main(void) {
    signal(SIGILL, ill);   /* (tried, not asked: Rosetta runs AVX2 and does not announce it) */
    if (sigsetjmp(no_avx2, 1)) return 77;
    __asm__ volatile("vpcmpeqb %%ymm0, %%ymm0, %%ymm0" ::: "xmm0");
    const char *e = getenv("HOS_FAST_MEMCMP");
    if (hos_fast_mem_env() != !(e && !strcmp(e, "0"))) return 4;
    unsigned char *pa = guarded(), *pb = guarded();
    unsigned seed = 1;
    long checks = 0;
    for (size_t n = 0; n <= 300; n++)
        for (int back = 0; back < 3; back++) {   /* (ending at the page's end, and 1 and 7 bytes before it) */
            const size_t off = back == 0 ? 0 : back == 1 ? 1 : 7;
            unsigned char *a = pa + 16384 - n - off, *b = pb + 16384 - n - (off ? off - 1 : 0);
            for (size_t i = 0; i < n; i++) a[i] = b[i] = (unsigned char)((seed = seed * 1103515245u + 12345u) >> 16);
            if (hyrule_memcmp(a, b, n)) return 5;
            for (size_t at = 0; at < n; at++) {
                const unsigned char was = b[at];
                for (int k = 0; k < 2; k++) {
                    b[at] = (unsigned char)(k ? was + 200 : was ^ 0x80);
                    unsigned char tail = 0;
                    if (at + 1 < n) tail = b[n - 1], b[n - 1] ^= 0xff;   /* (a later difference must not count) */
                    if (hyrule_memcmp(a, b, n) != slow(a, b, n)) { printf("n %zu at %zu\n", n, at); return 6; }
                    if (at + 1 < n) b[n - 1] = tail;
                    checks++;
                }
                b[at] = was;
            }
        }
    printf("%ld compares\n", checks);
    return 0;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="clang" if platform.system() == "Darwin" else "gcc")
    a = p.parse_args()
    if platform.machine().lower() not in ("x86_64", "amd64") and platform.system() != "Darwin":
        print("not an x86-64 machine: not run")
        return
    arch = ["-arch", "x86_64"] if platform.system() == "Darwin" else []
    source = (ROOT / "host/ps5/fast_mem.c").read_text(encoding="utf-8")
    if "clang" not in a.cc:   # (gcc has no no_builtin attribute: the option says it for the whole file)
        source = source.replace('no_builtin("memcmp", "bcmp"), ', "")
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "fast_mem.c").write_text(source, encoding="utf-8")
        (t / "main.c").write_text(FIXTURE, encoding="utf-8")
        subprocess.run([a.cc, "-O2", "-fno-builtin", *arch, str(t / "fast_mem.c"), str(t / "main.c"), "-o", str(t / "run")], check=True)
        for value in (None, "0", "1"):
            env = {k: v for k, v in os.environ.items() if k != "HOS_FAST_MEMCMP"}
            if value is not None:
                env["HOS_FAST_MEMCMP"] = value
            r = subprocess.run([str(t / "run")], env=env, timeout=60)
            if r.returncode == 77:
                print("NOT RUN: this machine has no AVX2")
                return
            assert r.returncode == 0, (value, r.returncode)
    print("PASS: the title's memcmp is memcmp")


if __name__ == "__main__":
    main()
