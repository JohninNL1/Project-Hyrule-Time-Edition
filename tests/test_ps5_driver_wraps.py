"""The driver's calls host/ps5/win32_ps5.c stands in front of (--wrap), against a stand-in driver:

- the count of finished submissions stays right when a submission is handed over and finished between a thread's two reads
  (the driver's own order gives a number near 2^64 there and keeps it), and the driver's broken count is put right;
- a wait returns when its submission is done, at its deadline, or after 10 s without progress, and sleeps 100 us at a time;
- another queue layout, or HOS_PS5_SEQ=0, leaves the driver's functions;
- small buffers go back 20 ms late and in order, at most 1,024 and 32 MiB of them; large ones at once;
- both link recipes wrap the same names, and each has its __wrap_.

python -I -B tests/test_ps5_driver_wraps.py [--cc clang]
"""
import argparse
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import between, block

ROOT = Path(__file__).resolve().parents[1]
PRE = r'''
#define _GNU_SOURCE
#include <pthread.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#define __builtin_ia32_pause() ((void)0)
typedef struct { int64_t QuadPart; } LARGE_INTEGER;
static int64_t clock_ns = 1000000000;
static int QueryPerformanceCounter(LARGE_INTEGER *c) { c->QuadPart = clock_ns; return 1; }
int64_t os_time_get_nano(void) { return clock_ns += 1000; }   /* (a look at the clock takes a microsecond) */
static int said_hang;
static void hos_ps5_klog_now(const char *f, ...) { (void)f; }
static void hos_ps5_klog_terminal(const char *f, ...) { said_hang += strstr(f, "gpu hang") != NULL; }
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
'''
FAKE = r'''
/* ---- the stand-in driver ---- */
static _Alignas(16) unsigned char queue[0x40078 + 24];
static struct radv_queue_counts *counts = (struct radv_queue_counts *)(queue + 0x40078);
static void (*between_reads)(void);
static int real_polls, real_waits, sleeps, slept_us;
void radv_ps5_cpu_flush(const void *a, size_t n) { (void)a, (void)n; if (between_reads) between_reads(); }
uint64_t __real_radv_ps5_queue_poll(void *q) {   /* (the driver's: the number first, the word after it) */
    (void)q;
    real_polls++;
    const uint64_t submitted = counts->submitted;
    radv_ps5_cpu_flush(NULL, 4);
    const uint64_t done = submitted - (uint32_t)((uint32_t)submitted - *counts->marker);
    if (done > counts->completed) counts->completed = done;
    return counts->completed;
}
_Bool __real_radv_ps5_queue_wait_seq(void *q, uint64_t seq, uint64_t until) { (void)q, (void)seq, (void)until; real_waits++; return 1; }
static int finish_after;   /* (sleeps until the GPU finishes one more; 0: never) */
void __real_radv_ps5_sleep_us(unsigned us) {
    sleeps++, slept_us = (int)us, clock_ns += us * 1000LL;
    if (finish_after && !--finish_after) ++*counts->marker;
}
static void one_more(void) { between_reads = NULL; counts->submitted++, *counts->marker = (uint32_t)counts->submitted; }

struct freed { uint8_t *cpu; } freed[4096];
static int nfreed;
void __real_radv_ps5_memory_free(struct gpu_block *b) { freed[nfreed++].cpu = b->cpu; memset(b, 0, sizeof *b), b->physical = -1; }

static void test_seq(const char *mode) {
    void *at = mmap((void *)0x200000000, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0);
    CHECK(at == (void *)0x200000000);
    counts->marker = at, counts->submitted = 5, counts->completed = 3, *counts->marker = 4;
    if (!strcmp(mode, "layout")) counts->marker = malloc(4), *counts->marker = 4;
    const uint64_t first = __wrap_radv_ps5_queue_poll(queue);
    CHECK(first == 4);
    if (strcmp(mode, "on")) {
        CHECK(real_polls == 1);
        __wrap_radv_ps5_queue_wait_seq(queue, 5, 0);
        CHECK(real_waits == 1);
        between_reads = one_more;
        CHECK(__wrap_radv_ps5_queue_poll(queue) > 1ull << 40);   /* (what it is for: the driver's order breaks its count) */
        return;
    }
    CHECK(real_polls == 0);
    between_reads = one_more;   /* (handed over and finished between the two reads) */
    CHECK(__wrap_radv_ps5_queue_poll(queue) == 6);
    CHECK(seq_saved == 1);
    counts->submitted = 9;
    CHECK(__wrap_radv_ps5_queue_poll(queue) == 6);
    counts->submitted = 6;
    between_reads = one_more;
    __real_radv_ps5_queue_poll(queue);   /* (vkQueueWaitIdle's, within the driver's file) */
    CHECK(counts->completed > 1ull << 40);
    CHECK(__wrap_radv_ps5_queue_poll(queue) == 7 && counts->completed == 7);
    /* the 32-bit word wraps round */
    counts->submitted = 0x100000003ull, *counts->marker = 0xfffffffeu;
    CHECK(__wrap_radv_ps5_queue_poll(queue) == 0xfffffffeull);
    *counts->marker = 2;
    CHECK(__wrap_radv_ps5_queue_poll(queue) == 0x100000002ull);
    /* waits */
    CHECK(__wrap_radv_ps5_queue_wait_seq(queue, 0x100000002ull, 0) && !sleeps);
    finish_after = 3;
    const int64_t t0 = clock_ns;
    CHECK(__wrap_radv_ps5_queue_wait_seq(queue, 0x100000003ull, UINT64_MAX));
    CHECK(sleeps == 3 && slept_us == (getenv("HOS_RADV_WAIT_SLEEP_US") ? 1000 : 100) && clock_ns - t0 >= 1500000);
    counts->submitted++;
    CHECK(!__wrap_radv_ps5_queue_wait_seq(queue, 0x100000004ull, (uint64_t)clock_ns + 5000000) && !said_hang);
    const int64_t t1 = clock_ns;
    CHECK(!__wrap_radv_ps5_queue_wait_seq(queue, 0x100000004ull, UINT64_MAX) && said_hang == 1);
    CHECK(clock_ns - t1 >= 10000000000ll && clock_ns - t1 < 11000000000ll);
    CHECK(!real_polls || real_polls == 1);
    CHECK(!real_waits);
    __wrap_radv_ps5_sleep_us(50);
    CHECK(slept_us == 50);
}

static struct gpu_block block_of(uintptr_t at, uint64_t bytes) {
    struct gpu_block b = {0};
    b.cpu = (uint8_t *)at, b.bytes = bytes, b.physical = 7;
    return b;
}
static void test_free(const char *mode) {
    struct gpu_block none = {0}, a = block_of(0x1000, 65536), big = block_of(0x2000, 2 << 20);
    __wrap_radv_ps5_memory_free(&none);
    CHECK(nfreed == 0);
    __wrap_radv_ps5_memory_free(&a);
    CHECK(!a.cpu && a.physical == -1);
    if (!strcmp(mode, "off")) { CHECK(nfreed == 1); return; }
    CHECK(nfreed == 0);
    clock_ns += 19000000;
    __wrap_radv_ps5_memory_free(&big);
    CHECK(nfreed == 1 && freed[0].cpu == (uint8_t *)0x2000 && !big.cpu);
    clock_ns += 1000000;
    a = block_of(0x3000, 4096);
    __wrap_radv_ps5_memory_free(&a);
    CHECK(nfreed == 2 && freed[1].cpu == (uint8_t *)0x1000);
    clock_ns += 20000000;
    big = block_of(0x4000, 2 << 20);
    __wrap_radv_ps5_memory_free(&big);
    CHECK(nfreed == 4 && freed[3].cpu == (uint8_t *)0x3000);
    /* no more than 32 MiB, and no more than 1,024, whatever the clock says; in order */
    nfreed = 0;
    for (int i = 0; i < 40; i++) { a = block_of(0x10000 + i, 1 << 20); __wrap_radv_ps5_memory_free(&a); }
    CHECK(nfreed == 8);
    for (int i = 0; i < 8; i++) CHECK(freed[i].cpu == (uint8_t *)(uintptr_t)(0x10000 + i));
    clock_ns += 20000000;
    for (int i = 0; i < 1100; i++) { a = block_of(0x20000 + i, 4096); __wrap_radv_ps5_memory_free(&a); }
    CHECK(nfreed == 40 + 1100 - 1024);
    CHECK(freed[40].cpu == (uint8_t *)0x20000 && freed[nfreed - 1].cpu == (uint8_t *)(uintptr_t)(0x20000 + 1100 - 1024 - 1));
}
int main(int argc, char **argv) {
    (void)argc;
    if (!strcmp(argv[1], "seq")) test_seq(argv[2]); else test_free(argv[2]);
    return 0;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="clang" if platform.system() == "Darwin" else "gcc")
    a = p.parse_args()
    s = (ROOT / "host/ps5/win32_ps5.c").read_text(encoding="utf-8")
    source = PRE + between(s, "struct gpu_block {", "void __wrap_radv_ps5_memory_free") + \
        block(s, "void __wrap_radv_ps5_memory_free") + "\n" + \
        between(s, "void __real_radv_ps5_sleep_us(unsigned us);", "/* (after Longshot Oberon's KP1)") + FAKE
    names = {}
    for name, pattern in (("link.sh", r"for name in (radv_ps5_queue_poll.*?); do"), ("link.py", r'for name in \("(radv_ps5_queue_poll.*?)"\)\.split')):
        text = (ROOT / "ps5/tools" / name).read_text(encoding="utf-8")
        names[name] = re.sub(r'[\\"\s]+', " ", re.search(pattern, text, re.S).group(1)).split()
    assert names["link.sh"] == names["link.py"], names
    for name in names["link.sh"]:
        assert re.search(r"\b__wrap_%s\(" % re.escape(name), s), name
    arch = ["-arch", "x86_64"] if platform.system() == "Darwin" else []   # (0x200000000 is taken in an arm64 process there)
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "wraps.c").write_text(source, encoding="utf-8")
        subprocess.run([a.cc, "-std=gnu11", "-O1", "-w", *arch, str(t / "wraps.c"), "-lpthread", "-o", str(t / "wraps")], check=True)
        for args, env in ((("seq", "on"), {}), (("seq", "on"), {"HOS_RADV_WAIT_SLEEP_US": "0"}), (("seq", "off"), {"HOS_PS5_SEQ": "0"}),
                          (("seq", "layout"), {}), (("free", "on"), {}), (("free", "off"), {"HOS_PS5_GPU_FREE_MS": "0"})):
            clean = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
            subprocess.run([str(t / "wraps"), *args], check=True, env={**clean, **env}, timeout=60)
    print("PASS: the driver's wrapped calls")


if __name__ == "__main__":
    main()
