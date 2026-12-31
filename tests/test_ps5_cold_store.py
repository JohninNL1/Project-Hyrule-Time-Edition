"""The console's guest memory (host/ps5/win32_ps5.c: commits, decommits, counted pins, the zero reclaim, the cold store and the
memory guard), run as it is over a file mapped as the kernel's direct memory would be.
- The scenes (test_ps5_cold_store_scenes.c): its steps one by one, with what another thread would do done at the worst moment, and every
  byte, unit of memory, extent count, mark and protection compared after each.
- The controls: the same with a fault planted in the store, each of which the scenes must notice.
- Under load: its threads and others that use the memory as the game, its file calls and the GPU's imports do. Time runs 40 times as fast.
Any lost write, stale unit, lost memory, inaccessible pinned page or fault the console would take for a crash fails.

python -I -B tests/test_ps5_cold_store.py [--cc cc] [--seconds 5] [--seeds 6] [--no-controls]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRE = r'''
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#ifdef __APPLE__
#include <sys/ucontext.h>
#else
#include <ucontext.h>
#endif
#include <unistd.h>
#include "zero_first.h"
#define MAX_PATH 1024
#define UNIT 0x10000ULL
#define PIECE (16ULL << 30)
#define BLOCK (64ULL << 20)
#define GPU_RW 0x30
#define DIRECT_TYPE 12
#define PS5_KERNEL_MAP_FIXED 0x10
#define PS5_KERNEL_PROT_CPU_READ 1
#define PS5_KERNEL_PROT_CPU_WRITE 2
#define UNITS 5120ULL          /* the window: 320 MiB */
#define DIRECT (768ULL << 20)
#define SPEED 40
static uint8_t *guest;
#define HOS_PS5_GUEST_LO ((uintptr_t)guest)
#define HOS_PS5_GUEST_HI (HOS_PS5_GUEST_LO + UNITS * UNIT)
#define GUEST_UNITS UNITS
typedef union { int64_t QuadPart; } LARGE_INTEGER;
static void fail(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    _exit(1);
}
static int quiet = 1, manual;
static char said[2][400];   /* (the last two lines) */
static volatile int minutes_said;
static void hos_ps5_klog_now(const char *fmt, ...) {
    va_list ap;
    memcpy(said[0], said[1], sizeof said[0]);
    if (strstr(fmt, "cold store: this minute")) minutes_said++;
    va_start(ap, fmt);
    if (vsnprintf(said[1], sizeof said[1], fmt, ap) > 318) fail("a line of the log is cut: %s", said[1]);   /* (the console's holds 320) */
    va_end(ap);
    if (manual && strstr(fmt, "write failed")) return;   /* (a scene's own doing) */
    if (quiet && !strstr(fmt, "NOT read back") && !strstr(fmt, "could not") && !strstr(fmt, "failed")) return;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
}
static int64_t real_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000LL + t.tv_nsec; }
static int64_t start_ns;
/* (the scenes: the clock stands still but for them, no thread is started, and each is told of the calls below as they are made) */
static int refuse_memory, any_ms = 1500;
static int64_t manual_ns = 1000;
static void (*at_protect)(uint64_t u, uint64_t n, int prot), (*at_away)(uint64_t u, uint64_t n, int prot), (*at_map)(void), (*at_lock)(pthread_mutex_t *m);
static int64_t game_ns(void) { return manual ? manual_ns : (real_ns() - start_ns) * SPEED + 1000; }
static void QueryPerformanceCounter(LARGE_INTEGER *c) { c->QuadPart = game_ns(); }
static int sceKernelUsleep(unsigned us) { struct timespec t = {0, 0}; const int64_t ns = us * 1000LL / SPEED;
    t.tv_sec = ns / 1000000000, t.tv_nsec = ns % 1000000000; return nanosleep(&t, NULL); }
/* ---- the kernel: direct memory is a file, a mapping of it a shared mapping */
static int direct_fd;
static uint8_t taken[DIRECT / UNIT];       /* (1: allocated) */
static uint8_t prot_of[UNITS];             /* (the window's protection; 0x80: mapped) */
static pthread_mutex_t kernel_lock = PTHREAD_MUTEX_INITIALIZER;
static int64_t sceKernelGetDirectMemorySize(void) { return (int64_t)DIRECT; }
static int sceKernelAllocateDirectMemory(int64_t lo, int64_t hi, uint64_t size, uint64_t align, int type, int64_t *at) {
    (void)lo, (void)hi, (void)align, (void)type;
    if (refuse_memory) return -12;
    pthread_mutex_lock(&kernel_lock);
    for (uint64_t i = 0, run = 0; i < DIRECT / UNIT; i++) {
        run = taken[i] ? 0 : run + 1;
        if (run * UNIT < size) continue;
        memset(taken + i + 1 - run, 1, run);
        *at = (int64_t)((i + 1 - run) * UNIT);
        pthread_mutex_unlock(&kernel_lock);
        return 0;
    }
    pthread_mutex_unlock(&kernel_lock);
    return -12;
}
static int sceKernelReleaseDirectMemory(int64_t at, size_t size) {
    static uint8_t poison[UNIT];
    memset(poison, 0xaa, sizeof poison);   /* (memory given back while a unit is still on it: that unit reads this) */
    for (uint64_t i = 0; i < size / UNIT; i++)
        if (pwrite(direct_fd, poison, UNIT, at + (int64_t)(i * UNIT)) != (ssize_t)UNIT) fail("direct memory");
    pthread_mutex_lock(&kernel_lock);
    for (uint64_t i = at / UNIT; i < (at + size) / UNIT; i++) { if (!taken[i]) fail("released twice"); taken[i] = 0; }
    pthread_mutex_unlock(&kernel_lock);
    return 0;
}
int sceKernelDirectMemoryQuery(int64_t off, int flags, void *info, size_t size) {
    struct { int64_t start, end; int type; } *q = info;
    (void)flags, (void)size;
    pthread_mutex_lock(&kernel_lock);
    uint64_t i = off / UNIT;
    while (i < DIRECT / UNIT && !taken[i]) i++;
    uint64_t j = i;
    while (j < DIRECT / UNIT && taken[j]) j++;
    pthread_mutex_unlock(&kernel_lock);
    if (i == j) return -1;
    q->start = (int64_t)(i * UNIT), q->end = (int64_t)(j * UNIT), q->type = 12;
    return 0;
}
static int sceKernelAvailableDirectMemorySize(int64_t a, int64_t b, uint64_t c, int64_t *at, size_t *n) {
    (void)a, (void)b, (void)c; *at = 0, *n = 1 << 20; return 0; }
static int in_guest(const void *p) { return (uint8_t *)p >= guest && (uint8_t *)p < guest + UNITS * UNIT; }
static int cpu_prot(int p) { return (p & 1 ? PROT_READ : 0) | (p & 2 ? PROT_WRITE : 0); }
static int sceKernelMapDirectMemory(void **at, uint64_t n, int prot, int flags, int64_t phys, uint64_t align) {
    (void)align;
    if (at_map && !in_guest(*at)) at_map();
    if (at_away && in_guest(*at)) at_away(((uint8_t *)*at - guest) / UNIT, n / UNIT, prot);
    pthread_mutex_lock(&kernel_lock);
    for (uint64_t i = phys / UNIT; i < (phys + n) / UNIT; i++) if (!taken[i]) fail("mapped memory nobody holds");
    void *p = mmap(*at, n, cpu_prot(prot), MAP_SHARED | (flags & PS5_KERNEL_MAP_FIXED ? MAP_FIXED : 0), direct_fd, phys);
    if (p == MAP_FAILED) fail("mmap");
    if (in_guest(p)) memset(prot_of + ((uint8_t *)p - guest) / UNIT, prot | 0x80, n / UNIT);
    pthread_mutex_unlock(&kernel_lock);
    *at = p;
    return 0;
}
static int place_none(void *at, uint64_t n) {   /* (reserved, or a hole nothing else can take here) */
    if (at_away && in_guest(at) && prot_of[((uint8_t *)at - guest) / UNIT]) at_away(((uint8_t *)at - guest) / UNIT, n / UNIT, 0);
    pthread_mutex_lock(&kernel_lock);
    if (mmap(at, n, PROT_NONE, MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0) == MAP_FAILED) fail("reserve");
    if (in_guest(at)) memset(prot_of + ((uint8_t *)at - guest) / UNIT, 0, n / UNIT);
    pthread_mutex_unlock(&kernel_lock);
    return 0;
}
static int sceKernelMunmap(void *at, uint64_t n) { return in_guest(at) ? place_none(at, n) : munmap(at, n); }
static int sceKernelReserveVirtualRange(void **at, uint64_t n, int flags, uint64_t align) {
    (void)align; if (!(flags & PS5_KERNEL_MAP_FIXED)) fail("a reservation with no place"); return place_none(*at, n); }
static int32_t sceKernelMprotect(const void *at, size_t n, int prot) {
    const uint64_t u = ((uint8_t *)at - guest) / UNIT;
    if (at_protect) at_protect(u, n / UNIT, prot);
    pthread_mutex_lock(&kernel_lock);
    for (uint64_t i = 0; i < n / UNIT; i++) if (!(prot_of[u + i] & 0x80)) { pthread_mutex_unlock(&kernel_lock); return -1; }
    mprotect((void *)at, n, cpu_prot(prot));
    memset(prot_of + u, prot | 0x80, n / UNIT);
    pthread_mutex_unlock(&kernel_lock);
    return 0;
}
static int sceKernelQueryMemoryProtection(void *at, void **start, void **end, uint32_t *prot) {
    const uint64_t u = ((uint8_t *)at - guest) / UNIT;
    pthread_mutex_lock(&kernel_lock);
    const uint8_t p = prot_of[u];
    pthread_mutex_unlock(&kernel_lock);
    if (!(p & 0x80)) return -1;
    *start = guest + u * UNIT, *end = guest + (u + 1) * UNIT, *prot = p & 0x7f;
    return 0;
}
static int ps5_vrange_reserve_at(void *at, uint64_t n) { return place_none(at, n < UNITS * UNIT ? n : UNITS * UNIT); }
static int ps5_vrange_release(void *at, uint64_t n) { (void)at, (void)n; return 0; }
static int ps5_vrange_reserve(uint64_t n, void *hint, uint64_t align, void **base) {
    (void)hint;
    uint8_t *p = mmap(NULL, n + align, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    *base = (void *)(((uintptr_t)p + align - 1) & ~(uintptr_t)(align - 1));
    return p == MAP_FAILED;
}
uint64_t radv_ps5_allocated_bytes;
int32_t scePthreadSetaffinity(pthread_t t, uint64_t mask) { (void)t, (void)mask; return 0; }
__attribute__((weak)) int32_t scePthreadGetprio(pthread_t t, int32_t *p) { (void)t; *p = 700; return 0; }
__attribute__((weak)) int32_t scePthreadSetprio(pthread_t t, int32_t p) { (void)t, (void)p; return 0; }
void nup_romfs_release(void) {}
static void hos_ps5_exit(int code) { fail("the guard closed the title (%d)", code); }
static char data_dir[512];
static const char *hos_ps5_data_dir(void) { return data_dir; }
static ssize_t hook_pwrite(int fd, const void *p, size_t n, off_t at), hook_pread(int fd, void *p, size_t n, off_t at);
#define pwrite(f, p, n, at) hook_pwrite(f, p, n, at)
#define pread(f, p, n, at) hook_pread(f, p, n, at)
#define pthread_create(t, a, f, x) (manual ? 1 : (pthread_create)(t, a, f, x))
static int fd = -1;   /* (nup_romfs.c's: the package) */
#define pthread_mutex_lock(m) (at_lock ? at_lock(m) : (void)0, (pthread_mutex_lock)(m))
'''
POST = r'''
static double now_ms(void) { return game_ns() / 1e6; }
/* ---- the game */
#define WRITERS 4
#define SHARED 3072ULL   /* units every writer and the imports use, each its own words */
#define OWN 512ULL       /* units of the file calls' thread, then of the thread that gives memory back */
static uint64_t want_of[WRITERS + 1][SHARED];
static volatile int stop;
static uint64_t faults, crossings;
static void on_fault(int sig, siginfo_t *si, void *ctx) {
    const uintptr_t a = (uintptr_t)si->si_addr;
    int present = 0;   /* (as the console's mc_err bit 0: a page there, but not for this access) */
    ucontext_t *uc = ctx;
#if defined(__APPLE__) && defined(__aarch64__)
    present = (uc->uc_mcontext->__es.__esr & 0x3c) == 0x0c && prot_of[(a - HOS_PS5_GUEST_LO) / UNIT % UNITS] & 3;
#elif defined(__aarch64__)
    for (struct _aarch64_ctx *h = (void *)uc->uc_mcontext.__reserved; h->magic; h = (void *)((char *)h + h->size))
        if (h->magic == ESR_MAGIC) present = (((struct esr_context *)h)->esr & 0x3c) == 0x0c;
#elif defined(__linux__)
    present = uc->uc_mcontext.gregs[REG_ERR] & 1;
#endif
    if (a < HOS_PS5_GUEST_LO || a >= HOS_PS5_GUEST_HI) fail("signal %d at %p, outside the window", sig, si->si_addr);
    __atomic_fetch_add(&faults, 1, __ATOMIC_RELAXED);
    if (hos_ps5_cold_touch(a)) return;
    if (!present && hos_ps5_unit_backed(a)) return;
    if (hos_ps5_reclaim_wait(a)) return;
    if (!present && hos_ps5_unit_backed(a)) return;   /* (backed by another thread meanwhile) */
    if (hos_ps5_unit_backed(a)) fail("a fault the console takes for a crash: unit %llu (present %d)",
                                     (unsigned long long)((a - HOS_PS5_GUEST_LO) / UNIT), present);
    pthread_mutex_lock(&window_lock);   /* (commit_on_touch) */
    const int ok = commit_units_wait(a & ~(uintptr_t)(UNIT - 1), a + 1);
    pthread_mutex_unlock(&window_lock);
    if (!ok) fail("no memory");
}
static uint64_t next_random(uint64_t *s) { *s ^= *s << 13, *s ^= *s >> 7, *s ^= *s << 17; return *s; }
static uint64_t *word(int who, uint64_t u) { return (uint64_t *)(guest + u * UNIT) + 512 * (u % 13) + 8 * who; }
static uint64_t hot(void) { return (uint64_t)(real_ns() - start_ns) / 600000000 * 640 % SHARED; }   /* (where the game is now) */
static void *writer(void *arg) {
    const int w = (int)(intptr_t)arg;
    uint64_t s = 88172645463325252ULL + w * 977;
    int64_t next_run = 0;
    while (!stop) {
        const uint64_t u = (hot() + next_random(&s) % 256) % SHARED;
        uint64_t *at = word(w, u);
        if (*at != want_of[w][u]) fail("writer %d, unit %llu: %llx, not %llx", w, (unsigned long long)u, (unsigned long long)*at,
                                       (unsigned long long)want_of[w][u]);
        if (next_random(&s) % 4) *at = want_of[w][u] = next_random(&s) | 1;
        if (real_ns() > next_run) {   /* (a texture read whole, often from a place left long ago) */
            next_run = real_ns() + 500000000;
            const uint64_t from = next_random(&s) % (SHARED - 64);
            if (next_random(&s) & 1) hos_ps5_cold_open(guest + from * UNIT + 100, 40 * UNIT);
            for (uint64_t k = from; k < from + 41; k++)
                if (*word(w, k) != want_of[w][k]) fail("writer %d, run, unit %llu", w, (unsigned long long)k);
        }
    }
    return NULL;
}
/* the GPU: ranges held for a while, read and written with no fault allowed (a system call answers EFAULT) */
static void *importer(void *file) {
    uint64_t s = 4242;
    const int fd = (int)(intptr_t)file;
    while (!stop) {
        const uint64_t from = next_random(&s) % (SHARED - 40), n = 1 + next_random(&s) % 32;
        if (!hos_ps5_commit_now(guest + from * UNIT, n * UNIT)) fail("import not backed");
        int64_t phys[40];
        for (uint64_t k = 0; k < n; k++) phys[k] = unit_phys[from + k];
        for (int i = 0; i < 20; i++) {
            const uint64_t k = from + next_random(&s) % n;
            uint64_t v = next_random(&s), got = 0;
            if (pwrite(fd, word(WRITERS, k), 8, 0) != 8 || pread(fd, &got, 8, 0) != 8) fail("a pinned unit the GPU cannot read (%d)", errno);
            if (got != want_of[WRITERS][k]) fail("a pinned unit, not as the GPU left it");
            if (pwrite(fd, &v, 8, 8) != 8 || pread(fd, word(WRITERS, k), 8, 8) != 8) fail("a pinned unit the GPU cannot write (%d)", errno);
            want_of[WRITERS][k] = v;
            if (i % 5 == 0) usleep(2000);
        }
        for (uint64_t k = 0; k < n; k++) if (phys[k] != unit_phys[from + k]) fail("a pinned unit moved");
        hos_ps5_unpin_later(guest + from * UNIT, n * UNIT);
        usleep(120000);
    }
    return NULL;
}
/* file calls into the game's buffers, and the game reading them back later */
static void *reader(void *file) {
    static uint8_t data[24 * UNIT], back[OWN];
    const int fd = (int)(intptr_t)file;
    uint8_t *const own = guest + SHARED * UNIT;
    uint64_t s = 777;
    while (!stop) {
        const uint64_t from = next_random(&s) % (OWN - 24), n = 1 + next_random(&s) % 24;
        const uint8_t mark = (uint8_t)(1 + next_random(&s) % 250);
        memset(data, mark, n * UNIT);
        if (pwrite(fd, data, n * UNIT, 4096) != (ssize_t)(n * UNIT)) fail("file");
        if (next_random(&s) & 1) hos_ps5_commit_over(own + from * UNIT, n * UNIT);
        else hos_ps5_commit_now(own + from * UNIT, n * UNIT);
        if (pread(fd, own + from * UNIT, n * UNIT, 4096) != (ssize_t)(n * UNIT)) fail("a file read into the game's buffer (%d)", errno);
        hos_ps5_unpin(own + from * UNIT, n * UNIT);
        memset(back + from, mark, n);
        for (int i = 0; i < 8; i++) {
            const uint64_t u = next_random(&s) % OWN;
            if (own[u * UNIT + 77] != back[u] || own[u * UNIT + UNIT - 1] != back[u]) fail("a file's unit %llu", (unsigned long long)u);
        }
        usleep(3000);
    }
    for (uint64_t u = 0; u < OWN; u++) if (own[u * UNIT + 5] != back[u]) fail("a file's unit %llu at the end", (unsigned long long)u);
    return NULL;
}
/* memory given back: whole units and parts of them read as zero, the rest of a unit keeps what it had */
static void *giver(void *unused) {
    (void)unused;
    static uint8_t has[OWN * 4];   /* (by 16 KiB) */
    uint8_t *const own = guest + (SHARED + OWN) * UNIT;
    uint64_t s = 31337;
    while (!stop) {
        const uint64_t q = next_random(&s) % (OWN * 4 - 64), n = 1 + next_random(&s) % (next_random(&s) & 1 ? 7 : 64);
        if (next_random(&s) & 1) {
            const uint8_t mark = (uint8_t)(1 + next_random(&s) % 250);
            for (uint64_t k = q; k < q + n; k++) own[k * (UNIT / 4) + 9] = own[(k + 1) * (UNIT / 4) - 1] = has[k] = mark;
        } else {
            hos_ps5_decommit(own + q * (UNIT / 4), n * (UNIT / 4));
            memset(has + q, 0, n);
            crossings++;
        }
        for (int i = 0; i < 16; i++) {
            const uint64_t k = next_random(&s) % (OWN * 4);
            if (own[k * (UNIT / 4) + 9] != has[k] || own[(k + 1) * (UNIT / 4) - 1] != has[k]) fail("given back: quarter %llu", (unsigned long long)k);
        }
        usleep(1500);
    }
    return NULL;
}
/* whether a unit holds anything, asked all the time with no lock: never a no for one written to a while ago */
static void *asker(void *unused) {
    (void)unused;
    static uint8_t seen[SHARED];
    while (!stop) {
        for (int k = 0; k < 50 && !stop; k++)
            for (uint64_t u = 0; u < SHARED; u++)
                if (seen[u] && hos_ps5_unit_data((uintptr_t)guest + u * UNIT) != 1) fail("unit %llu said to be empty", (unsigned long long)u);
        for (uint64_t u = 0; u < SHARED; u++) seen[u] = *(volatile uint64_t *)&want_of[0][u] != 0;
        usleep(20000);
    }
    return NULL;
}
static void start(const char *dir) {
    snprintf(data_dir, sizeof data_dir, "%s", dir);
    char path[700];
    snprintf(path, sizeof path, "%s/direct", data_dir);
    direct_fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
    if (direct_fd < 0 || ftruncate(direct_fd, DIRECT)) fail("direct memory");
    unlink(path);
    void *base = NULL;
    if (ps5_vrange_reserve(UNITS * UNIT, NULL, UNIT, &base)) fail("window");
    guest = base;
    struct sigaction sa = {0};
    sa.sa_sigaction = on_fault, sa.sa_flags = SA_SIGINFO | SA_NODEFER;
    sigaction(SIGSEGV, &sa, NULL), sigaction(SIGBUS, &sa, NULL);
    if (!reserve_window()) fail("window");
}
//SCENES//
int main(int argc, char **argv) {
    start_ns = real_ns();
    const int seconds = atoi(argv[2]);
    if (!seconds) {   /* (the scenes: how many times the last, how long each, or one by name) */
        any_ms = atoi(argv[4]);
        return scenes_main(argv[1], argc > 5 ? argv[5] : NULL, atoi(argv[3])) ? 1 : 0;
    }
    char path[700];
    int files[2];
    for (int i = 0; i < 2; i++) {
        snprintf(path, sizeof path, "%s/file%d", argv[1], i);
        files[i] = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
    }
    if (argc > 3) quiet = 0;
    start(argv[1]);
    hos_ps5_mem_guard_start(), hos_ps5_zero_reclaim_start(), hos_ps5_cold_store_start();
    if (!swap_on) fail("the cold store did not start");
    pthread_t t[WRITERS + 4];
    for (int i = 0; i < WRITERS; i++) pthread_create(&t[i], NULL, writer, (void *)(intptr_t)i);
    pthread_create(&t[WRITERS], NULL, importer, (void *)(intptr_t)files[0]);
    pthread_create(&t[WRITERS + 1], NULL, reader, (void *)(intptr_t)files[1]);
    pthread_create(&t[WRITERS + 2], NULL, giver, NULL);
    pthread_create(&t[WRITERS + 3], NULL, asker, NULL);
    sleep(seconds);
    stop = 1;
    for (int i = 0; i < WRITERS + 4; i++) pthread_join(t[i], NULL);
    for (int w = 0; w <= WRITERS; w++)
        for (uint64_t u = 0; u < SHARED; u++) if (*word(w, u) != want_of[w][u]) fail("at the end: %d, unit %llu", w, (unsigned long long)u);
    pthread_mutex_lock(&window_lock);
    pthread_mutex_lock(&ext_lock);
    uint64_t out = 0, refs = 0;
    for (uint64_t u = 0; u < UNITS; u++) out += swap_slot[u] != 0;
    for (uint32_t e = 0; e < ext_next; e++) refs += ext_refs[e];
    if (out != refs) fail("%llu units in the file, %llu counted", (unsigned long long)out, (unsigned long long)refs);
    printf("%llu units written out, %llu read back in %llu runs, %llu moved, %llu of zeros, %llu writes given up; %llu faults, %llu ranges given back\n",
           (unsigned long long)swap_out_n, (unsigned long long)swap_in_n, (unsigned long long)swap_in_calls, (unsigned long long)swap_moved,
           (unsigned long long)swap_zero_n, (unsigned long long)swap_gave_up, (unsigned long long)faults, (unsigned long long)crossings);
    fflush(stdout);
    if (swap_read_failed || (pin_count && (!swap_out_n || !swap_in_n))) fail("the cold store was not used");
    if (seconds >= 3 && !minutes_said) fail("the minute's report without its figures");
    _exit(0);
}
'''


def cut(s, first, last):
    a = s.index(first)
    if s.count(first) != 1:
        raise SystemExit(f"{first!r}: found {s.count(first)} times")
    return s[a:s.index(last, a)]


def source(old="", new=""):
    s = (ROOT / "host/ps5/win32_ps5.c").read_text(encoding="utf-8")
    if old:
        if s.count(old) != 1:
            raise SystemExit(f"{old!r}: found {s.count(old)} times")
        s = s.replace(old, new)
    package = cut((ROOT / "host/ps5/nup_romfs.c").read_text(encoding="utf-8"), "static uint64_t read_bytes", "/* the full relative path")
    return PRE + package + "static double now_ms(void);\n" + "\n".join(cut(s, a, b) for a, b in (
        ("static uint64_t direct_own;", "static int prot_bits(DWORD protect)"),
        ("/* Whether a guest address's 64 KiB unit is backed", "/* ---- the driver's calls"),
        ("static uint64_t direct_room_now(", "/* HOS_PS5_ZERO_SCAN=1"),
        ("static int64_t parachute_at = -1;", "/* ---- the driver's queue"))) + POST.replace("//SCENES//", (ROOT / "tests/test_ps5_cold_store_scenes.c").read_text(encoding="utf-8"))


RW, RO = "PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW", "PS5_KERNEL_PROT_CPU_READ | GPU_RW"
CONTROLS = (   # (what is planted, the text it replaces, what stands there then)
    ("a write given up left out of the figures", "if (wrote) swap_wrote += k;", "if (wrote && at == all) swap_wrote += all;"),
    ("a minute's figures not begun anew", "memset(&minute, 0, sizeof minute), ", ""),
    ("the write beside the most read taken from another second", "minute.read_most = rs, minute.wrote_then = ws;", "minute.read_most = rs; minute.wrote_then += ws;"),
    ("the lock's time counted from before it was had", "    held_since = now_ms();\n    /* (all of the chunk's", "    /* (all of the chunk's"),
    ("a part given back of a unit in the file", "if (hos_ps5_unit_data(lo) == 1) memset(addr, 0, mid - lo);", "if (hos_ps5_unit_backed(lo)) memset(addr, 0, mid - lo);"),
    ("the same past an edge", "if (mid < hi && hos_ps5_unit_data(mid) == 1)", "if (mid < hi && hos_ps5_unit_backed(mid))"),
    ("the same after whole units", "if (uhi < hi && hos_ps5_unit_data(uhi) == 1)", "if (uhi < hi && hos_ps5_unit_backed(uhi))"),
    ("a unit pinned during its write goes all the same", "whole = unit_state[u] == U_COMMITTED && !unit_pinned[u] &&", "whole = unit_state[u] == U_COMMITTED &&"),
    ("nothing pinned", "            pin_take(u);\n", ""),
    ("pins let go after a second", ">= 10000) hos_ps5_unpin(", ">= 1000) hos_ps5_unpin("),
    ("a unit given back between its write and its mark", "for (uint32_t i = 0; i < n && whole; i++) {", "for (uint32_t i = 0; i < 0; i++) {"),
    ("a failed write taken for one", "int whole = wrote;", "int whole = 1;"),
    ("the file grows in a full folder", "    ext_max = ext_next;\n", ""),
    ("the room for the saves kept from them", "    unlink(save_room);\n    hos_ps5_klog_now(\"[ps5] cold store: the data folder is full", "    hos_ps5_klog_now(\"[ps5] cold store: the data folder is full"),
    ("a place without room tried again", "if (!held && !full) ext_free", "if (!held) ext_free"),
    ("a write given up taken for one", "wrote = 0, gave_up = 1, swap_gave_up++;", "at = all, gave_up = 1, swap_gave_up++;"),
    ("a unit left writable while it is written out", RO + ") != 0) {\n                __atomic_store_n(&cold_watch[u], 1", RW + ") != 0) {\n                __atomic_store_n(&cold_watch[u], 1"),
    ("an extent counts its zeros too", "ext_refs[e] = (uint16_t)held;", "ext_refs[e] = (uint16_t)n;"),
    ("an extent free one unit early", "if (--ext_refs[e] == 0) ext_free", "if (--ext_refs[e] == 1) ext_free"),
    ("an extent never free", "if (--ext_refs[e] == 0) ext_free[ext_free_n++] = e;", "--ext_refs[e];"),
    ("the zeros of a chunk numbered in the file", "e * EXT_UNITS + at_slot[i] + 1, held++", "e * EXT_UNITS + i + 1, held++"),
    ("a run read across a unit that was never written", "&& swap_slot[u + n] == slot + n + 1) n++;", "&& (swap_slot[u + n] || n < 3)) n++;"),
    ("a run read across a jump in the file", "&& swap_slot[u + n] == slot + n + 1) n++;", "&& swap_slot[u + n]) n++;"),
    ("a unit given back keeps its place in the file", "if (swap_slot && swap_slot[u]) swap_forget(u);", ""),
    ("a file read over a unit's edge forgets all of it", "u = (a - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT; u < (a + size - HOS_PS5_GUEST_LO) / UNIT; u++)",
     "u = (a - HOS_PS5_GUEST_LO) / UNIT; u < (a + size - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT; u++)"),
    ("a read that fails once", "for (int tries = 0; tries < 4; tries++) {", "for (int tries = 0; tries < 1; tries++) {"),
    ("said to be empty while it is read back", "            __atomic_store_n(&unit_state[v + k], U_COMMITTED, __ATOMIC_RELEASE);\n            swap_forget(v + k);",
     "            swap_forget(v + k);\n            __atomic_store_n(&unit_state[v + k], U_COMMITTED, __ATOMIC_RELEASE);"),
    ("touched while it is being marked", "if (watch_since && !__atomic_load_n(&watch_since[u], __ATOMIC_ACQUIRE)) {", "if (0) {"),
    ("open before it is", "if (__atomic_compare_exchange_n(&cold_watch[u], &v, 3, 0,", "if (__atomic_compare_exchange_n(&cold_watch[u], &v, 0, 0,"),
    ("given back while it is being opened", "while (v && (v == 3 || !__atomic", "while (v && (!__atomic"),
    ("a moved unit's memory lost", "if (moved_all) removed[nremoved++] = left;", ""),
    ("a unit no longer the chunk's moved too", "if (unit_state[u] == U_COMMITTED && (unit_phys[u] < c || unit_phys[u] >= c + csize)) continue;", ""),
    ("a moved unit not copied", "if (ok) memcpy(swap_scratch, at, UNIT);", ""),
    ("a late fault not remembered", "        reclaim_note((uintptr_t)at);   /* (a write stopped", "        /* (a write stopped"),
    ("zeros written to as they go", "if (!unit_all_zero(at)) {   /* (written before", "if (0) {   /* (written before"),
)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="cc")
    p.add_argument("--seconds", type=int, default=5)
    p.add_argument("--seeds", type=int, default=6)
    p.add_argument("--no-controls", action="store_true")
    p.add_argument("--log", action="store_true")
    a = p.parse_args()
    if os.name == "nt":
        print("not run: needs POSIX mappings and signals")
        return
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)

        def build(name, *planted):
            d = t / name
            (d / "cache").mkdir(parents=True)
            (d / "t.c").write_text(source(*planted), encoding="utf-8")
            subprocess.run([a.cc, "-std=gnu11", "-O2", "-w", "-I" + str(ROOT / "host/ps5"), str(d / "t.c"), "-o", str(d / "t"), "-lpthread"],
                           check=True)
            return d

        def scenes(d, seeds, ms, **env):
            return subprocess.run([str(d / "t"), str(d), "0", str(seeds), str(ms)], env=dict(os.environ, **env), timeout=900,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        d = build("plain")
        r = scenes(d, a.seeds, 1500)
        if r.returncode:
            sys.exit("FAIL (the scenes):\n" + r.stdout[-3000:])
        print("the scenes: as they should be", flush=True)

        def control(i):
            r = scenes(build(f"control{i}", *CONTROLS[i][1:]), 3, 1000, SCENE_STOP="1")
            said = [x for x in r.stdout.splitlines() if not x.startswith("[ps5]")]
            return r.returncode, said[-1] if said else ""

        if not a.no_controls:
            with ThreadPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
                got = list(pool.map(control, range(len(CONTROLS))))
            for (name, *_), (code, said) in zip(CONTROLS, got):
                print(f"planted: {name}: {'noticed: ' + said if code else 'NOT NOTICED'}", flush=True)
            if not all(code for code, _ in got):
                sys.exit("FAIL: a planted fault was not noticed")
        t = d
        base = dict(os.environ, HOS_PS5_TEX_RESERVE_MB="64", HOS_PS5_MEM_LOW_MB="16", HOS_PS5_MEM_FLOOR_MB="8", HOS_PS5_PARACHUTE_MB="8",
                    HOS_PS5_SWAP_AGE="20", HOS_PS5_ZERO_RECLAIM_SEC="4", HOS_PS5_SWAP_RATE_MB="512")
        for name, extra in (("as it ships", {}), ("pins for good, one unit at a time", {"HOS_PS5_PIN_COUNT": "0", "HOS_PS5_COLD_RUN": "0"})):
            print(name + ":", flush=True)
            r = subprocess.run([str(t / "t"), str(t), str(a.seconds)] + (["log"] if a.log else []), env=dict({k: v for k, v in base.items() if k != "HOS_PS5_STATS"}, **extra), timeout=600)
            if r.returncode:
                sys.exit(f"FAIL ({name}): exit {r.returncode}")
    print("PASS: the console's guest memory under load")


if __name__ == "__main__":
    main()
