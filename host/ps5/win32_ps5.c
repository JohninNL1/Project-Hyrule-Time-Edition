/* PS5: the Win32 calls host/posix/win32_posix.c leaves to the console (host/ps5/win32_ps5.h): memory, thread and fiber
   stacks, futexes, modules and the process's exit. Built into the PS5 executable only (ps5/build.py).

   Memory. The guest window [HOS_PS5_GUEST_LO, HOS_PS5_GUEST_HI) is reserved in 16 GiB pieces (the most the console was
   measured to grant at a hint: PS5_PayloadSDK platform/docs/PROBE.md, "Virtual space") and committed in 64 KiB units,
   one state byte each. A commit maps direct memory taken from blocks of 64 MiB or more (one allocation per block, not
   per unit: a run of units is one mapping), read-write for the CPU and the GPU: the Vulkan back end imports the game's
   pools from these pages (VK_EXT_external_memory_host), and RADV's import grants GPU access the same way, so a later
   protection change here must keep the GPU bits or the GPU faults on the pool. A committed unit is never committed
   again (that would be a protection change too) and never given back: discards zero in place (host/hos_main.c
   hos_posix_guest_discard). Anything VirtualAlloc reserves outside the window is the platform layer's ps5_vrange. */
#define _GNU_SOURCE
#include <windows.h>

#include <errno.h>
#include <pthread.h>
#include <pthread_np.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/types.h>
#include <sys/umtx.h>

#include <ps5platform/kernel.h>
#include <ps5platform/shm.h>
#include <ps5platform/heap.h>

#include "game_folder.h"
#include "win32_ps5.h"
#include "../ps5_console_policy.h"
#include "zero_first.h"

#undef dlopen
#undef dlsym
#undef dlclose

int sceSystemServiceLoadExec(const char *path, const char *const *argv);
int sceKernelUsleep(unsigned microseconds);
int32_t sceKernelMprotect(const void *address, size_t bytes, int protection);

#define UNIT 0x10000ULL                       /* commit granularity: Windows' allocation granularity */
#define PIECE (16ULL << 30)                   /* reservation step */
#define BLOCK (64ULL << 20)                   /* smallest direct-memory block taken for guest pages */
#define GPU_RW 0x30                           /* the kernel's GPU read and write protection bits (RADV's own mappings) */
#define DIRECT_TYPE 12                        /* write-back, CPU and GPU coherent: RADV's and ProsperoEden's guest type */
#define GUEST_UNITS ((HOS_PS5_GUEST_HI - HOS_PS5_GUEST_LO) / UNIT)
#define LAZY_COMMIT (64ULL << 20)

static DWORD set_error(DWORD e) { SetLastError(e); return e; }
int sceKernelDebugOutText(int channel, const char *text);
/* A line straight to klog: standard error goes through the platform layer's pipe and reader thread. */
static void ps5_klog_vwrite(char *line, size_t size, int terminal, const char *fmt, va_list ap) {
    int n = vsnprintf(line, size - 2, fmt, ap);
    if (n < 0) return;
    if (n > (int)size - 2) n = (int)size - 2;
    line[n] = '\n', line[n + 1] = 0;
    /* (2026-11-23, HOS_KLOG=0: host/hos_thread.c) quiet but for the crash, emergency and out-of-memory lines */
    extern volatile int hos_klog_quiet;
    if (!terminal && hos_klog_quiet && !strstr(line, "unhandled") && !strstr(line, "emergency") && !strstr(line, "FATAL") &&
        !strstr(line, "out of memory") && !strstr(line, "crash") && !strstr(line, "ran out") &&
        !strstr(line, "gpu hang"))   /* (the GPU hang markers, RX_VK_CHECKPOINTS=1) */
        return;
    sceKernelDebugOutText(0, line);
}

void hos_ps5_klog_now(const char *fmt, ...) {
    char line[320];
    va_list ap;
    va_start(ap, fmt);
    ps5_klog_vwrite(line, sizeof line, 0, fmt, ap);
    va_end(ap);
}

/* The shell can end the title before the stderr reader runs. Keep terminal lines even in quiet mode. */
void hos_ps5_klog_terminal(const char *fmt, ...) {
    char line[1026];   /* the complete 1024-byte renderer log buffer plus room for a newline */
    va_list ap;
    va_start(ap, fmt);
    ps5_klog_vwrite(line, sizeof line, 1, fmt, ap);
    va_end(ap);
}

/* ---- the guest window ---------------------------------------------------------------------------------------- */
/* (after Longshot Oberon's ROOM1) The direct memory taken in this file, counted as it is taken and given back: with the driver's
   own count, what hos_ps5_direct_room below knows between two walks of the system's map */
static uint64_t direct_own;
static void own_took(uint64_t n) { __atomic_fetch_add(&direct_own, n, __ATOMIC_RELAXED); }
static void own_gave(uint64_t n) { __atomic_fetch_sub(&direct_own, n, __ATOMIC_RELAXED); }

enum { U_RESERVED = 0, U_COMMITTED = 1 };
static uint8_t *unit_state;                   /* GUEST_UNITS bytes, made with the reservation */
static uint8_t *unit_ahead;                   /* (HOS_PS5_ZERO_SCAN) 1: backed by hos_ps5_commit_now, not by a touch */
static int64_t *unit_phys;                    /* a committed unit's direct memory (for its decommit) */
static uint8_t *unit_pinned;                  /* how many hold it now: GPU imports, file calls under way (hos_ps5_unpin) */
static uint8_t *cold_watch;                   /* (the cold meter's, below: units made inaccessible, not touched since) */
static uint32_t *watch_since, *watch_after;   /* (the cold store's, in seconds of its clock: watched since, not watched again before) */
static int64_t *free_units;                   /* direct memory of decommitted units, taken first by the next commits */
static uint32_t *swap_slot;                   /* (the cold store, below: a reserved unit's contents in the swap file, slot + 1) */
static uint32_t swap_restore(uint64_t u, uint64_t most);   /* (window_lock held: units from u on committed, their contents read back) */
static uint32_t swap_ahead(uint64_t u);       /* (how many a first touch reads back) */
static void swap_ahead_got(uint64_t next);    /* (and where the next touch would go on from it) */
static void swap_forget(uint64_t u);          /* (window_lock held: the game gave the unit back; its slot is free) */
static size_t free_count, free_cap;
static int window_reserved;
static pthread_mutex_t window_lock = PTHREAD_MUTEX_INITIALIZER;
static int64_t block_next, block_end;         /* direct memory of the current block not mapped yet */
static uint64_t committed_bytes;

static int in_window(uintptr_t lo, uintptr_t hi) { return lo >= HOS_PS5_GUEST_LO && hi <= HOS_PS5_GUEST_HI && lo < hi; }

static int reserve_window(void) {
    if (window_reserved) return 1;
    unit_state = calloc(GUEST_UNITS, 1);
    unit_phys = calloc(GUEST_UNITS, sizeof *unit_phys);
    unit_pinned = calloc(GUEST_UNITS, 1);
    if (!unit_state || !unit_phys) return 0;
    for (uintptr_t at = HOS_PS5_GUEST_LO; at < HOS_PS5_GUEST_HI; at += PIECE) {
        const int r = ps5_vrange_reserve_at((void *)at, PIECE);
        if (r) {
            fprintf(stderr, "[ps5] the guest window: %#llx+16 GiB not reserved (%#x)\n", (unsigned long long)at, (unsigned)r);
            for (uintptr_t back = HOS_PS5_GUEST_LO; back < at; back += PIECE) ps5_vrange_release((void *)back, PIECE);
            free(unit_state), unit_state = NULL;
            return 0;
        }
    }
    window_reserved = 1;
    fprintf(stderr, "[ps5] the guest window: %#llx..%#llx reserved\n", (unsigned long long)HOS_PS5_GUEST_LO,
            (unsigned long long)HOS_PS5_GUEST_HI);
    return 1;
}

/* n bytes of direct memory, contiguous in the current block or a new one of at least BLOCK; -1 when there is none */
static int64_t direct_take(uint64_t n, uint64_t *got) {
    if (block_next >= block_end) {
        uint64_t size = n > BLOCK ? (n + BLOCK - 1) & ~(BLOCK - 1) : BLOCK;
        if (size > (1ULL << 30)) size = 1ULL << 30;   /* (a large commit takes 1 GiB blocks, one after another) */
        int64_t at = 0;
        /* (fragmented: smaller, down to one unit. In Hyrule Castle Town 842 MiB were free in 203 pieces, the largest
           under a block: a commit of 37 MiB found "no direct memory left" and the game wrote to the page it did not get) */
        while (sceKernelAllocateDirectMemory(0, sceKernelGetDirectMemorySize(), size, UNIT, DIRECT_TYPE, &at)) {
            if (size <= UNIT) return -1;
            size = (size / 2 + UNIT - 1) & ~(UNIT - 1);
        }
        own_took(size);
        block_next = at, block_end = at + (int64_t)size;
    }
    const uint64_t left = (uint64_t)(block_end - block_next);
    *got = n < left ? n : left;
    const int64_t at = block_next;
    block_next += (int64_t)*got;
    return at;
}

// Plus 2d8a4fcf: clear physical memory through a private CPU mapping before the guest can reach it.
static int guest_map(void **at, uint64_t size, int64_t phys, int fixed) {
    return sceKernelMapDirectMemory(at, size, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | (fixed ? GPU_RW : 0),
                                    fixed ? PS5_KERNEL_MAP_FIXED : 0, phys, UNIT);
}
static int guest_unmap(void *at, uint64_t size) { return sceKernelMunmap(at, size); }
static ps5_zero_first_state zero_state;   // window_lock owns this retryable private mapping
static double now_ms(void);
void hos_ps5_mem_ran_out(void);
int hos_ps5_cold_touch(uintptr_t a);
/* Maps fresh zeroed memory over every reserved unit of [lo, hi); window_lock held */
static int commit_units(uintptr_t lo, uintptr_t hi) {
    const double commit_t0 = now_ms();
    uint64_t commit_bytes = 0;
    uint64_t u = (lo - HOS_PS5_GUEST_LO) / UNIT;
    const uint64_t end = (hi - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT;
    while (u < end) {
        if (unit_state[u] == U_COMMITTED) { u++; continue; }
        if (swap_slot && swap_slot[u]) {   /* (a unit the cold store wrote out: its own memory, its contents back) */
            const int touch = end - u == 1;   /* (one unit: a first touch, which takes those behind it too) */
            const uint32_t back = swap_restore(u, touch ? swap_ahead(u) : end - u);
            if (!back) return 0;
            if (touch) swap_ahead_got(u + back);
            commit_bytes += back * UNIT;
            u += back;
            continue;
        }
        uint64_t run = u;
        while (run < end && unit_state[run] != U_COMMITTED && !(swap_slot && swap_slot[run])) run++;
        uint64_t need = (run - u) * UNIT;
        while (need) {
            uint64_t got = 0;
            int64_t phys;
            const int recycled = free_count != 0;
            if (free_count) {   /* (decommitted units' memory, again: as many as lie one after another, in one mapping; a run
                                   was pushed lowest first, so it comes off the top highest first) */
                uint64_t k = 1;
                while (k < need / UNIT && k < free_count && free_units[free_count - 1 - k] == free_units[free_count - k] - (int64_t)UNIT) k++;
                free_count -= k;
                phys = free_units[free_count], got = k * UNIT;
            } else phys = direct_take(need, &got);
            if (phys < 0) return 0;   /* (commit_units_wait says so) */
            void *want = (void *)(HOS_PS5_GUEST_LO + u * UNIT);
            int r = 0;
            if (!ps5_map_zeroed(want, got, phys, &zero_state, guest_map, guest_unmap, &r)) {
                // The window lock excludes other allocations. Undo only this reservation, retaining any private
                // mapping whose cleanup failed in zero_state; the next attempt cleans it before reusing memory.
                if (recycled) free_count += got / UNIT;
                else block_next = phys;
                hos_ps5_klog_now("[ps5] guest commit: zero/map %#llx+%#llx failed (%#x)", (unsigned long long)(uintptr_t)want,
                                 (unsigned long long)got, (unsigned)r);
                return 0;
            }
            for (uint64_t k = 0; k < got / UNIT; k++) {
                unit_phys[u + k] = phys + (int64_t)(k * UNIT);
                __atomic_store_n(&unit_state[u + k], U_COMMITTED, __ATOMIC_RELEASE);
            }
            committed_bytes += got;
            commit_bytes += got;
            u += got / UNIT, need -= got;
        }
    }
    if (now_ms() - commit_t0 >= 20)
        hos_ps5_klog_now("[ps5] guest commit: %llu MiB backed in %.0f ms", (unsigned long long)(commit_bytes >> 20), now_ms() - commit_t0);
    return 1;
}

/* commit_units, waiting for memory when there is none: the game gives an area's pages back while it loads the next (leaving
   Hyrule Castle Town a worker's page found none with 85 MiB free, and the game was gone), the renderer's emptied blocks and
   the heap's free segments go back too. Tried again for up to 10 s before the caller is told no; window_lock held on
   entry and on return, not while waiting */
static int commit_units_wait(uintptr_t lo, uintptr_t hi) {
    for (int tries = 0;; tries++) {
        if (commit_units(lo, hi)) {
            if (tries) hos_ps5_klog_now("[ps5] guest commit: memory found after %d ms", tries * 20);
            return 1;
        }
        if (!tries || tries == 500)
            hos_ps5_klog_now("[ps5] guest commit: no direct memory left (%llu MiB committed)%s",
                             (unsigned long long)(committed_bytes >> 20), tries ? "" : ": waiting for some");
        if (tries == 500) return 0;
        pthread_mutex_unlock(&window_lock);
        if (!tries) hos_ps5_mem_ran_out();   /* (the memory guard: the parachute back at once, the renderer told) */
#ifdef PS5_HEAP_TRIM
        if (!tries) ps5_heap_trim();
#endif
        sceKernelUsleep(20000);
        pthread_mutex_lock(&window_lock);
    }
}

int hos_ps5_unit_backed(uintptr_t addr);
int hos_ps5_unit_data(uintptr_t addr);

/* Guest memory the game gave back: each whole committed unit in [lo, hi) is unmapped and reserved again, its direct
   memory kept for the next commits; the parts of units only partly inside read as zero. Without it every scene the game
   loaded added memory it never returned: 7.1 GB of guest pages when Link's house loaded, and the next page found none.
   Pages a GPU import holds never come here (host/hos_mem.c keeps and zeroes those). */
int hos_ps5_decommit(void *addr, size_t size) {
    const uintptr_t lo = (uintptr_t)addr, hi = lo + size;
    if (!size || !window_reserved || !in_window(lo, hi)) return 0;
    const uintptr_t ulo = (lo + UNIT - 1) & ~(uintptr_t)(UNIT - 1), uhi = hi & ~(uintptr_t)(UNIT - 1);
    /* (after Longshot Oberon's DECOMMIT_PARTIAL: a part's unit may be in the cold store's file, and its old bytes came back with
       the unit's next touch: written to as well, which reads it back first. And a range over a unit's edge is two parts, each
       cleared by its own unit's state, not both by both) */
    if (ulo >= uhi) {   /* (no whole unit) */
        const uintptr_t mid = ulo < hi ? ulo : hi;
        if (hos_ps5_unit_data(lo) == 1) memset(addr, 0, mid - lo);
        if (mid < hi && hos_ps5_unit_data(mid) == 1) memset((void *)mid, 0, hi - mid);
        return 1;
    }
    if (lo < ulo && hos_ps5_unit_data(lo) == 1) memset(addr, 0, ulo - lo);
    if (uhi < hi && hos_ps5_unit_data(uhi) == 1) memset((void *)uhi, 0, hi - uhi);
    /* (a run of committed units at a time, not a unit: two system calls a 64 KiB unit under the window's lock were 1.3 s of
       45 while a scene was up, and the game stood still for 1.8 s whenever it gave a large region back) */
    const double t0 = now_ms();
    uint64_t units = 0;
    pthread_mutex_lock(&window_lock);
    for (uintptr_t at = ulo; at < uhi;) {
        uint64_t u = (at - HOS_PS5_GUEST_LO) / UNIT;
        if (unit_state[u] != U_COMMITTED) {
            if (swap_slot && swap_slot[u]) swap_forget(u);   /* (written out, and now given back: it reads as zero again) */
            at += UNIT;
            continue;
        }
        uint64_t n = 1;
        while (at + n * UNIT < uhi && unit_state[u + n] == U_COMMITTED) n++;
        if (free_count + n > free_cap) {
            size_t cap = free_cap ? free_cap * 2 : 65536;
            while (cap < free_count + n) cap *= 2;
            int64_t *grown = realloc(free_units, cap * sizeof *grown);
            if (!grown) { memset((void *)at, 0, n * UNIT); at += n * UNIT; continue; }   /* (no room to keep them: zeroed and kept) */
            free_units = grown, free_cap = cap;
        }
        for (uint64_t k = 0; k < n; k++) __atomic_store_n(&unit_state[u + k], U_RESERVED, __ATOMIC_RELEASE);
        for (uint64_t k = 0; cold_watch && k < n; k++) {   /* (the cold meter's samples and the store's marks there: gone with the memory) */
            uint8_t v = __atomic_load_n(&cold_watch[u + k], __ATOMIC_ACQUIRE);
            while (v && (v == 3 || !__atomic_compare_exchange_n(&cold_watch[u + k], &v, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))) {
                if (v != 3) continue;
                sceKernelUsleep(50);   /* (another thread is giving it its access back, with no lock: not after its memory went) */
                v = __atomic_load_n(&cold_watch[u + k], __ATOMIC_ACQUIRE);
            }
        }
        void *place = (void *)at;
        if (sceKernelMunmap(place, n * UNIT) != 0 ||
            sceKernelReserveVirtualRange(&place, n * UNIT, PS5_KERNEL_MAP_FIXED, UNIT) != 0 || place != (void *)at) {
            hos_ps5_klog_now("[ps5] guest decommit: %#llx+%#llx could not be reserved again", (unsigned long long)at,
                             (unsigned long long)(n * UNIT));
            at += n * UNIT;
            continue;   /* (their memory is lost to the game; the units read as reserved and are backed afresh if touched) */
        }
        for (uint64_t k = 0; k < n; k++) free_units[free_count++] = unit_phys[u + k];
        committed_bytes -= n * UNIT;
        units += n;
        at += n * UNIT;
    }
    pthread_mutex_unlock(&window_lock);
    if (now_ms() - t0 >= 20) hos_ps5_klog_now("[ps5] guest decommit: %llu MiB given back in %.0f ms", (unsigned long long)(units * UNIT >> 20), now_ms() - t0);
    return 1;
}

static int prot_bits(DWORD protect) {
    switch (protect & 0xFF) {
    case PAGE_NOACCESS: return 0;
    case PAGE_READONLY: case PAGE_EXECUTE_READ: return PS5_KERNEL_PROT_CPU_READ;
    default: return PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE;
    }
}

/* ---- reservations outside the window: the platform layer's ranges, with their sizes for MEM_RELEASE ---- */
static struct { uintptr_t base; size_t size; } regions[256];
static pthread_mutex_t regions_lock = PTHREAD_MUTEX_INITIALIZER;

static void *reserve_elsewhere(void *addr, SIZE_T size) {
    void *base = NULL;
    const size_t n = (size + UNIT - 1) & ~(size_t)(UNIT - 1);
    if ((addr ? ps5_vrange_reserve_at(addr, n) : ps5_vrange_reserve(n, NULL, UNIT, &base)) != 0) return NULL;
    if (addr) base = addr;
    pthread_mutex_lock(&regions_lock);
    for (int i = 0; i < 256; i++)
        if (!regions[i].base) { regions[i].base = (uintptr_t)base, regions[i].size = n; break; }
    pthread_mutex_unlock(&regions_lock);
    return base;
}

void *VirtualAlloc(void *addr, SIZE_T size, DWORD type, DWORD protect) {
    const uintptr_t a = (uintptr_t)addr;
    if (type & MEM_RESET) {   /* (the contents are not wanted: they read as zero after this) */
        if (in_window(a, a + size)) hos_ps5_decommit(addr, size);
        return addr;
    }
    if (a == HOS_PS5_GUEST_LO && size == HOS_PS5_GUEST_HI - HOS_PS5_GUEST_LO && !(type & MEM_COMMIT)) {
        pthread_mutex_lock(&window_lock);
        const int ok = reserve_window();
        pthread_mutex_unlock(&window_lock);
        if (!ok) { set_error(ERROR_NOT_ENOUGH_MEMORY); return NULL; }
        return addr;
    }
    if (addr && in_window(a, a + size)) {
        if (!(type & MEM_COMMIT)) return addr;   /* (reserved already) */
        /* A large commit (the heap's 6.9 GB at SetHeapSize, big address regions) stays reserved: its pages are backed as
           they are first touched (mkw_glue.c commit_on_touch), as Windows and Linux back untouched committed pages with
           nothing. Committed at once, the console ran out of direct memory with 9.2 GB of guest pages, most never used.
           What the kernel or the GPU must find backed is committed with hos_ps5_commit_now (ReadFile and WriteFile
           buffers, the renderer's imported pools). */
        if (size >= LAZY_COMMIT) return addr;
        pthread_mutex_lock(&window_lock);
        const int ok = window_reserved && commit_units_wait(a & ~(uintptr_t)(UNIT - 1), a + size);
        pthread_mutex_unlock(&window_lock);
        if (!ok) { set_error(ERROR_COMMITMENT_LIMIT); return NULL; }
        return addr;
    }
    void *base = addr;
    if (!addr || (type & MEM_RESERVE)) {
        base = reserve_elsewhere(addr, size);
        if (!base) { set_error(ERROR_NOT_ENOUGH_MEMORY); return NULL; }
    }
    if (type & MEM_COMMIT) {
        const int p = (prot_bits(protect) & PS5_KERNEL_PROT_CPU_WRITE) ? PS5_SHM_READ | PS5_SHM_WRITE : PS5_SHM_READ;
        if (ps5_vrange_commit(base, size, p) != 0) { set_error(ERROR_NOT_ENOUGH_MEMORY); return NULL; }
    }
    return base;
}

/* Whether a guest address's 64 KiB unit is backed (a signal handler's question: no lock) */
int hos_ps5_unit_backed(uintptr_t addr) {
    if (!window_reserved || !in_window(addr, addr + 1)) return 0;
    return __atomic_load_n(&unit_state[(addr - HOS_PS5_GUEST_LO) / UNIT], __ATOMIC_ACQUIRE) == U_COMMITTED;
}

/* A speculative read must leave cold and uncommitted units alone. Keep reclaim from changing the mappings during the copy. */
int hos_ps5_copy_backed(void *dst, const void *src, size_t size) {
    const uintptr_t lo = (uintptr_t)src;
    uintptr_t hi;
    if (!window_reserved || !size || __builtin_add_overflow(lo, size, &hi) || !in_window(lo, hi) ||
        pthread_mutex_trylock(&window_lock) != 0)
        return 0;
    int readable = 1;
    for (uint64_t u = (lo - HOS_PS5_GUEST_LO) / UNIT; u <= (hi - 1 - HOS_PS5_GUEST_LO) / UNIT; ++u) {
        if (unit_state[u] != U_COMMITTED || (cold_watch && __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE))) {
            readable = 0;
            break;
        }
    }
    for (uintptr_t at = lo; readable && at < hi;) {
        void *start = NULL, *end = NULL;
        uint32_t protection = 0;
        readable = sceKernelQueryMemoryProtection((void *)at, &start, &end, &protection) == 0 &&
                   (protection & PS5_KERNEL_PROT_CPU_READ) && (uintptr_t)start <= at && (uintptr_t)end > at;
        at = (uintptr_t)end;
    }
    if (readable) memcpy(dst, src, size);
    pthread_mutex_unlock(&window_lock);
    return readable;
}

/* (Longshot #790, for the console) Whether a guest address's 64 KiB unit holds data: backed, or written out by the cold store.
   A unit neither (never touched, or given back by the zero reclaim) reads as zero, and reading it would back it with direct
   memory (commit_on_touch). -1: not in the window. No lock: a unit backed after this is one the game writes now, as racy as
   the read it saves */
int hos_ps5_unit_data(uintptr_t addr) {
    if (!window_reserved || !in_window(addr, addr + 1)) return -1;
    const uint64_t u = (addr - HOS_PS5_GUEST_LO) / UNIT;
    if (__atomic_load_n(&unit_state[u], __ATOMIC_ACQUIRE) == U_COMMITTED) return 1;
    if (swap_slot && __atomic_load_n(&swap_slot[u], __ATOMIC_ACQUIRE)) return 1;
    /* (in neither place: read back between the two looks, perhaps (swap_restore: in memory first, then out of the file)) */
    return __atomic_load_n(&unit_state[u], __ATOMIC_ACQUIRE) == U_COMMITTED;
}

/* (after Longshot Oberon's PIN1) A unit given to hos_ps5_commit_now is the GPU's (an import) or the kernel's (a file call's
   buffer), which reach it without a fault, so the zero reclaim and the cold store leave it alone. It was marked for the rest of
   the session: every buffer a file was ever read into, every pool the GPU was ever shown, until most 4 MiB chunks had such a
   unit and the cold store found next to nothing to write out. Now it counts who holds it: a file call lets go when it returns
   (hos_ps5_unpin), an import 10 s after its memory was freed (hos_ps5_unpin_later), which itself waits for the GPU. 255 is for
   good. HOS_PS5_PIN_COUNT=0: marked for good, as before */
static int pin_count = 1;
static volatile uint32_t store_now_s;   /* (the cold store's clock) */
static volatile int swap_waiters;       /* (threads waiting for a unit being written out: the write gives up for them) */
static void pin_take(uint64_t u) {
    uint8_t v = __atomic_load_n(&unit_pinned[u], __ATOMIC_RELAXED);
    while (v != 255 && !__atomic_compare_exchange_n(&unit_pinned[u], &v, pin_count ? (uint8_t)(v + 1) : 255, 0, __ATOMIC_ACQ_REL,
                                                    __ATOMIC_RELAXED)) {}
}
void hos_ps5_unpin(const void *addr, size_t size) {   /* (the same range as its hos_ps5_commit_now) */
    const uintptr_t a = (uintptr_t)addr;
    if (!pin_count || !size || !in_window(a, a + size) || !unit_pinned) return;
    for (uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT; u < (a + size - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT; u++) {
        uint8_t v = __atomic_load_n(&unit_pinned[u], __ATOMIC_RELAXED);
        if (v == 1 && watch_after) __atomic_store_n(&watch_after[u], store_now_s + 20, __ATOMIC_RELAXED);   /* (used a moment ago) */
        while (v && v != 255 && !__atomic_compare_exchange_n(&unit_pinned[u], &v, (uint8_t)(v - 1), 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {}
    }
}
static struct unpin_later { uintptr_t a; size_t n; double at; } *unpin_q;   /* (oldest first) */
static size_t unpin_n, unpin_cap;
static pthread_mutex_t unpin_lock = PTHREAD_MUTEX_INITIALIZER;
void hos_ps5_unpin_later(const void *addr, size_t size) {
    if (!pin_count || !size) return;
    pthread_mutex_lock(&unpin_lock);
    if (unpin_n == unpin_cap) {
        const size_t cap = unpin_cap ? unpin_cap * 2 : 1024;
        struct unpin_later *grown = realloc(unpin_q, cap * sizeof *unpin_q);
        if (grown) unpin_q = grown, unpin_cap = cap;
    }
    if (unpin_n < unpin_cap) unpin_q[unpin_n++] = (struct unpin_later){(uintptr_t)addr, size, now_ms()};   /* (no room: held for good) */
    pthread_mutex_unlock(&unpin_lock);
}
static void unpin_due(void) {   /* (the cold store's and the zero reclaim's threads) */
    pthread_mutex_lock(&unpin_lock);
    const double t = now_ms();
    size_t k = 0;
    while (k < unpin_n && t - unpin_q[k].at >= 10000) hos_ps5_unpin((const void *)unpin_q[k].a, unpin_q[k].n), k++;
    if (k) memmove(unpin_q, unpin_q + k, (unpin_n - k) * sizeof *unpin_q), unpin_n -= k;
    pthread_mutex_unlock(&unpin_lock);
}

/* Guest pages backed now, whatever their size (the lazy rule above is for the runtime's own commits), and held until
   hos_ps5_unpin. over: the caller writes all of it, so what the cold store's file has of its whole units is not read back */
void hos_ps5_cold_open(const void *at, size_t size);
static int commit_held(void *addr, size_t size, int over) {
    const uintptr_t a = (uintptr_t)addr;
    if (!size || !in_window(a, a + size)) return 1;
    if (over && swap_slot && pin_count) {
        pthread_mutex_lock(&window_lock);
        for (uint64_t u = (a - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT; u < (a + size - HOS_PS5_GUEST_LO) / UNIT; u++)
            if (swap_slot[u] && unit_state[u] != U_COMMITTED) swap_forget(u);
        pthread_mutex_unlock(&window_lock);
    }
    hos_ps5_cold_open(addr, size);   /* (an import's units in one call: the loop below finds them open) */
    pthread_mutex_lock(&window_lock);
    if (window_reserved && unit_pinned)   /* (the zero reclaim and the cold store leave these alone: the GPU or the kernel writes them) */
        for (uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT; u < (a + size - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT; u++) {
            pin_take(u);
            /* (the cold store writing it out (2): it finishes or gives up without the window's lock, which it needs) */
            while (cold_watch && __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) == 2) {
                pthread_mutex_unlock(&window_lock);
                __atomic_fetch_add(&swap_waiters, 1, __ATOMIC_ACQ_REL);
                sceKernelUsleep(100);
                __atomic_fetch_sub(&swap_waiters, 1, __ATOMIC_ACQ_REL);
                pthread_mutex_lock(&window_lock);
            }
            if (cold_watch && cold_watch[u]) hos_ps5_cold_touch(HOS_PS5_GUEST_LO + u * UNIT);   /* (its access back first) */
        }
    if (window_reserved && unit_ahead)   /* (HOS_PS5_ZERO_SCAN: the units backed here before the game touched them) */
        for (uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT; u < (a + size - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT; u++)
            if (unit_state[u] != U_COMMITTED) unit_ahead[u] = 1;
    const int ok = window_reserved && commit_units_wait(a & ~(uintptr_t)(UNIT - 1), a + size);
    pthread_mutex_unlock(&window_lock);
    return ok;
}
int hos_ps5_commit_now(void *addr, size_t size) { return commit_held(addr, size, 0); }
int hos_ps5_commit_over(void *addr, size_t size) { return commit_held(addr, size, 1); }

/* ---- the driver's calls (ps5/tools/link.sh and link.py: --wrap) ------------------------------------------------
   (after Longshot Oberon's GRANT1) RADV's import of host memory is one mprotect of the whole range to read and write for CPU
   and GPU, on the replay thread. A committed guest unit is mapped that way from the start (commit_units), so a range of those
   needs nothing; one the cold store watches or anything else keeps the driver's call. HOS_PS5_GRANT=1: always the driver's */
_Bool __real_radv_ps5_memory_grant_gpu(void *address, uint64_t bytes);
_Bool __wrap_radv_ps5_memory_grant_gpu(void *address, uint64_t bytes) {
    static int always = -1;
    if (always < 0) {
        const char *e = getenv("HOS_PS5_GRANT");
        always = e && atoi(e) != 0;
    }
    const uintptr_t a = (uintptr_t)address;
    if (!always && bytes && window_reserved && in_window(a, a + bytes)) {
        uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT;
        const uint64_t end = (a + bytes - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT;
        while (u < end && __atomic_load_n(&unit_state[u], __ATOMIC_ACQUIRE) == U_COMMITTED &&
               !(cold_watch && __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE)))
            u++;
        if (u == end) return 1;
    }
    return __real_radv_ps5_memory_grant_gpu(address, bytes);
}

/* (after Longshot Oberon's DF1) A submission too large for the driver's ring has a small buffer of its own, and the packet
   that says "done" is in it: the driver gives the buffer back at the first later submission that finds it said, while the
   GPU's front end may still read the packets after that one ("Unmapped page access" from CPF, and the title is gone). Blocks
   of up to 1 MiB go back 20 ms after the driver lets go of them, never more than 32 MiB of them; larger ones at once, as
   before. HOS_PS5_GPU_FREE_MS=<ms>, 0: all at once */
struct gpu_block {   /* (the driver's struct radv_ps5_memory, 48 bytes at the pinned revision) */
    uint8_t *cpu;
    uint64_t bytes;
    int64_t physical;
    void *chunks;
    uint32_t chunk_count, granule, granules;
    _Bool window_replay;
};
_Static_assert(sizeof(struct gpu_block) == 48, "struct radv_ps5_memory");
void __real_radv_ps5_memory_free(struct gpu_block *b);
void __wrap_radv_ps5_memory_free(struct gpu_block *b) {
    enum { LATE = 1024, LATE_BYTES = 32 << 20, SMALL = 1 << 20 };
    static struct { struct gpu_block b; int64_t when; } late[LATE];   /* (a ring, oldest first) */
    static unsigned first, count;
    static uint64_t held;
    static int64_t wait_ns = -1;
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    struct gpu_block out[16];
    unsigned n = 0;
    if (!b->cpu) return;   /* (as the driver's) */
    pthread_mutex_lock(&mu);
    if (wait_ns < 0) {
        const char *e = getenv("HOS_PS5_GPU_FREE_MS");
        const int ms = e && *e ? atoi(e) : 20;
        wait_ns = (ms > 0 ? ms : 0) * 1000000LL;
    }
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);   /* (ns) */
    const int64_t now = c.QuadPart;
    const int keep = wait_ns > 0 && b->bytes && b->bytes <= SMALL;
    while (count && n < 16 &&
           (now - late[first].when >= wait_ns || (keep && (count == LATE || held + b->bytes > LATE_BYTES)))) {
        held -= late[first].b.bytes, out[n++] = late[first].b;
        first = (first + 1) % LATE, count--;
    }
    if (keep && count < LATE && held + b->bytes <= LATE_BYTES) {
        late[(first + count) % LATE].b = *b, late[(first + count) % LATE].when = now;
        held += b->bytes, count++;
        memset(b, 0, sizeof *b), b->physical = -1;   /* (as the driver leaves one it gave back) */
    }
    pthread_mutex_unlock(&mu);
    if (b->cpu) __real_radv_ps5_memory_free(b);
    for (unsigned i = 0; i < n; i++) __real_radv_ps5_memory_free(&out[i]);
}

BOOL VirtualFree(void *addr, SIZE_T size, DWORD type) {
    const uintptr_t a = (uintptr_t)addr;
    if (in_window(a, a + (size ? size : 1))) {
        if (type & MEM_DECOMMIT) hos_ps5_decommit(addr, size);
        return TRUE;
    }
    if (type & MEM_DECOMMIT) return ps5_vrange_decommit(addr, size) == 0;
    if (type & MEM_RELEASE) {
        pthread_mutex_lock(&regions_lock);
        for (int i = 0; i < 256; i++)
            if (regions[i].base == a) {
                ps5_vrange_release(addr, regions[i].size);
                regions[i].base = 0;
                pthread_mutex_unlock(&regions_lock);
                return TRUE;
            }
        pthread_mutex_unlock(&regions_lock);
    }
    set_error(ERROR_INVALID_PARAMETER);
    return FALSE;
}

/* Whole 16 KiB kernel pages; guest pages keep their GPU bits (see the top of the file) */
BOOL VirtualProtect(void *addr, SIZE_T size, DWORD protect, DWORD *old) {
    const uintptr_t lo = (uintptr_t)addr & ~(uintptr_t)0x3FFF, hi = ((uintptr_t)addr + size + 0x3FFF) & ~(uintptr_t)0x3FFF;
    if (old) *old = PAGE_READWRITE;
    const int gpu = in_window(lo, hi) ? GPU_RW : 0;
    return sceKernelMprotect((void *)lo, hi - lo, prot_bits(protect) | gpu) == 0 ? TRUE : (set_error(ERROR_INVALID_PARAMETER), FALSE);
}

SIZE_T VirtualQuery(const void *addr, MEMORY_BASIC_INFORMATION *mbi, SIZE_T size) {
    if (size < sizeof *mbi) return 0;
    memset(mbi, 0, sizeof *mbi);
    const uintptr_t a = (uintptr_t)addr;
    mbi->BaseAddress = (void *)(a & ~(uintptr_t)0xFFF);
    mbi->Type = 0x20000;
    if (window_reserved && in_window(a, a + 1)) {
        const uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT;
        const uint8_t s = __atomic_load_n(&unit_state[u], __ATOMIC_ACQUIRE);
        uint64_t end = u + 1;
        while (end < GUEST_UNITS && __atomic_load_n(&unit_state[end], __ATOMIC_RELAXED) == s) end++;
        mbi->AllocationBase = (void *)HOS_PS5_GUEST_LO;
        mbi->RegionSize = HOS_PS5_GUEST_LO + end * UNIT - (uintptr_t)mbi->BaseAddress;
        mbi->State = s == U_COMMITTED ? MEM_COMMIT : MEM_RESERVE;
        mbi->Protect = mbi->AllocationProtect = s == U_COMMITTED ? PAGE_READWRITE : PAGE_NOACCESS;
        return sizeof *mbi;
    }
    /* shortcut: outside the window every address reads as committed; ask the kernel (sceKernelQueryMemoryProtection)
       when a caller needs more */
    mbi->AllocationBase = mbi->BaseAddress;
    mbi->RegionSize = 0x1000;
    mbi->State = MEM_COMMIT, mbi->Protect = mbi->AllocationProtect = PAGE_READWRITE;
    return sizeof *mbi;
}

/* ---- stacks: direct memory with an unmapped guard page below (libkernel's come from flexible memory) ---------- */
static volatile int64_t stack_bytes, stack_count;   /* (the meter's: what the stacks have backed, and how many) */

/* Stacks grow as they are used. A stack reserves its whole size (and a guard unit below it) but backs only its top
   STACK_FIRST at first; a fault in the reserved part below what is backed (mc_err: page not present) backs down to the
   faulting unit and the access is retried (hos_ps5_stack_fault, from win32_posix.c's signal handler). The handler runs
   on a small alternate stack of the thread's own (hos_ps5_signal_stack): the faulting thread has no stack left to run
   it on. Each stack was 8 or 16 MiB backed whole: 1.7 GB for 96 threads that touch a fraction of it. */
#define STACK_FIRST (256u << 10)
#define STACK_SLOTS 1024
typedef struct { uintptr_t low, high, backed; } StackRange;   /* (usable [low, high), backed from `backed` up) */
static StackRange stacks[STACK_SLOTS];
static pthread_mutex_t stacks_lock = PTHREAD_MUTEX_INITIALIZER;

void *hos_ps5_stack_alloc(size_t *size) {
    const size_t n = (*size + UNIT - 1) & ~(size_t)(UNIT - 1);
    void *base = NULL;
    if (ps5_vrange_reserve(n + UNIT, NULL, UNIT, &base) != 0) return NULL;
    const uintptr_t low = (uintptr_t)base + UNIT, high = low + n;
    const size_t first = n < STACK_FIRST ? n : STACK_FIRST;
    if (ps5_vrange_commit((void *)(high - first), first, PS5_SHM_READ | PS5_SHM_WRITE) != 0) {
        ps5_vrange_release(base, n + UNIT);
        return NULL;
    }
    pthread_mutex_lock(&stacks_lock);
    int slot = -1;
    for (int i = 0; i < STACK_SLOTS && slot < 0; i++)
        if (!stacks[i].high) slot = i;
    if (slot >= 0) __atomic_store_n(&stacks[slot].low, low, __ATOMIC_RELAXED), stacks[slot].backed = high - first,
                   __atomic_store_n(&stacks[slot].high, high, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&stacks_lock);
    if (slot < 0) {   /* (no slot: backed whole, as before) */
        if (ps5_vrange_commit((void *)low, n, PS5_SHM_READ | PS5_SHM_WRITE) != 0) {
            ps5_vrange_release(base, n + UNIT);
            return NULL;
        }
        __atomic_add_fetch(&stack_bytes, (int64_t)(n - first), __ATOMIC_RELAXED);
    }
    *size = n;
    __atomic_add_fetch(&stack_bytes, (int64_t)first, __ATOMIC_RELAXED);
    __atomic_add_fetch(&stack_count, 1, __ATOMIC_RELAXED);
    return (void *)low;   /* (the unit below stays reserved: the guard) */
}
void hos_ps5_stack_free(void *stack, size_t size) {
    const uintptr_t low = (uintptr_t)stack;
    pthread_mutex_lock(&stacks_lock);
    for (int i = 0; i < STACK_SLOTS; i++)
        if (stacks[i].high && stacks[i].low == low) {
            __atomic_sub_fetch(&stack_bytes, (int64_t)(stacks[i].high - stacks[i].backed), __ATOMIC_RELAXED);
            stacks[i].high = 0;
            goto found;
        }
    __atomic_sub_fetch(&stack_bytes, (int64_t)size, __ATOMIC_RELAXED);
found:
    pthread_mutex_unlock(&stacks_lock);
    __atomic_sub_fetch(&stack_count, 1, __ATOMIC_RELAXED);
    ps5_vrange_release((char *)stack - UNIT, size + UNIT);
}
/* A page-not-present fault at addr: 1 when it is in a stack's reserved part, now backed down to it (retry the access) */
int hos_ps5_stack_fault(uintptr_t addr) {
    for (int i = 0; i < STACK_SLOTS; i++) {
        StackRange *r = &stacks[i];
        const uintptr_t high = __atomic_load_n(&r->high, __ATOMIC_ACQUIRE);
        if (!high || addr < r->low || addr >= high) continue;
        pthread_mutex_lock(&stacks_lock);
        int ok = 1;
        if (addr < r->backed) {
            const uintptr_t from = (addr & ~(uintptr_t)(UNIT - 1)) > r->low + UNIT ? (addr & ~(uintptr_t)(UNIT - 1)) - UNIT : r->low;
            ok = ps5_vrange_commit((void *)from, r->backed - from, PS5_SHM_READ | PS5_SHM_WRITE) == 0;
            if (ok) __atomic_add_fetch(&stack_bytes, (int64_t)(r->backed - from), __ATOMIC_RELAXED), r->backed = from;
        }
        pthread_mutex_unlock(&stacks_lock);
        return ok;
    }
    return 0;
}
/* The calling thread's alternate signal stack (64 KiB of direct memory), so a stack fault can be handled */
void hos_ps5_signal_stack(void) {
    stack_t cur;
    if (sigaltstack(NULL, &cur) == 0 && !(cur.ss_flags & SS_DISABLE)) return;
    void *base = NULL;
    if (ps5_vrange_reserve(64u << 10, NULL, UNIT, &base) != 0) return;
    if (ps5_vrange_commit(base, 64u << 10, PS5_SHM_READ | PS5_SHM_WRITE) != 0) return;
    stack_t ss = {.ss_sp = base, .ss_size = 64u << 10, .ss_flags = 0};
    sigaltstack(&ss, NULL);
}

/* Threads on those stacks. A Win32 thread here is detached; its stack can only go once it has ended, so it is made
   joinable and handed at its end to a reaper thread that joins it and frees the stack. Guest threads ask for 64 MiB,
   every byte of which the console commits: they get HOS_PS5_STACK_MB (16) at most. */
typedef struct Reap {
    struct Reap *next;
    pthread_t th;
    void *stack;
    size_t size;
    void *(*fn)(void *);
    void *arg;
} Reap;
static Reap *reap_list;
static pthread_mutex_t reap_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t reap_wake = PTHREAD_COND_INITIALIZER;
static pthread_once_t reaper_once = PTHREAD_ONCE_INIT;

static void *reaper_main(void *unused) {
    (void)unused;
    pthread_mutex_lock(&reap_lock);
    for (;;) {
        while (!reap_list) pthread_cond_wait(&reap_wake, &reap_lock);
        Reap *r = reap_list;
        reap_list = r->next;
        pthread_mutex_unlock(&reap_lock);
        pthread_join(r->th, NULL);
        hos_ps5_stack_free(r->stack, r->size);
        free(r);
        pthread_mutex_lock(&reap_lock);
    }
    return NULL;
}
static void reaper_start(void) {
    pthread_t t;
    if (pthread_create(&t, NULL, reaper_main, NULL) == 0) pthread_detach(t);
}

void hos_ps5_sample_register(void);
static void *thread_trampoline(void *p) {
    Reap *r = (Reap *)p;
    hos_ps5_signal_stack();
    hos_ps5_sample_register();
    void *result = r->fn(r->arg);
    pthread_mutex_lock(&reap_lock);   /* (joined once this function has returned: the stack is not freed under it) */
    r->next = reap_list, reap_list = r;
    pthread_cond_signal(&reap_wake);
    pthread_mutex_unlock(&reap_lock);
    return result;
}

static size_t stack_cap(void) {
    static size_t cap;
    if (!cap) {
        const char *e = getenv("HOS_PS5_STACK_MB");
        cap = (size_t)(e && atoi(e) > 0 ? atoi(e) : 16) << 20;
    }
    return cap;
}

int hos_ps5_thread_start(pthread_t *th, size_t stack, void *(*fn)(void *), void *arg) {
    pthread_once(&reaper_once, reaper_start);
    size_t size = stack < stack_cap() ? stack : stack_cap();
    Reap *r = (Reap *)calloc(1, sizeof *r);
    if (!r) return ENOMEM;
    r->stack = hos_ps5_stack_alloc(&size);
    if (!r->stack) { free(r); return ENOMEM; }
    r->size = size, r->fn = fn, r->arg = arg;
    pthread_attr_t a;
    pthread_attr_init(&a);
    pthread_attr_setstack(&a, r->stack, size);
    const int e = pthread_create(&r->th, &a, thread_trampoline, r);
    pthread_attr_destroy(&a);
    if (e) {
        hos_ps5_stack_free(r->stack, size);
        free(r);
        return e;
    }
    *th = r->th;
    return 0;
}

/* ---- futexes and thread ids ---- */
long hos_ps5_futex(volatile uint32_t *word, int op, uint32_t value, const struct timespec *relative) {
    /* (the word read here first: a unit the cold meter made inaccessible gets its access back through the fault, where the
       kernel's own read of it would only answer EFAULT; and once more if it was taken again in between) */
    for (int tries = 0;; tries++) {
        (void)*word;
        long r;
        if (op == FUTEX_WAKE_PRIVATE) r = _umtx_op((void *)word, UMTX_OP_WAKE_PRIVATE, value, NULL, NULL);
        else {
            struct timespec t = relative ? *relative : (struct timespec){0};
            /* (a timespec in uaddr2 with its size in uaddr is a relative timeout; FreeBSD answers ETIMEDOUT as Linux does) */
            r = _umtx_op((void *)word, UMTX_OP_WAIT_UINT_PRIVATE, value, relative ? (void *)(uintptr_t)sizeof t : NULL,
                         relative ? &t : NULL);
        }
        if (r != -1 || errno != EFAULT || tries >= 3) return r;
    }
}
pid_t hos_ps5_tid(void) { return (pid_t)pthread_getthreadid_np(); }

/* ---- modules: the libraries the Linux build loads are linked in ---- */
#define MOD_VK ((void *)(uintptr_t)0x48530001)
#define MOD_VULKAN ((void *)(uintptr_t)0x48530002)
#define MOD_SELF ((void *)(uintptr_t)0x48530003)

void *mkwvk_init(const void *host);                                      /* (gpu/vk/vk_main.cpp) */
void mkwvk_close_asked(void);
void *vk_icdGetInstanceProcAddr(void *instance, const char *name);      /* (RADV, linked in) */
extern volatile uint8_t hos_posix_keys[256] __attribute__((weak));       /* (host/posix/display_sdl.c) */
extern volatile int hos_posix_window[4] __attribute__((weak));
int hos_posix_post_message(unsigned msg, uintptr_t wp, intptr_t lp) __attribute__((weak));
int hos_posix_guest_discard(void *p, size_t n) __attribute__((weak));   /* (host/hos_main.c) */
int hos_posix_guest_memfd(void) __attribute__((weak));

void *hos_ps5_dlopen(const char *path, int mode) {
    (void)mode;
    if (!path) return MOD_SELF;
    const char *base = strrchr(path, '/');
    base = base ? base + 1 : path;
    if (!strncasecmp(base, "hookshot_vk.", 12) || !strncasecmp(base, "hyrule_vk.", 10)) return MOD_VK;   /* (Project Hyrule's name) */
    if (!strncasecmp(base, "libvulkan.so", 12) || !strcasecmp(base, "vulkan-1.dll")) return MOD_VULKAN;
    return NULL;   /* (SDL, X11, Wayland ...: not on the console; host/ps5/hos_sdl_ps5.c stands in for SDL) */
}

void *hos_ps5_dlsym(void *module, const char *name) {
    if (!name) return NULL;
    if (module == MOD_VK) {
        if (!strcmp(name, "mkwvk_init")) return (void *)mkwvk_init;
        if (!strcmp(name, "mkwvk_close_asked")) return (void *)mkwvk_close_asked;
        return NULL;
    }
    if (module == MOD_VULKAN) return !strcmp(name, "vkGetInstanceProcAddr") ? (void *)vk_icdGetInstanceProcAddr : NULL;
    /* (RTLD_DEFAULT, or the executable: what the Linux build finds across its .so boundary) */
    if (!strcmp(name, "hos_posix_keys")) return (void *)hos_posix_keys;
    if (!strcmp(name, "hos_posix_window")) return (void *)hos_posix_window;
    if (!strcmp(name, "hos_posix_post_message")) return (void *)hos_posix_post_message;
    if (!strcmp(name, "hos_posix_guest_discard")) return (void *)hos_posix_guest_discard;
    if (!strcmp(name, "hos_posix_guest_memfd")) return NULL;   /* (no dma-bufs: pools are host-pointer imports) */
    return NULL;
}

int hos_ps5_dlclose(void *module) { (void)module; return 0; }

uintptr_t hos_ps5_exe_base(void) {
    extern char __executable_start[] __attribute__((weak));
    return (uintptr_t)__executable_start;
}

/* ---- the end: the shell closes the title (exit() and _exit are a crash report) ---- */
__attribute__((noinline))
void hos_ps5_exit(int code) {
    const uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    const uintptr_t base = hos_ps5_exe_base();
    hos_ps5_klog_terminal("[ps5] exit %d (caller %s%#lx): asking the shell to close the title",
                          code, base ? "eboot+" : "", (unsigned long)(caller - base));
    {   /* (gpu/headset: the PS VR2's display and tracker end before the title does) */
        extern void hos_headset_stop(void) __attribute__((weak));
        if (hos_headset_stop) hos_headset_stop();
    }
    fflush(NULL);
    (void)sceSystemServiceLoadExec("exit", NULL);
    for (;;) sceKernelUsleep(100000);
}

/* ---- what host/posix/prof.c and the C library give the Linux build ---- */
/* shortcut: no sampling profiler on the console (prof.c reads Linux's perf events); HOS_PROFILE does nothing here */
void hos_prof_start(void) {}

/* timegm: the console's libc has none. UTC fields to seconds since 1970, days counted as civil-from-days does
   (Howard Hinnant's algorithm), any year, months normalised. shortcut: belongs in PS5_PayloadSDK's platform layer */
time_t timegm(struct tm *t) {
    long long y = t->tm_year + 1900LL, m = t->tm_mon;
    y += m / 12, m %= 12;
    if (m < 0) m += 12, y--;
    y -= m < 2;
    const long long era = (y >= 0 ? y : y - 399) / 400, yoe = y - era * 400;
    const long long doy = (153 * (m + (m > 1 ? -2 : 10)) + 2) / 5 + t->tm_mday - 1;
    const long long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    const long long days = era * 146097 + doe - 719468;
    return (time_t)(days * 86400 + t->tm_hour * 3600LL + t->tm_min * 60LL + t->tm_sec);
}

/* ---- three calls only libraries a title does not load export (null at run time: ps5/tools/link.sh refuses them) ---- */
int isatty(int fd) { (void)fd; return 0; }   /* (no terminal on the console: standard error goes to klog) */
void hos_ps5_sample_name(pthread_t thread, const char *name);
int pthread_setname_np(pthread_t thread, const char *name) {
    pthread_set_name_np(thread, name);
    hos_ps5_sample_name(thread, name);
    return 0;
}
/* fnmatch for the Win32 FindFirstFile patterns win32_posix.c passes: '*' and '?', FNM_CASEFOLD (the only flag used) */
int fnmatch(const char *pattern, const char *s, int flags) {
    const int fold = (flags & 0x10) != 0;   /* (FNM_CASEFOLD) */
    const char *star = NULL, *resume = NULL;
    while (*s) {
        const char a = fold && *pattern >= 'A' && *pattern <= 'Z' ? (char)(*pattern + 32) : *pattern;
        const char b = fold && *s >= 'A' && *s <= 'Z' ? (char)(*s + 32) : *s;
        if (*pattern == '*') { star = ++pattern, resume = s; continue; }
        if (*pattern && (*pattern == '?' || a == b)) { pattern++, s++; continue; }
        if (!star) return 1;
        pattern = star, s = ++resume;
    }
    while (*pattern == '*') pattern++;
    return *pattern ? 1 : 0;
}

/* ---- a test run's clean stop: a quit-run.txt in the writable data folder (the title folder is read-only in a package)
   makes the title delete it and leave through the shell, as a player's quit would (never a kill: PS5_Vulkan's rule) ---- */
#include <unistd.h>
static void *quit_watch(void *unused) {
    (void)unused;
    char quit[MAX_PATH];
    snprintf(quit, sizeof quit, "%s/quit-run.txt", hos_ps5_data_dir());
    for (;;) {
        sceKernelUsleep(500000);
        if (access(quit, F_OK) == 0) {
            unlink(quit);
            fprintf(stderr, "[ps5] quit-run.txt: the run is over\n");
            hos_ps5_exit(0);
        }
    }
    return NULL;
}
#ifdef PS5_HEAP_TRIM
/* The heap's free memory goes back to the title's pool every 10 s (the platform heap gives its pieces back only whole, and
   only when asked or every few thousand frees): what a burst of shader compiles took is the game's again soon after.
   Not more often: every 2 s, an area loading mapped and unmapped the same memory again and again (23 fps for 27). */
static void *heap_trim_loop(void *unused) {
    (void)unused;
    for (;;) {
        sceKernelUsleep(10000000);
        ps5_heap_trim();
    }
    return NULL;
}
#endif
void hos_ps5_quit_watch(void) {
    pthread_t t;
    if (pthread_create(&t, NULL, quit_watch, NULL) == 0) pthread_detach(t);
#ifdef PS5_HEAP_TRIM
    if (pthread_create(&t, NULL, heap_trim_loop, NULL) == 0) pthread_detach(t);
#endif
}

/* ---- HOS_PS5_TIMING=1: how long the waits the runtime builds on take on the console (each asked for the time named) ---- */
#include <sched.h>
static double now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
/* The console's CPUs as the title sees them, one line at the start: which logical processors the title may run on, which
   share a core, and which share a level 3 cache (the pins below and GetLogicalProcessorInformation go by it). Read on each
   processor in turn (CPUID 0x8000001e: the core; 0x8000001d, cache 3: how many share it). */
#include <cpuid.h>

/* The console's model, by the direct memory the title is given: the same thresholds as VIVR-QSSR's qssr_profile.h
   (Base below 13056 MiB, Pro at or above, unknown outside 8-16 GiB). HOS_PS5_MODEL=base or pro says it instead (a test). */
int hos_ps5_console_model(void) {
    static int known = -1;
    if (known >= 0) return known;
    const long long bytes = (long long)sceKernelGetDirectMemorySize();
    const char *m = getenv("HOS_PS5_MODEL");
    if (m && *m) {
        if (!strcmp(m, "base")) known = HOS_CONSOLE_MODEL_BASE;
        else if (!strcmp(m, "pro")) known = HOS_CONSOLE_MODEL_PRO;
        else known = HOS_CONSOLE_MODEL_UNKNOWN;
    } else {
        known = hos_console_model_for_memory(bytes);
    }
    fprintf(stderr, "[ps5] console: %s (direct memory %llu MiB%s)\n",
            known == HOS_CONSOLE_MODEL_BASE ? "base PS5" : known == HOS_CONSOLE_MODEL_PRO ? "PS5 Pro" : "unknown console",
            (unsigned long long)(bytes >> 20), m && *m ? ", HOS_PS5_MODEL" : "");
    return known;
}
int hos_ps5_is_base(void) { return hos_ps5_console_model() == HOS_CONSOLE_MODEL_BASE; }
int hos_ps5_is_pro(void) { return hos_ps5_console_model() == HOS_CONSOLE_MODEL_PRO; }
uint64_t hos_ps5_l3_mask[2];   /* (the two halves of the title's processors by level 3 cache; 0: not read) */
void hos_ps5_cpu_topology(void) {
    uint64_t was = 0;
    const int got = scePthreadGetaffinity(pthread_self(), &was);
    if (got != 0 || !was) {
        fprintf(stderr, "[ps5] cpus: the thread's affinity could not be read (%#x)\n", (unsigned)got);
        return;
    }
    char line[512];
    int n = 0, first_l3 = -1;
    for (int i = 0; i < 64; i++) {
        if (!(was >> i & 1)) continue;
        if (scePthreadSetaffinity(pthread_self(), 1ull << i) != 0) continue;
        sched_yield();
        unsigned a, b, c, d, share = 0;
        __cpuid_count(0x8000001e, 0, a, b, c, d);
        const unsigned apic = a, core = b & 0xff;
        __cpuid_count(0x8000001d, 3, a, b, c, d);
        if ((a & 0x1f) && ((a >> 5) & 7) == 3) share = ((a >> 14) & 0xfff) + 1;
        int l3 = (int)apic;
        for (unsigned s = share; s > 1; s >>= 1) l3 >>= 1;   /* (the processors of one cache: the APIC id less its low bits) */
        if (first_l3 < 0) first_l3 = l3;
        if (share) hos_ps5_l3_mask[l3 != first_l3] |= 1ull << i;
        if (n < (int)sizeof line - 32) n += snprintf(line + n, sizeof line - n, " %d:c%u/L%d", i, core, l3);
    }
    scePthreadSetaffinity(pthread_self(), was);
    fprintf(stderr, "[ps5] cpus: allowed %#llx; processor:core/L3%s; L3 halves %#llx %#llx\n", (unsigned long long)was, line,
            (unsigned long long)hos_ps5_l3_mask[0], (unsigned long long)hos_ps5_l3_mask[1]);
}

/* (HOS_PS5_TIMING=1) A file written in the title's folder, and what the other threads feel of it: one that only
   computes and one that opens another file there, while 24 MB are written, closed and renamed as the renderer saves its
   pipeline cache in play. Each step's time, and the longest pause each of the two threads saw. */
static volatile int file_probe_stop;
static double file_probe_gap[2];
static void *file_probe_cpu(void *unused) {
    (void)unused;
    double last = now_ms();
    while (!file_probe_stop) {
        const double t = now_ms();
        if (t - last > file_probe_gap[0]) file_probe_gap[0] = t - last;
        last = t;
    }
    return NULL;
}
static void *file_probe_open(void *unused) {
    (void)unused;
    while (!file_probe_stop) {
        const double t = now_ms();
        FILE *f = fopen("/app0/param.json", "rb");
        if (f) fclose(f);
        if (now_ms() - t > file_probe_gap[1]) file_probe_gap[1] = now_ms() - t;
        struct timespec ms = {0, 1000000};
        nanosleep(&ms, NULL);
    }
    return NULL;
}
/* QueryPerformanceCounter's clock (host/posix/windows.h): the time stamp counter's rate as the system gives it, or
   measured against CLOCK_MONOTONIC over 20 ms where it gives none; set before main, and at the first read otherwise. */
uint64_t hos_ps5_tsc0, hos_ps5_tsc_mult;
int64_t hos_ps5_ns0;
__attribute__((constructor)) void hos_ps5_clock_init(void) {
    uint64_t sceKernelGetTscFrequency(void);
    if (hos_ps5_tsc_mult) return;
    struct timespec t;
    uint64_t hz = sceKernelGetTscFrequency();
    if (hz < 100000000ull) {
        clock_gettime(CLOCK_MONOTONIC, &t);
        const int64_t a = (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec;
        const uint64_t ta = __builtin_ia32_rdtsc();
        usleep(20000);
        clock_gettime(CLOCK_MONOTONIC, &t);
        hz = (uint64_t)((__builtin_ia32_rdtsc() - ta) * 1e9 / (double)((int64_t)t.tv_sec * 1000000000LL + t.tv_nsec - a));
    }
    clock_gettime(CLOCK_MONOTONIC, &t);
    hos_ps5_tsc0 = __builtin_ia32_rdtsc();
    hos_ps5_ns0 = (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec;
    __atomic_store_n(&hos_ps5_tsc_mult, (uint64_t)(((unsigned __int128)1000000000ull << 32) / hz), __ATOMIC_RELEASE);
    fprintf(stderr, "[ps5] clock: the time stamp counter at %llu Hz\n", (unsigned long long)hz);
}

/* (after Longshot Oberon's CK2) The same clock for std::chrono::steady_clock and for the driver's own (Mesa's
   c23_timespec_get, TIME_MONOTONIC), which asked the system each time. Both are CLOCK_MONOTONIC's nanoseconds as before.
   HOS_PS5_CLOCK_WRAP=0: the system's */
int __real_c23_timespec_get(struct timespec *ts, int base);
int64_t __real__ZNSt3__16chrono12steady_clock3nowEv(void);   /* (a time_point is its 64-bit count, returned as one) */
static int clock_wrap_on(void) {
    static int on = -1;
    int v = __atomic_load_n(&on, __ATOMIC_RELAXED);
    if (__builtin_expect(v < 0, 0)) {
        const char *e = getenv("HOS_PS5_CLOCK_WRAP");
        v = !(e && *e == '0');
        __atomic_store_n(&on, v, __ATOMIC_RELAXED);
    }
    return v;
}
int __wrap_c23_timespec_get(struct timespec *ts, int base) {
    if (!ts || base != 2 /* TIME_MONOTONIC */ || !clock_wrap_on()) return __real_c23_timespec_get(ts, base);
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    ts->tv_sec = (time_t)(c.QuadPart / 1000000000LL), ts->tv_nsec = (long)(c.QuadPart % 1000000000LL);
    return base;
}
int64_t __wrap__ZNSt3__16chrono12steady_clock3nowEv(void) {
    if (!clock_wrap_on()) return __real__ZNSt3__16chrono12steady_clock3nowEv();
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return c.QuadPart;
}

static int file_there(const char *path) { return access(path, R_OK) == 0; }
const char *hos_ps5_exe(void) {
    static const char *picked;   /* (the same answer from every thread) */
    const char *exe = __atomic_load_n(&picked, __ATOMIC_ACQUIRE);
    if (!exe) __atomic_store_n(&picked, exe = hos_ps5_pick_exe(file_there), __ATOMIC_RELEASE);
    return exe;
}
/* The game's package on the console: HOS_PS5_NUP, else oot.nup in the title folder itself (/app0, i.e.
   /data/homebrew/PPSA93339: everything in one folder; NUP1, 2026-11-27), else the copy an emulator there already keeps, so
   one file serves both: PS5_Lichii's folder, then the one it had before 2026-11-10 (when none is there, Lichii's, for the
   message). */
const char *hos_ps5_nup(void) {
    static char data_nup[MAX_PATH];
    snprintf(data_nup, sizeof data_nup, "%s/oot.nup", hos_ps5_data_dir());
    const char *const places[] = {"/app0/oot.nup", data_nup, "/data/homebrew/PPSA93339/oot.nup",
                                  "/data/lichii/roms/oot/oot.nup", "/data/prosperoeden/roms/oot/oot.nup"};
    const char *set = getenv("HOS_PS5_NUP");
    if (set && *set) return set;
    for (size_t i = 0; i < sizeof places / sizeof *places; i++)
        if (access(places[i], R_OK) == 0) return places[i];
    return places[3];
}
static double file_probe_read_gap;
static void *file_probe_read(void *unused) {   /* (the game's own reads: 64 KiB pieces of its package, here and there) */
    (void)unused;
    const char *nup = hos_ps5_nup();
    FILE *f = fopen(nup, "rb");
    if (!f) return NULL;
    static char piece[65536];
    uint64_t at = 12345;
    while (!file_probe_stop) {
        at = at * 6364136223846793005ull + 1442695040888963407ull;
        const double t = now_ms();
        fseeko(f, (off_t)((at >> 20) % (20ull << 30)) & ~(off_t)0xffff, SEEK_SET);
        if (fread(piece, 1, sizeof piece, f) == 0) clearerr(f);
        if (now_ms() - t > file_probe_read_gap) file_probe_read_gap = now_ms() - t;
    }
    fclose(f);
    return NULL;
}
static void file_probe_at(const char *dir) {
    char path[256], tmp[256];
    snprintf(path, sizeof path, "%s/probe-file.bin", dir);
    snprintf(tmp, sizeof tmp, "%s/probe-file.bin.tmp", dir);
    const size_t n = 24u << 20;
    char *data = malloc(n);
    if (!data) return;
    memset(data, 0x5a, n);
    file_probe_stop = 0, file_probe_gap[0] = file_probe_gap[1] = 0;
    pthread_t a, b, c;
    file_probe_read_gap = 0;
    pthread_create(&a, NULL, file_probe_cpu, NULL);
    pthread_create(&b, NULL, file_probe_open, NULL);
    pthread_create(&c, NULL, file_probe_read, NULL);
    { struct timespec warm = {0, 300000000}; nanosleep(&warm, NULL); }
    const double idle_read = file_probe_read_gap;
    file_probe_read_gap = 0;
    const double t0 = now_ms();
    FILE *f = fopen(tmp, "wb");
    const double t1 = now_ms();
    if (f) fwrite(data, 1, n, f);
    const double t2 = now_ms();
    if (f) fclose(f);
    const double t3 = now_ms();
    rename(tmp, path);
    const double t4 = now_ms();
    unlink(path);
    const double t5 = now_ms();
    file_probe_stop = 1;
    pthread_join(a, NULL);
    pthread_join(b, NULL);
    pthread_join(c, NULL);
    free(data);
    fprintf(stderr, "[ps5] timing: a read of 64 KiB from the game's package: %.1f ms at most with nothing written, %.1f ms while "
            "the 24 MB went to %s\n", idle_read, file_probe_read_gap, dir);
    fprintf(stderr, "[ps5] timing: 24 MB to %s: open %.1f ms, write %.1f, close %.1f, rename %.1f, unlink %.1f; meanwhile a "
            "computing thread paused %.1f ms at most, one opening a file in /app0 %.1f ms\n", dir, t1 - t0, t2 - t1, t3 - t2,
            t4 - t3, t5 - t4, file_probe_gap[0], file_probe_gap[1]);
}
/* (HOS_PS5_TIMING=2) A file grown to 2 GiB in pieces of 24 MB, each piece timed: whether a write at the end of a large file
   costs more than one at the end of a small one (the program cache is one file of several GB, written at its end). */
static void file_probe_grow(void) {
    const size_t n = 24u << 20;
    char *data = malloc(n);
    if (!data) return;
    memset(data, 0x5a, n);
    char path[MAX_PATH];
    snprintf(path, sizeof path, "%s/probe-grow.bin", hos_ps5_data_dir());
    FILE *f = fopen(path, "wb");
    if (!f) { free(data); return; }
    setvbuf(f, NULL, _IONBF, 0);
    char line[1024];
    int at = 0;
    for (int i = 0; i < 86; i++) {
        const double t0 = now_ms();
        fwrite(data, 1, n, f);
        if (i % 6 == 0 && at < (int)sizeof line - 24) at += snprintf(line + at, sizeof line - at, " %d MB: %.0f ms;", i * 24, now_ms() - t0);
        if (i % 6 == 0) fprintf(stderr, "[ps5] timing: (growing) at %d MB a piece of 24 MB took %.0f ms\n", i * 24, now_ms() - t0);
    }
    const double t0 = now_ms();
    fclose(f);
    const double t1 = now_ms();
    unlink(path);
    free(data);
    fprintf(stderr, "[ps5] timing: 24 MB written at the end of a file of%s close %.0f ms, unlink %.0f ms\n", line, t1 - t0, now_ms() - t1);
}
static void hos_ps5_file_probe(void) {
    if (getenv("HOS_PS5_TIMING") && *getenv("HOS_PS5_TIMING") == '2') file_probe_grow();
    file_probe_at(hos_ps5_data_dir());
}

void hos_ps5_timing_probe(void) {
    const char *e = getenv("HOS_PS5_TIMING");
    if (!e || (*e != '1' && *e != '2')) return;
    pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    pthread_condattr_t ca;
    pthread_cond_t cv;
    pthread_condattr_init(&ca);
    const int clock_set = pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
    pthread_cond_init(&cv, &ca);
    struct timespec at;
    clock_gettime(CLOCK_MONOTONIC, &at);
    at.tv_nsec += 10000000;
    if (at.tv_nsec >= 1000000000) at.tv_sec++, at.tv_nsec -= 1000000000;
    pthread_mutex_lock(&mu);
    double t0 = now_ms();
    const int r = pthread_cond_timedwait(&cv, &mu, &at);
    const double cond_ms = now_ms() - t0;
    pthread_mutex_unlock(&mu);
    volatile uint32_t word = 0;
    struct timespec ten = {0, 10000000};
    t0 = now_ms();
    const long fr = hos_ps5_futex(&word, FUTEX_WAIT_PRIVATE, 0, &ten);
    const double futex_ms = now_ms() - t0;
    t0 = now_ms();
    for (int i = 0; i < 10; i++) Sleep(1);
    const double sleep_ms = (now_ms() - t0) / 10;
    struct timespec one = {0, 1000000};
    t0 = now_ms();
    for (int i = 0; i < 10; i++) nanosleep(&one, NULL);
    const double nano_ms = (now_ms() - t0) / 10;
    t0 = now_ms();
    for (int i = 0; i < 1000; i++) sched_yield();
    const double yield_us = (now_ms() - t0);
    {   /* (the log: hookshot_log.txt is unbuffered, a write a line) */
        char probe[MAX_PATH];
        snprintf(probe, sizeof probe, "%s/probe-write.txt", hos_ps5_data_dir());
        FILE *f = fopen(probe, "w");
        if (f) {
            setvbuf(f, NULL, _IONBF, 0);
            double worst = 0;
            const double w0 = now_ms();
            for (int i = 0; i < 200; i++) {
                const double s0 = now_ms();
                fputs("[hos probe] a line of about the length the runtime logs, eighty characters or so....\n", f);
                fflush(f);
                if (now_ms() - s0 > worst) worst = now_ms() - s0;
            }
            fprintf(stderr, "[ps5] timing: 200 unbuffered log lines to the data folder took %.1f ms (longest %.2f ms)\n", now_ms() - w0, worst);
            fclose(f);
            unlink(probe);
        }
    }
    {   /* (the VSync thread's sleep: host/hos_thread.c sleep_ns, a waitable timer, 60 times 16.7 ms) */
        HANDLE timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
        double worst = 0;
        const double v0 = now_ms();
        for (int i = 0; i < 60; i++) {
            LARGE_INTEGER due;
            due.QuadPart = -166666;
            const double s0 = now_ms();
            SetWaitableTimerEx(timer, &due, 0, NULL, NULL, NULL, 0);
            WaitForSingleObject(timer, INFINITE);
            if (now_ms() - s0 > worst) worst = now_ms() - s0;
        }
        fprintf(stderr, "[ps5] timing: 60 waitable-timer sleeps of 16.7 ms took %.1f ms (longest %.1f ms)\n", now_ms() - v0, worst);
    }
    hos_ps5_file_probe();
    fprintf(stderr, "[ps5] timing: cond 10 ms (monotonic clock set %d) took %.2f ms (result %d); futex 10 ms took %.2f ms "
            "(result %ld); Sleep(1) %.2f ms; nanosleep 1 ms %.2f ms; sched_yield %.2f us\n", clock_set, cond_ms, r, futex_ms,
            fr, sleep_ms, nano_ms, yield_us);
}


/* ---- HOS_PS5_SAMPLE=<start>,<seconds>: a sampling profiler. From <start> seconds after launch, for <seconds>, every
   thread started through CreateThread is interrupted (SIGUSR1) every 2 ms in turn, and the chain of calls it was in is
   counted: the instruction, then up to 10 return addresses found through the frame pointers (everything here is built
   with them; a sample in a system library starts from the word at its stack pointer, as its system-call wrappers are
   leaf functions). <data>/ps5_samples.txt gets one line per thread and chain: "<count> <thread> <eboot offset>..."
   (ps5/tools/samples.py names them). No allocation and no thread-local storage in the handler. ---- */
#include <signal.h>
#include <ucontext.h>
#include <ps5platform/context.h>   /* (the console's machine context: mc_rip where the fork's header puts it) */
#define SAMPLE_THREADS 256
#define SAMPLE_SLOTS 2048
#define SAMPLE_DEPTH 11
typedef struct { uint64_t hash; uint32_t count; uint8_t n; uintptr_t at[SAMPLE_DEPTH]; } SampleChain;
typedef struct { pthread_t th; char name[32]; volatile int used; SampleChain chain[SAMPLE_SLOTS]; uint32_t other; } SampleThread;
static SampleThread *sample_threads;
static volatile int sample_n;
static volatile int sample_on;

void hos_ps5_sample_register(void) {
    static _Thread_local int registered;   /* (once a thread: the renderer's own threads come by SetThreadPriority) */
    if (!sample_threads || registered) return;
    registered = 1;
    const int i = __atomic_fetch_add(&sample_n, 1, __ATOMIC_ACQ_REL);
    if (i >= SAMPLE_THREADS) return;
    sample_threads[i].th = pthread_self();
    snprintf(sample_threads[i].name, sizeof sample_threads[i].name, "thread%d", i);
    __atomic_store_n(&sample_threads[i].used, 1, __ATOMIC_RELEASE);
}
void hos_ps5_sample_name(pthread_t thread, const char *name) {
    if (!sample_threads) return;
    for (int i = 0; i < sample_n && i < SAMPLE_THREADS; i++)
        if (sample_threads[i].used && pthread_equal(sample_threads[i].th, thread)) {
            snprintf(sample_threads[i].name, sizeof sample_threads[i].name, "%s", name);
            for (char *c = sample_threads[i].name; *c; c++) if (*c == ' ') *c = '_';
        }
}
static void sample_handler(int sig, siginfo_t *si, void *uctx) {
    (void)sig, (void)si;
    if (!sample_on) return;
    const pthread_t me = pthread_self();
    const ucontext_t *uc = (const ucontext_t *)uctx;
    const uintptr_t base = hos_ps5_exe_base();
    uintptr_t at[SAMPLE_DEPTH];
    int n = 0;
    uintptr_t rip = (uintptr_t)uc->uc_mcontext.mc_rip - base;
    at[n++] = rip;
    const uintptr_t lo = (uintptr_t)uc->uc_mcontext.mc_rsp, hi = lo + (16u << 20);
    if (rip >= 0x7f0000000ull) at[n++] = *(const uintptr_t *)lo - base;   /* (a system-call wrapper's caller) */
    uintptr_t fp = (uintptr_t)uc->uc_mcontext.mc_rbp;
    while (n < SAMPLE_DEPTH && fp >= lo && fp < hi && !(fp & 7)) {
        at[n++] = ((const uintptr_t *)fp)[1] - base;
        const uintptr_t next = ((const uintptr_t *)fp)[0];
        if (next <= fp) break;
        fp = next;
    }
    uint64_t h = 1469598103934665603ull;
    for (int k = 0; k < n; k++) h = (h ^ at[k]) * 1099511628211ull;
    for (int i = 0; i < sample_n && i < SAMPLE_THREADS; i++) {
        SampleThread *t = &sample_threads[i];
        if (!t->used || !pthread_equal(t->th, me)) continue;
        uint32_t slot = (uint32_t)(h >> 40) & (SAMPLE_SLOTS - 1);
        for (int probe = 0; probe < 64; probe++, slot = (slot + 1) & (SAMPLE_SLOTS - 1)) {
            SampleChain *c = &t->chain[slot];
            if (c->count && c->hash != h) continue;
            if (!c->count) {
                c->hash = h, c->n = (uint8_t)n;
                for (int k = 0; k < n; k++) c->at[k] = at[k];
            }
            c->count++;
            return;
        }
        t->other++;
        return;
    }
}
static void *sampler_main(void *arg) {
    const int start = (int)(intptr_t)arg >> 16, seconds = (int)(intptr_t)arg & 0xffff;
    sceKernelUsleep((unsigned)start * 1000000u);
    sample_on = 1;
    fprintf(stderr, "[ps5] sampling %d threads for %d s\n", sample_n, seconds);
    const double end = now_ms() + seconds * 1000.0;
    while (now_ms() < end) {
        for (int i = 0; i < sample_n && i < SAMPLE_THREADS; i++)
            if (sample_threads[i].used) pthread_kill(sample_threads[i].th, SIGUSR1);
        sceKernelUsleep(2000);
    }
    sample_on = 0;
    sceKernelUsleep(50000);
    char sample_path[MAX_PATH];
    snprintf(sample_path, sizeof sample_path, "%s/ps5_samples.txt", hos_ps5_data_dir());
    FILE *f = fopen(sample_path, "w");
    if (!f) return NULL;
    for (int i = 0; i < sample_n && i < SAMPLE_THREADS; i++) {
        SampleThread *t = &sample_threads[i];
        for (int k = 0; k < SAMPLE_SLOTS; k++) {
            const SampleChain *c = &t->chain[k];
            if (!c->count) continue;
            fprintf(f, "%u %s", c->count, t->name);
            for (int d = 0; d < c->n; d++) fprintf(f, " 0x%lx", (unsigned long)c->at[d]);
            fputc('\n', f);
        }
        if (t->other) fprintf(f, "%u %s other\n", t->other, t->name);
    }
    fclose(f);
    fprintf(stderr, "[ps5] samples written to %s\n", sample_path);
    return NULL;
}
void hos_ps5_sample_start(void) {
    const char *e = getenv("HOS_PS5_SAMPLE");
    int start = 0, seconds = 0;
    if (!e || sscanf(e, "%d,%d", &start, &seconds) != 2 || seconds <= 0) return;
    sample_threads = calloc(SAMPLE_THREADS, sizeof *sample_threads);
    if (!sample_threads) return;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = sample_handler;
    sa.sa_flags = SA_SIGINFO | SA_RESTART;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGUSR1, &sa, NULL);
    pthread_t t;
    if (pthread_create(&t, NULL, sampler_main, (void *)(intptr_t)(start << 16 | (seconds & 0xffff))) == 0) pthread_detach(t);
}

/* ---- SRW locks (host/posix/windows.h): one word, zero when free. Bit 31 a writer holds it, bit 30 a thread sleeps on
   it, bits 0-29 the readers holding it. A thread that cannot take it spins a little, then sets the sleeper bit and waits
   on the word; a release that finds the bit clears it and wakes every sleeper, which try again. Readers do not come in
   while a sleeper is marked, so a waiting writer is not starved by a stream of readers. ---- */
#define SRW_W 0x80000000u
#define SRW_S 0x40000000u
#define SRW_R 0x3fffffffu
#define SRW_SPINS 100
static void srw_sleep(volatile uint32_t *w, uint32_t seen) {
    if (!(seen & SRW_S) && !__atomic_compare_exchange_n(w, &seen, seen | SRW_S, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) return;
    hos_ps5_futex(w, FUTEX_WAIT_PRIVATE, seen | SRW_S, NULL);
}
static void srw_wake(volatile uint32_t *w) {
    __atomic_fetch_and(w, ~SRW_S, __ATOMIC_RELAXED);
    hos_ps5_futex(w, FUTEX_WAKE_PRIVATE, 0x7fffffff, NULL);
}
int hos_srw_try_lock(SRWLOCK *l) {
    uint32_t s = __atomic_load_n(&l->w, __ATOMIC_RELAXED);
    while (!(s & (SRW_W | SRW_R)))
        if (__atomic_compare_exchange_n(&l->w, &s, s | SRW_W, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return 1;
    return 0;
}
void hos_srw_lock(SRWLOCK *l) {
    for (int spin = 0;; spin++) {
        uint32_t s = __atomic_load_n(&l->w, __ATOMIC_RELAXED);
        if (!(s & (SRW_W | SRW_R))) {
            if (__atomic_compare_exchange_n(&l->w, &s, s | SRW_W, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
            continue;
        }
        if (spin < SRW_SPINS) __builtin_ia32_pause();
        else srw_sleep(&l->w, s);
    }
}
void hos_srw_unlock(SRWLOCK *l) {
    if (__atomic_fetch_and(&l->w, ~SRW_W, __ATOMIC_RELEASE) & SRW_S) srw_wake(&l->w);
}
int hos_srw_try_lock_shared(SRWLOCK *l) {
    uint32_t s = __atomic_load_n(&l->w, __ATOMIC_RELAXED);
    while (!(s & (SRW_W | SRW_S)))
        if (__atomic_compare_exchange_n(&l->w, &s, s + 1, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return 1;
    return 0;
}
void hos_srw_lock_shared(SRWLOCK *l) {
    for (int spin = 0;; spin++) {
        uint32_t s = __atomic_load_n(&l->w, __ATOMIC_RELAXED);
        if (!(s & (SRW_W | SRW_S))) {
            if (__atomic_compare_exchange_n(&l->w, &s, s + 1, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
            continue;
        }
        if (spin < SRW_SPINS) __builtin_ia32_pause();
        else srw_sleep(&l->w, s);
    }
}
void hos_srw_unlock_shared(SRWLOCK *l) {
    const uint32_t s = __atomic_sub_fetch(&l->w, 1, __ATOMIC_RELEASE);
    if (!(s & SRW_R) && (s & SRW_S)) srw_wake(&l->w);
}
void hos_srw_release(SRWLOCK *l) {
    if (__atomic_load_n(&l->w, __ATOMIC_RELAXED) & SRW_W) hos_srw_unlock(l);
    else hos_srw_unlock_shared(l);
}

/* The title's free direct memory in all, whatever its pieces' sizes: every allocated range walked (~240 of them in play). */
static uint64_t direct_room_now(uint64_t *pieces, uint64_t *largest) {
    struct { int64_t start, end; int type; } q;
    int sceKernelDirectMemoryQuery(int64_t offset, int flags, void *info, size_t size);
    const int64_t total = (int64_t)sceKernelGetDirectMemorySize();
    uint64_t held = 0, n = 0, gap = 0;
    int64_t off = 0, last_end = 0;
    while (off < total && sceKernelDirectMemoryQuery(off, 1, &q, sizeof q) == 0 && q.end > q.start) {
        if (q.start > last_end) n++, gap = (uint64_t)(q.start - last_end) > gap ? (uint64_t)(q.start - last_end) : gap;
        held += (uint64_t)(q.end - q.start), last_end = q.end, off = q.end;
    }
    if (last_end < total) n++, gap = (uint64_t)(total - last_end) > gap ? (uint64_t)(total - last_end) : gap;
    if (pieces) *pieces = n;
    if (largest) *largest = gap;
    return (uint64_t)total - held;
}
/* The same for whoever asks often, the renderer at every texture it makes (gpu/vk/vk_texture.cpp): the last walk's answer, less
   what was taken since.
   (after Longshot Oberon's ROOM1 and ROOM2) Before, the first to ask after 250 ms walked, as a rule the render thread in the
   middle of a frame, and everyone else had an answer up to 250 ms old: in an area's first frames 400 MB of textures were made
   before the first one under the game's reserve. Now the memory guard's thread alone walks, every 200 ms, and what the driver's
   winsys and this file took since is counted off at once (what was given back shows at the next walk: the driver counts a
   buffer out before the GPU lets go of its memory). With no guard, or one that has not come by for a second, the asker walks as
   before. HOS_PS5_ROOM_COUNT=0: the walks alone. HOS_PS5_ROOM_WALK=0: walked by whoever asks */
extern uint64_t radv_ps5_allocated_bytes;
static uint64_t direct_counted(void) {
    return __atomic_load_n(&radv_ps5_allocated_bytes, __ATOMIC_RELAXED) + __atomic_load_n(&direct_own, __ATOMIC_RELAXED);
}
static int64_t room_at;
static uint64_t room_sum, room_walked;   /* (free at the walk and counted then: less what is counted now, it is what is free now) */
static int room_count = -1;
static volatile int guard_walks;
static uint64_t room_look(uint64_t *largest) {
    if (room_count < 0) {
        const char *e = getenv("HOS_PS5_ROOM_COUNT");
        room_count = !(e && *e == '0');
    }
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    const uint64_t counted = room_count ? direct_counted() : 0, room = direct_room_now(NULL, largest);
    __atomic_store_n(&room_walked, room, __ATOMIC_RELAXED);
    __atomic_store_n(&room_sum, room + counted, __ATOMIC_RELAXED);
    __atomic_store_n(&room_at, now.QuadPart, __ATOMIC_RELEASE);
    return room;
}
static uint64_t room_left(void) {
    const uint64_t all = __atomic_load_n(&room_sum, __ATOMIC_RELAXED), counted = room_count > 0 ? direct_counted() : 0,
                   most = __atomic_load_n(&room_walked, __ATOMIC_RELAXED), left = all > counted ? all - counted : 0;
    return left < most ? left : most;
}
uint64_t hos_ps5_direct_room(void) {
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    const int64_t was = __atomic_load_n(&room_at, __ATOMIC_ACQUIRE);
    /* (250 ms, not 50: every look walks every allocated range, ~2,000 of them once memory went back in pieces, klog_12) */
    if (!was || now.QuadPart - was > (guard_walks ? 1000000000LL : 250000000LL)) (void)room_look(NULL);
    return room_left();
}

/* HOS_PS5_ZERO_SCAN=1: how much of the game's backed memory holds nothing but zeros, by 64 KiB unit (pages it never wrote, or
   cleared: what a first-touch commit would not have backed). Read 64 MiB at a time under the window's lock, so no unit goes
   away under the read; units the game has made unreadable are left out */
static uint64_t zero_units_now(uint64_t *ahead) {
    uint64_t zero = 0;
    *ahead = 0;
    for (uint64_t u = 0; u < GUEST_UNITS; u += 1024) {
        pthread_mutex_lock(&window_lock);
        for (uint64_t k = u; k < u + 1024 && k < GUEST_UNITS; k++) {
            if (unit_state[k] != U_COMMITTED) continue;
            void *at = (void *)(HOS_PS5_GUEST_LO + k * UNIT), *start = NULL, *end = NULL;
            uint32_t prot = 0;
            if (sceKernelQueryMemoryProtection(at, &start, &end, &prot) != 0 || !(prot & PS5_KERNEL_PROT_CPU_READ) ||
                (uintptr_t)end < (uintptr_t)at + UNIT)
                continue;
            const uint64_t *p = at;
            size_t i = 0;
            while (i < UNIT / 8 && !p[i]) i++;
            zero += i == UNIT / 8;
            if (i == UNIT / 8 && unit_ahead && unit_ahead[k]) (*ahead)++;
        }
        pthread_mutex_unlock(&window_lock);
    }
    *ahead *= UNIT;
    return zero * UNIT;
}

/* ---- HOS_PS5_CPU=1: the whole process's CPU use every 5 s (every thread, the ones the sampler cannot see too) ---- */
#include <sys/resource.h>
static void *cpu_meter(void *unused) {
    (void)unused;
    if (getenv("HOS_PS5_ZERO_SCAN")) {
        uint8_t *marks = calloc(GUEST_UNITS, 1);
        pthread_mutex_lock(&window_lock);
        unit_ahead = marks;
        pthread_mutex_unlock(&window_lock);
    }
    struct rusage before;
    getrusage(RUSAGE_SELF, &before);
    double t0 = now_ms();
    for (;;) {
        sceKernelUsleep(5000000);
        struct rusage now;
        getrusage(RUSAGE_SELF, &now);
        const double t = now_ms();
        const double user = (now.ru_utime.tv_sec - before.ru_utime.tv_sec) * 1e3 + (now.ru_utime.tv_usec - before.ru_utime.tv_usec) / 1e3;
        const double sys = (now.ru_stime.tv_sec - before.ru_stime.tv_sec) * 1e3 + (now.ru_stime.tv_usec - before.ru_stime.tv_usec) / 1e3;
        int64_t at = 0;
        size_t largest = 0;
        sceKernelAvailableDirectMemorySize(0, sceKernelGetDirectMemorySize(), 0x10000, &at, &largest);
        struct ps5_heap_stats heap = {0};
        ps5_heap_stats(&heap);
        {   /* (who holds the title's direct memory: what is taken, what is free in how many pieces, and what the guest window
               keeps without using it (the units a decommit left, the rest of its current block)) */
            uint64_t pieces = 0;
            const uint64_t room = direct_room_now(&pieces, NULL), total = sceKernelGetDirectMemorySize();
            pthread_mutex_lock(&window_lock);
            const uint64_t kept = (uint64_t)free_count * UNIT, ahead = (uint64_t)(block_end - block_next);
            pthread_mutex_unlock(&window_lock);
            if (getenv("HOS_PS5_ZERO_SCAN")) {
                const double z0 = now_ms();
                uint64_t ahead = 0;
                const uint64_t zero = zero_units_now(&ahead);
                fprintf(stderr, "[ps5] guest pages: %llu MiB of %llu backed hold only zeros, %llu MiB of those backed for the "
                        "GPU or a file read before the game touched them (read in %.0f ms)\n", (unsigned long long)(zero >> 20),
                        (unsigned long long)(committed_bytes >> 20), (unsigned long long)(ahead >> 20), now_ms() - z0);
            }
            extern uint64_t radv_ps5_allocated_bytes;   /* (the driver's buffers, all of them: its winsys counts them) */
            fprintf(stderr, "[ps5] direct memory: %llu MiB taken, %llu free in %llu pieces; the driver's buffers %llu MiB; the guest "
                    "window keeps %llu MiB of decommitted units and %llu MiB of its block unused\n",
                    (unsigned long long)((total - room) >> 20), (unsigned long long)(room >> 20), (unsigned long long)pieces,
                    (unsigned long long)(__atomic_load_n(&radv_ps5_allocated_bytes, __ATOMIC_RELAXED) >> 20),
                    (unsigned long long)(kept >> 20), (unsigned long long)(ahead >> 20));
            {   /* (the title's flexible memory, param.json's kernel.flexibleMemorySize: libkernel's own stacks, the system
                   libraries' heaps. Its least free so far says how far param.json can lower it) */
                extern int32_t sceKernelAvailableFlexibleMemorySize(size_t *size) __attribute__((weak));
                static size_t least = (size_t)-1;
                size_t flex = 0;
                if (sceKernelAvailableFlexibleMemorySize && sceKernelAvailableFlexibleMemorySize(&flex) == 0) {
                    if (flex < least) least = flex;
                    fprintf(stderr, "[ps5] flexible memory: %llu MiB free (least so far %llu MiB); direct pool %llu MiB\n",
                            (unsigned long long)(flex >> 20), (unsigned long long)(least >> 20),
                            (unsigned long long)(total >> 20));
                }
            }
            /* (a driver built with its buffers counted by purpose and size, for diagnosis: PS5_Mesa's radv_ps5_bo.c) */
            extern uint64_t radv_ps5_account_bytes[6][3] __attribute__((weak)), radv_ps5_account_count[6][3] __attribute__((weak));
            if (radv_ps5_account_bytes) {
                static const char *const rows[6] = {"application", "queries", "descriptor pools", "uploads and fences",
                                                    "shader code and scratch", "command streams"};
                char line[640];
                int n = 0;
                for (int r = 0; r < 6; r++)
                    n += snprintf(line + n, sizeof line - n, "; %s %llu MiB (%llu+%llu+%llu in %llu+%llu+%llu)", rows[r],
                                  (unsigned long long)((radv_ps5_account_bytes[r][0] + radv_ps5_account_bytes[r][1] +
                                                        radv_ps5_account_bytes[r][2]) >> 20),
                                  (unsigned long long)(radv_ps5_account_bytes[r][0] >> 20),
                                  (unsigned long long)(radv_ps5_account_bytes[r][1] >> 20),
                                  (unsigned long long)(radv_ps5_account_bytes[r][2] >> 20),
                                  (unsigned long long)radv_ps5_account_count[r][0], (unsigned long long)radv_ps5_account_count[r][1],
                                  (unsigned long long)radv_ps5_account_count[r][2]);
                fprintf(stderr, "[ps5] driver buffers by purpose (under 1 MiB + under 16 + larger)%s\n", line);
            }
        }
#ifdef PS5_HEAP_TRIM   /* (a platform heap that counts what its arenas hold in blocks handed out: PS5_PayloadSDK 55a2de0) */
        fprintf(stderr, "[ps5] heap: %llu MiB mapped in %u segments, %llu MiB of it in blocks in use, %u arenas\n",
                (unsigned long long)(heap.mapped_bytes >> 20), heap.segments, (unsigned long long)(heap.in_use_bytes >> 20), heap.arenas);
#endif
        fprintf(stderr, "[ps5] cpu: %.0f%% of one core (user %.0f%%, system %.0f%%) over %.1f s; guest pages %llu MiB; heap %llu MiB "
                "(peak %llu); stacks %lld MiB in %lld; direct memory %lld MiB, largest free piece %llu MiB\n",
                100 * (user + sys) / (t - t0), 100 * user / (t - t0), 100 * sys / (t - t0), (t - t0) / 1e3,
                (unsigned long long)(committed_bytes >> 20), (unsigned long long)(heap.mapped_bytes >> 20),
                (unsigned long long)(heap.peak_bytes >> 20), (long long)(stack_bytes >> 20), (long long)stack_count,
                (long long)(sceKernelGetDirectMemorySize() >> 20), (unsigned long long)(largest >> 20));
        before = now, t0 = t;
    }
    return NULL;
}
/* The console's running statistics (the CPU and memory lines every 5 s, the threads by CPU time every 30 s, the heap by caller
   every minute): off in play, because each walks the title's memory map or its threads, and frames that took long stood beside
   those walks (after Longshot Oberon's STATS0). HOS_PS5_STATS=1: all three; each has its own switch, which goes first */
int hos_ps5_stats_on(const char *name) {
    const char *e = getenv(name);
    if (!e || !*e) e = getenv("HOS_PS5_STATS");
    return e && atoi(e) != 0;
}

void hos_ps5_cpu_meter(void) {
    if (!hos_ps5_stats_on("HOS_PS5_CPU")) return;
    pthread_t t;
    if (pthread_create(&t, NULL, cpu_meter, NULL) == 0) pthread_detach(t);
}

/* The console's largest free direct-memory piece now (the renderer's budget: gpu/vk/vk_vma.cpp ps5_render_budget) */
uint64_t hos_ps5_direct_free(void) {
    int64_t at = 0;
    size_t largest = 0;
    if (sceKernelAvailableDirectMemorySize(0, sceKernelGetDirectMemorySize(), 0x10000, &at, &largest) != 0) return 0;
    return largest;
}

/* ---- (base PS5) The memory guard: the title closes itself before the console's memory runs out ----
   Run A: the game, the renderer and the heap took the last of the title's 12,016 MiB (5 MiB free), a driver buffer the
   GPU then read was never mapped (protection fault, CPG), the graphics pipe stopped, and the system killed and restarted its
   own UI while the title waited 30 s for its GPU-hang watch. Run C: 300 MiB free in 290 pieces, the largest 14 MiB, images
   and pipelines not made, the game's loader wrote through a null pointer. So:
   - a parachute: HOS_PS5_PARACHUTE_MB (128) of direct memory taken at the start and never mapped. The first time memory
     runs out (a game page or the renderer's operator new waits) or free memory falls under HOS_PS5_MEM_FLOOR_MB, it goes back
     at once, so the wait ends and the driver has room while the rest of this happens;
   - an emergency below HOS_PS5_MEM_LOW_MB (512) free, or with the parachute out: the renderer lets every texture unused
     for a few frames go (gpu/vk/vk_texture.cpp, hos_ps5_mem_emergency);
   - the floor: still under HOS_PS5_MEM_FLOOR_MB (192) free 2 s after the parachute went, or under 64 MiB at any look,
     the caches the renderer can save are saved and the title leaves through the shell (exit 3): a title-only end, the GPU
     never left waiting on memory that is not there. HOS_PS5_MEM_GUARD=0: off.
   Looked at 5 times a second (~300 ranges walked, well under a millisecond).
   (after Longshot Oberon's GUARD2: a title that closed while an area loaded, with its parachute still aboard)
   - under 64 MiB counts with what the parachute gave back: the number was read before it went, and the title left at the very
     look that could have saved it;
   - the 2 s under the floor count from the last time memory came back in earnest (32 MiB above the lowest), 6 s in all at most:
     the renderer lets textures go at its next frame, and an area's first frame can take a second;
   - between the looks what is counted (hos_ps5_direct_room) is asked every 50 ms, and the look is at once when that is under
     the emergency's mark;
   - its thread goes before the game's while memory is short, and only then. HOS_PS5_GUARD2=0: as before */
static int64_t parachute_at = -1;
static uint64_t parachute_bytes;
static volatile int mem_emergency, mem_trouble;
static volatile uint64_t mem_trouble_seq;   /* (one more each time memory ran out: mem_guard) */
int hos_ps5_mem_emergency(void) { return __atomic_load_n(&mem_emergency, __ATOMIC_RELAXED); }
void (*hos_ps5_before_exit)(void);   /* (the renderer's cache saving: gpu/vk/vk_main.cpp) */
void hos_ps5_reclaim_ask(void);
static void swap_trim_kept(void);
static uint64_t env_mb(const char *name, uint64_t dflt) {
    const char *e = getenv(name);
    return (uint64_t)(e && *e ? strtoull(e, NULL, 10) : dflt) << 20;
}
static void parachute_take(void) {
    if (parachute_at >= 0 || !parachute_bytes) return;
    int64_t at = 0;
    if (sceKernelAllocateDirectMemory(0, sceKernelGetDirectMemorySize(), parachute_bytes, UNIT, DIRECT_TYPE, &at) == 0) {
        own_took(parachute_bytes);
        __atomic_store_n(&parachute_at, at, __ATOMIC_RELEASE);
    }
}
static int parachute_drop(const char *why) {
    const int64_t at = __atomic_exchange_n(&parachute_at, -1, __ATOMIC_ACQ_REL);
    if (at < 0) return 0;
    sceKernelReleaseDirectMemory(at, parachute_bytes);
    own_gave(parachute_bytes);
    hos_ps5_klog_now("[ps5] memory guard: %s: the %llu MiB parachute given back", why, (unsigned long long)(parachute_bytes >> 20));
    return 1;
}
/* (commit_units_wait and the renderer's operator new: memory ran out just now) */
void hos_ps5_mem_ran_out(void) {
    __atomic_fetch_add(&mem_trouble_seq, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&mem_trouble, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&mem_emergency, 1, __ATOMIC_RELEASE);
    parachute_drop("memory ran out");
}
/* The guard's exit. klog_6 (Hyrule Field): the guard said "closes now", then the game went on playing for ~80 s while the save
   (hos_ps5_before_exit) waited for memory that was not there (operator new waits, ps5_new_waits; a play file's builders
   waiting the same way), the renderer allocating all the while, and when the exit came at last the Presentation Thread was
   still in the driver and took a fatal SIGSYS on the way out: a crash report instead of a close. Now:
   - hos_ps5_exiting() turns on first: the renderer stops at its next present (gpu/vk/vk_replay.cpp present_image) and stays
     there, and operator new no longer waits: the save's thread is answered at once (a bad_alloc its try catches), every
     other thread that asks for memory stays where it is (gpu/vk/vk_main.cpp ps5_new_waits);
   - the save runs on a thread of its own, and the exit waits for it HOS_PS5_EXIT_SAVE_SEC (10) s at most. */
static volatile int ps5_exiting, exit_saved;
static pthread_t exit_saver_thread;
static volatile int exit_saver_set;
int hos_ps5_exiting(void) { return __atomic_load_n(&ps5_exiting, __ATOMIC_ACQUIRE); }
int hos_ps5_is_exit_saver(void) {
    return __atomic_load_n(&exit_saver_set, __ATOMIC_ACQUIRE) && pthread_equal(pthread_self(), exit_saver_thread);
}
static void exit_saver_mark(void) {
    exit_saver_thread = pthread_self();
    __atomic_store_n(&exit_saver_set, 1, __ATOMIC_RELEASE);
}
static void *exit_saver(void *unused) {
    (void)unused;
    exit_saver_mark();
    if (hos_ps5_before_exit) hos_ps5_before_exit();
    __atomic_store_n(&exit_saved, 1, __ATOMIC_RELEASE);
    return NULL;
}
static void mem_floor_exit(uint64_t room, uint64_t largest, const char *why) {
    static int once;
    if (__atomic_exchange_n(&once, 1, __ATOMIC_ACQ_REL)) return;
    hos_ps5_klog_now("[ps5] memory guard: %llu MiB free (largest piece %llu MiB), %s: the title closes now, before the console's "
                     "memory runs out (guest pages %llu MiB)", (unsigned long long)(room >> 20),
                     (unsigned long long)(largest >> 20), why, (unsigned long long)(committed_bytes >> 20));
    __atomic_store_n(&ps5_exiting, 1, __ATOMIC_RELEASE);
    const double t0 = now_ms();
    if (hos_ps5_before_exit) {
        const char *e = getenv("HOS_PS5_EXIT_SAVE_SEC");
        const double limit = (e && *e ? atof(e) : 10.0) * 1000.0;
        pthread_t t;
        if (pthread_create(&t, NULL, exit_saver, NULL) == 0) {
            pthread_detach(t);
            while (!__atomic_load_n(&exit_saved, __ATOMIC_ACQUIRE) && now_ms() - t0 < limit) sceKernelUsleep(20000);
        } else {   /* (no thread to be had: the save here, unbounded, as before) */
            exit_saver_mark();
            hos_ps5_before_exit();
            exit_saved = 1;
        }
        hos_ps5_klog_now(__atomic_load_n(&exit_saved, __ATOMIC_ACQUIRE)
                             ? "[ps5] memory guard: the caches saved in %.0f ms; closing"
                             : "[ps5] memory guard: the caches' save not done after %.0f ms: closing without the rest of it",
                         now_ms() - t0);
    }
    hos_ps5_exit(3);
}
static void *mem_guard(void *unused) {
    (void)unused;
    const uint64_t low = env_mb("HOS_PS5_MEM_LOW_MB", 512), floor_b = env_mb("HOS_PS5_MEM_FLOOR_MB", 192);
    const char *g2 = getenv("HOS_PS5_GUARD2"), *rw = getenv("HOS_PS5_ROOM_WALK");
    const int guard2 = !(g2 && *g2 == '0');
    extern int32_t scePthreadGetprio(pthread_t thread, int32_t *prio) __attribute__((weak));
    extern int32_t scePthreadSetprio(pthread_t thread, int32_t prio) __attribute__((weak));
    int32_t scePthreadSetaffinity(pthread_t thread, uint64_t mask);
    int32_t prio_was = 0;
    const int prio_ok = guard2 && scePthreadGetprio && scePthreadSetprio && scePthreadGetprio(pthread_self(), &prio_was) == 0;
    int first = 0;
    if (!(rw && *rw == '0')) {   /* (the walks are this thread's: off the last two cores, the render thread's and the recorder's) */
        scePthreadSetaffinity(pthread_self(), 0x10ff);
        (void)room_look(NULL);
        guard_walks = 1;
    }
    /* (after Longshot Oberon's MG_CLEAR) A failed allocation's emergency ended only with the parachute taken back: 10 s with
       1,152 MiB free. A long session stays between the low mark and that, so the emergency never ended and the renderer let
       hundreds of textures go every few seconds, to load them again. It ends now once HOS_PS5_TROUBLE_CLEAR_MB (768, at least a
       quarter above the low mark) have been free for 3 s with no new failure; the parachute's own rule stays. 0: as before */
    const uint64_t clear_mb = env_mb("HOS_PS5_TROUBLE_CLEAR_MB", 768);
    const uint64_t clear_b = !clear_mb ? 0 : clear_mb > low / 4 * 5 ? clear_mb : low / 4 * 5;
    double under_since = 0, under_first = 0, roomy_since = 0, last_log = 0, clear_since = 0;
    uint64_t clear_seq = 0, under_low = 0;
    int was_emergency = 0;
    for (;;) {
        if (!guard2) sceKernelUsleep(200000);
        else
            for (int k = 0; k < 4; k++) {
                sceKernelUsleep(50000);
                const uint64_t left = hos_ps5_direct_room();   /* (counted, not walked: the look itself says) */
                const int up = left < low + (256ULL << 20) ? 1 : left > low + (384ULL << 20) ? 0 : first;
                if (prio_ok && up != first)
                    first = up, scePthreadSetprio(pthread_self(), !up ? prio_was : prio_was - 96 > 256 ? prio_was - 96 : 256);
                if (left < low) break;
            }
        const double t = now_ms();
        uint64_t largest = 0, room = room_look(&largest);
        const int out = __atomic_load_n(&parachute_at, __ATOMIC_ACQUIRE) < 0 && parachute_bytes;
        if (room < floor_b && parachute_drop("free memory under the floor") && guard2) {
            const uint64_t before = room;
            room = room_look(&largest);
            hos_ps5_klog_now("[ps5] memory guard: %llu MiB free, %llu with the parachute's", (unsigned long long)(before >> 20),
                             (unsigned long long)(room >> 20));
        }
        const uint64_t seq = __atomic_load_n(&mem_trouble_seq, __ATOMIC_ACQUIRE);
        if (!clear_b || room < clear_b || !__atomic_load_n(&mem_trouble, __ATOMIC_ACQUIRE)) clear_since = 0;
        else if (!clear_since || seq != clear_seq) clear_since = t, clear_seq = seq;
        else if (t - clear_since >= 3000) {
            __atomic_store_n(&mem_trouble, 0, __ATOMIC_RELEASE);
            /* (one that failed between the two: its trouble stands) */
            if (__atomic_load_n(&mem_trouble_seq, __ATOMIC_ACQUIRE) != seq) __atomic_store_n(&mem_trouble, 1, __ATOMIC_RELEASE);
            else hos_ps5_klog_now("[ps5] memory guard: %llu MiB free for 3 s and nothing failed since: the trouble is over",
                                  (unsigned long long)(room >> 20));
            clear_since = 0;
        }
        /* the emergency: on below the low mark or with the parachute out; off again a quarter above it */
        const int em = room < low || __atomic_load_n(&mem_trouble, __ATOMIC_ACQUIRE) ? 1 : room > low / 4 * 5 ? 0 : was_emergency;
        __atomic_store_n(&mem_emergency, em, __ATOMIC_RELEASE);
        if (em && !was_emergency) {
            void nup_romfs_release(void);
            swap_trim_kept();      /* (the decommitted units kept for the game, before any texture) */
            hos_ps5_reclaim_ask();
            nup_romfs_release();   /* (the unpacked game files kept for reuse: host/ps5/nup_romfs.c) */
#ifdef PS5_HEAP_TRIM
            ps5_heap_trim();       /* (the heap's free segments back now, not at its next 10 s trim) */
#endif
        }
        if (em != was_emergency || (em && t - last_log > 10000)) {
            hos_ps5_klog_now("[ps5] memory guard: %llu MiB free (largest piece %llu MiB): %s", (unsigned long long)(room >> 20),
                             (unsigned long long)(largest >> 20), em ? "emergency, the renderer lets go of what it can" : "out of the emergency");
            last_log = t;
        }
        was_emergency = em;
        if (room < (64ULL << 20)) mem_floor_exit(room, largest, "under 64 MiB");
        if (room < floor_b && (out || !parachute_bytes)) {
            if (!under_since) under_since = under_first = t, under_low = room;
            if (room < under_low) under_low = room;
            if (guard2 && room > under_low + (32ULL << 20) && t - under_first < 6000) under_since = t, under_low = room;   /* (it comes back) */
            if (t - under_since > 2000) mem_floor_exit(room, largest, "under the floor for 2 s with the parachute out");
        } else under_since = 0;
        /* memory came back: the parachute again, after 10 s with a GiB free */
        if (out && room > (1024ULL << 20) + parachute_bytes) {
            if (!roomy_since) roomy_since = t;
            else if (t - roomy_since > 10000) {
                parachute_take();
                /* (the trouble over either way: klog_12 had 2.4 GB free in pieces too small for the parachute's 128 MiB, and the
                   emergency, which lasted until it was taken back, never ended: textures let go and made again, for minutes) */
                __atomic_store_n(&mem_trouble, 0, __ATOMIC_RELEASE);
                hos_ps5_klog_now(__atomic_load_n(&parachute_at, __ATOMIC_ACQUIRE) >= 0
                                     ? "[ps5] memory guard: %llu MiB free again: the parachute taken back"
                                     : "[ps5] memory guard: %llu MiB free again, in no piece large enough for the parachute: going on without it",
                                 (unsigned long long)(room >> 20));
                roomy_since = 0;
            }
        } else roomy_since = 0;
    }
    return NULL;
}
void hos_ps5_mem_guard_start(void) {
    const char *e = getenv("HOS_PS5_MEM_GUARD");
    if (e && *e == '0') return;
    parachute_bytes = env_mb("HOS_PS5_PARACHUTE_MB", 128);
    parachute_take();
    hos_ps5_klog_now("[ps5] memory guard: on (parachute %llu MiB %s, emergency under %llu MiB free, floor %llu MiB)",
                     (unsigned long long)(parachute_bytes >> 20), parachute_at >= 0 ? "taken" : "not taken",
                     (unsigned long long)(env_mb("HOS_PS5_MEM_LOW_MB", 512) >> 20),
                     (unsigned long long)(env_mb("HOS_PS5_MEM_FLOOR_MB", 192) >> 20));
    pthread_t t;
    if (pthread_create(&t, NULL, mem_guard, NULL) == 0) pthread_detach(t);
}

/* ---- (base PS5) The zero reclaim: guest units that hold nothing but zeros go back to the pool ----
   Run B's scan: 915 MiB of the 7.2 GB of guest pages in Kokiri Forest held only zeros. 490 MiB of them were backed for an
   import or a file read before the game touched them: those (unit_pinned, while the import or the read lasts) are
   never touched here, as the GPU or the kernel may write them without a fault. The rest, units the game wrote and cleared or
   touched only to read, go when two looks HOS_PS5_ZERO_RECLAIM_SEC (20) apart both find them zero: under the window's lock
   the unit is made read-only, read again (a write that came before is seen; one after faults and waits in
   hos_ps5_reclaim_wait), and unmapped and reserved again when still zero, its memory kept for the next commits as a decommit's
   is; a later touch backs a fresh zeroed unit (commit_on_touch). HOS_PS5_ZERO_RECLAIM=0: off. The memory guard's emergency
   asks for a pass at once. */
#define RECLAIM_RECENT 1024   /* (it was 64: the cold store notes up to 64 at once, a chunk's) */
static volatile uintptr_t reclaim_now_at, reclaim_recent[RECLAIM_RECENT];   /* (the units it last made read-only, a ring) */
static volatile unsigned reclaim_recent_n;
static void reclaim_note(uintptr_t at) {
    __atomic_store_n(&reclaim_recent[__atomic_fetch_add(&reclaim_recent_n, 1, __ATOMIC_ACQ_REL) % RECLAIM_RECENT], at, __ATOMIC_RELEASE);
}
static volatile int reclaim_asked;
int hos_ps5_reclaim_wait(uintptr_t a) {
    const uintptr_t r = __atomic_load_n(&reclaim_now_at, __ATOMIC_ACQUIRE);
    if (r && a >= r && a < r + UNIT) {
        while (__atomic_load_n(&reclaim_now_at, __ATOMIC_ACQUIRE) == r) sceKernelUsleep(50);
        return 1;
    }
    /* (made read-only and given its write back a moment ago, so still committed: retried. Given back to the pool instead, the
       unit is reserved and the usual first-touch commit takes the fault) */
    const uintptr_t mine = a & ~(uintptr_t)(UNIT - 1);
    for (int i = 0; i < RECLAIM_RECENT; i++)
        if (__atomic_load_n(&reclaim_recent[i], __ATOMIC_ACQUIRE) == mine) return hos_ps5_unit_backed(a);
    return 0;
}
static int unit_all_zero(const void *at) {
    const uint64_t *p = at;
    if (p[0] | p[UNIT / 8 - 1] | p[UNIT / 16]) return 0;
    for (size_t i = 0; i < UNIT / 8; i += 4)
        if (p[i] | p[i + 1] | p[i + 2] | p[i + 3]) return 0;
    return 1;
}
static uint8_t *zero_seen;
static uint64_t reclaim_pass(uint64_t *looked) {
    uint64_t freed = 0;
    *looked = 0;
    for (uint64_t u = 0; u < GUEST_UNITS; u += 256) {
        pthread_mutex_lock(&window_lock);
        for (uint64_t k = u; k < u + 256 && k < GUEST_UNITS; k++) {
            if (unit_state[k] != U_COMMITTED || unit_pinned[k]) { zero_seen[k] = 0; continue; }
            void *at = (void *)(HOS_PS5_GUEST_LO + k * UNIT), *start = NULL, *end = NULL;
            uint32_t prot = 0;
            if (sceKernelQueryMemoryProtection(at, &start, &end, &prot) != 0 || (prot & 3) != 3 ||
                (uintptr_t)end < (uintptr_t)at + UNIT || (uintptr_t)start > (uintptr_t)at) { zero_seen[k] = 0; continue; }
            (*looked)++;
            if (!unit_all_zero(at)) { zero_seen[k] = 0; continue; }
            if (!zero_seen[k]) { zero_seen[k] = 1; continue; }   /* (zero at two looks, not one) */
            if (free_count + 1 > free_cap) {
                size_t cap = free_cap ? free_cap * 2 : 65536;
                int64_t *grown = realloc(free_units, cap * sizeof *grown);
                if (!grown) break;
                free_units = grown, free_cap = cap;
            }
            __atomic_store_n(&reclaim_now_at, (uintptr_t)at, __ATOMIC_RELEASE);
            if (sceKernelMprotect(at, UNIT, PS5_KERNEL_PROT_CPU_READ | GPU_RW) != 0) {
                __atomic_store_n(&reclaim_now_at, 0, __ATOMIC_RELEASE);
                continue;
            }
            if (!unit_all_zero(at)) {   /* (written before it was made read-only: kept) */
                sceKernelMprotect(at, UNIT, (int)prot);
                reclaim_note((uintptr_t)at);
                __atomic_store_n(&reclaim_now_at, 0, __ATOMIC_RELEASE);
                zero_seen[k] = 0;
                continue;
            }
            __atomic_store_n(&unit_state[k], U_RESERVED, __ATOMIC_RELEASE);
            void *place = at;
            if (sceKernelMunmap(place, UNIT) != 0 || sceKernelReserveVirtualRange(&place, UNIT, PS5_KERNEL_MAP_FIXED, UNIT) != 0 ||
                place != at) {
                hos_ps5_klog_now("[ps5] zero reclaim: %#llx could not be reserved again", (unsigned long long)(uintptr_t)at);
            } else {
                free_units[free_count++] = unit_phys[k];
                committed_bytes -= UNIT;
                freed += UNIT;
            }
            zero_seen[k] = 0;
            reclaim_note((uintptr_t)at);
            __atomic_store_n(&reclaim_now_at, 0, __ATOMIC_RELEASE);
        }
        pthread_mutex_unlock(&window_lock);
        if (__atomic_load_n(&reclaim_asked, __ATOMIC_ACQUIRE) == 0) sceKernelUsleep(200);   /* (others get the lock between chunks) */
    }
    return freed;
}
void hos_ps5_reclaim_ask(void) { __atomic_store_n(&reclaim_asked, 1, __ATOMIC_RELEASE); }
static void *zero_reclaim(void *unused) {
    (void)unused;
    const char *e = getenv("HOS_PS5_ZERO_RECLAIM_SEC");
    const int every = e && atoi(e) > 0 ? atoi(e) : 20;
    /* (after Longshot Oberon's ZBACK1) A pass reads every unit the game wrote, over 3 GB: more than a second of a core and of the
       memory's bandwidth each 20 s, mostly for nothing once an area is loaded. After three passes in a row with under 4 MiB found
       the wait doubles, up to HOS_PS5_ZERO_RECLAIM_MAX_SEC (160; 20: every 20 s, as before), and it is 20 s again once a pass found
       that much, the memory guard asked, or what the game holds changed by 64 MiB (an area's load) */
    const char *em = getenv("HOS_PS5_ZERO_RECLAIM_MAX_SEC");
    const int most = em && atoi(em) > 0 ? atoi(em) : 160;
    int wait = every, poor = 0;
    uint64_t total = 0, had = 0;
    for (;;) {
        for (int i = 0; i < wait * 10 && !__atomic_load_n(&reclaim_asked, __ATOMIC_ACQUIRE); i++) {
            sceKernelUsleep(100000);
            if (i % 20 == 0) unpin_due();
            if (i < every * 10) continue;
            const uint64_t now = __atomic_load_n(&committed_bytes, __ATOMIC_RELAXED);
            if ((now > had ? now - had : had - now) >= (64ULL << 20)) { wait = every, poor = 0; break; }
        }
        const int asked = __atomic_exchange_n(&reclaim_asked, 0, __ATOMIC_ACQ_REL);
        if (!window_reserved || !unit_pinned) continue;
        const double t0 = now_ms();
        uint64_t looked = 0;
        const uint64_t freed = reclaim_pass(&looked);
        total += freed;
        had = __atomic_load_n(&committed_bytes, __ATOMIC_RELAXED);
        if (freed >= (4ULL << 20) || asked) wait = every, poor = 0;
        else if (++poor >= 3 && wait < most) wait = wait * 2 < most ? wait * 2 : most;
        if (freed || asked)
            hos_ps5_klog_now("[ps5] zero reclaim: %llu MiB given back of %llu MiB looked at in %.0f ms%s (%llu MiB in all)",
                             (unsigned long long)(freed >> 20), (unsigned long long)(looked * UNIT >> 20), now_ms() - t0,
                             asked ? ", asked by the memory guard" : "", (unsigned long long)(total >> 20));
    }
    return NULL;
}
void hos_ps5_zero_reclaim_start(void) {
    const char *e = getenv("HOS_PS5_ZERO_RECLAIM");
    if (e && *e == '0') return;
    zero_seen = calloc(GUEST_UNITS, 1);
    if (!zero_seen) return;
    pthread_t t;
    if (pthread_create(&t, NULL, zero_reclaim, NULL) == 0) pthread_detach(t);
    hos_ps5_klog_now("[ps5] zero reclaim: on (every %s s; HOS_PS5_ZERO_RECLAIM=0: off)",
                     getenv("HOS_PS5_ZERO_RECLAIM_SEC") ? getenv("HOS_PS5_ZERO_RECLAIM_SEC") : "20");
}

/* ---- (base PS5) The cold meter: how much of the game's memory goes untouched for minutes ----
   Castle Town and Hyrule Field want more game memory than the base console has; moving what the game has not touched in
   minutes to the SSD would only help if enough of it is that cold. Measured on a sample: every 10 s up to 256 more committed
   units the game uses as it likes (not unit_pinned: no GPU import or file buffer; read and write, as the reclaim's) are made
   inaccessible. The first touch of one faults; hos_ps5_cold_touch (the signal handler, host/posix/win32_posix.c) gives it its
   access back and notes it. Every 60 s: of the samples watched for 1, 5 and 10 minutes, the share still untouched, and that
   share of the units the game holds as megabytes. A fault and an mprotect a sample, about 25 a second: nothing to notice.
   HOS_PS5_COLD=0: off. */
#define COLD_MAX 8192
static struct { uint32_t unit; float since; } cold_sample[COLD_MAX];
static int cold_n;
/* (after Longshot Oberon's COLDRUN1) A watched unit's first touch is a signal and an mprotect, some 35 us, for each 64 KiB, and
   the texture files a camera turn reads again are just what the cold store watches: 40 MB of them is 640 of those. So:
   - hos_ps5_cold_open: a reader that knows its range (a texture's upload, an import) gets it all back first, one mprotect for
     each stretch, and what of it was written out is read back in stretches too;
   - a fault that follows on from the one before it (a copy, read from the low end up) opens 2, 4, 8, then 16 units at a time.
   Anything else is still given back a unit at a time. A unit not itself touched is taken only when watch_since says its watching
   is complete (swap_watch sets the mark, makes the unit inaccessible, then notes the time): taken between the two it would be
   left inaccessible with no mark. HOS_PS5_COLD_RUN=0: one unit a fault, as before.
   A unit's mark is 3 from its claim until its access is back. It went from 1 to 0 at the claim: a file call or an import took it
   for open and the kernel failed on it, and a thread stopped just before its mprotect gave write access to whatever the unit
   was by then, given back and used anew, or being moved: a write that no copy has */
static int cold_run = 1;
static uint64_t cold_faults, cold_opened;
static struct { uint64_t next1; uint32_t len; } cold_seq[16];   /* (next1: the unit a run would go on with, + 1) */
static uint32_t cold_seq_at;
static int cold_claim(uint64_t u) {
    uint8_t one = 1;
    if (u >= GUEST_UNITS || __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) != 1 || !__atomic_load_n(&watch_since[u], __ATOMIC_ACQUIRE))
        return 0;
    return __atomic_compare_exchange_n(&cold_watch[u], &one, 3, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
}
static void cold_access(uint64_t u, uint64_t n) {   /* (claimed units, marked 3: their access back, then the mark away) */
    const int rw = PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW;
    if (sceKernelMprotect((void *)(HOS_PS5_GUEST_LO + u * UNIT), n * UNIT, rw) != 0)
        for (uint64_t k = 0; k < n; k++)
            sceKernelMprotect((void *)(HOS_PS5_GUEST_LO + (u + k) * UNIT), UNIT, rw);
    for (uint64_t k = 0; k < n; k++) __atomic_store_n(&cold_watch[u + k], 0, __ATOMIC_RELEASE);
}
void hos_ps5_cold_open(const void *at, size_t size) {
    const uintptr_t a = (uintptr_t)at;
    if (!cold_run || !cold_watch || !watch_since || !size || !in_window(a, a + size)) return;
    const uint64_t end = (a + size - HOS_PS5_GUEST_LO + UNIT - 1) / UNIT;
    for (uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT; u < end; u++) {
        if (!cold_claim(u)) continue;
        uint64_t n = 1;
        while (u + n < end && cold_claim(u + n)) n++;
        cold_access(u, n);
        __atomic_fetch_add(&cold_opened, n, __ATOMIC_RELAXED);
        u += n;   /* (the one after the stretch was looked at) */
    }
    /* (and what of it was written out, read back in stretches, the window's lock let go between them) */
    if (!swap_slot || !pin_count) return;
    for (uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT; u < end;) {
        if (!__atomic_load_n(&swap_slot[u], __ATOMIC_ACQUIRE)) { u++; continue; }
        uint64_t n = 1;
        while (u + n < end && n < 32 && __atomic_load_n(&swap_slot[u + n], __ATOMIC_ACQUIRE)) n++;
        pthread_mutex_lock(&window_lock);
        commit_units_wait(HOS_PS5_GUEST_LO + u * UNIT, HOS_PS5_GUEST_LO + (u + n) * UNIT);
        pthread_mutex_unlock(&window_lock);
        u += n;
    }
}
int hos_ps5_cold_touch(uintptr_t a) {
    if (!cold_watch || !in_window(a, a + 1)) return 0;
    const uint64_t u = (a - HOS_PS5_GUEST_LO) / UNIT;
    for (;;) {
        uint8_t v = __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE);
        if (!v) return 0;
        if (v == 2) {   /* (the cold store is writing it out, read-only meanwhile: a write waits, then is tried again: the unit
                           is either back as it was or written out, and then its next touch reads it back) */
            __atomic_fetch_add(&swap_waiters, 1, __ATOMIC_ACQ_REL);
            while (__atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) == 2) sceKernelUsleep(100);
            __atomic_fetch_sub(&swap_waiters, 1, __ATOMIC_ACQ_REL);
            return 1;
        }
        if (v == 3) {   /* (another thread is giving it its access back) */
            while (__atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) == 3) sceKernelUsleep(50);
            return 1;
        }
        if (watch_since && !__atomic_load_n(&watch_since[u], __ATOMIC_ACQUIRE)) {
            sceKernelUsleep(50);   /* (marked, not yet inaccessible (swap_watch): this fault is from before the unit was there, and an
                                      access given back now would be taken away again with no mark left to say so) */
            continue;
        }
        if (__atomic_compare_exchange_n(&cold_watch[u], &v, 3, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) break;
    }
    uint64_t n = 1;
    if (cold_run && watch_since) {
        uint32_t len = 1, slot = 16;
        for (uint32_t i = 0; i < 16; i++) {
            const uint64_t next1 = __atomic_load_n(&cold_seq[i].next1, __ATOMIC_RELAXED);
            if (next1 && u + 1 >= next1 && u + 1 < next1 + 4) {   /* (up to three units between them were open already) */
                const uint32_t had = __atomic_load_n(&cold_seq[i].len, __ATOMIC_RELAXED);
                len = had >= 8 ? 16 : had < 1 ? 2 : had * 2, slot = i;
                break;
            }
        }
        if (slot == 16) slot = __atomic_fetch_add(&cold_seq_at, 1, __ATOMIC_RELAXED) % 16;
        while (n < len && cold_claim(u + n)) n++;
        __atomic_store_n(&cold_seq[slot].len, len, __ATOMIC_RELAXED);
        __atomic_store_n(&cold_seq[slot].next1, u + n + 1, __ATOMIC_RELAXED);
        __atomic_fetch_add(&cold_faults, 1, __ATOMIC_RELAXED);
        __atomic_fetch_add(&cold_opened, n, __ATOMIC_RELAXED);
    }
    cold_access(u, n);
    return 1;
}
static void *cold_meter(void *unused) {
    (void)unused;
    uint64_t cursor = 0;
    double next_report = now_ms() + 60000;
    for (;;) {
        sceKernelUsleep(10000000);
        if (!window_reserved || !unit_pinned) continue;
        const float t = (float)(now_ms() / 1000.0);
        /* new samples: the next 256 eligible units after the cursor, while there is room */
        int added = 0;
        pthread_mutex_lock(&window_lock);
        for (uint64_t looked = 0; looked < GUEST_UNITS && added < 256 && cold_n < COLD_MAX; looked++) {
            const uint64_t u = cursor;
            cursor = (cursor + 97) % GUEST_UNITS;   /* (a stride, so the sample spreads over the game's memory) */
            if (unit_state[u] != U_COMMITTED || unit_pinned[u] || cold_watch[u]) continue;
            void *at = (void *)(HOS_PS5_GUEST_LO + u * UNIT), *start = NULL, *end = NULL;
            uint32_t prot = 0;
            if (sceKernelQueryMemoryProtection(at, &start, &end, &prot) != 0 || (prot & 3) != 3 ||
                (uintptr_t)start > (uintptr_t)at || (uintptr_t)end < (uintptr_t)at + UNIT)
                continue;
            __atomic_store_n(&cold_watch[u], 1, __ATOMIC_RELEASE);
            if (sceKernelMprotect(at, UNIT, GPU_RW) != 0) { __atomic_store_n(&cold_watch[u], 0, __ATOMIC_RELEASE); continue; }
            cold_sample[cold_n].unit = (uint32_t)u, cold_sample[cold_n].since = t, cold_n++, added++;
        }
        pthread_mutex_unlock(&window_lock);
        if (now_ms() < next_report) continue;
        next_report = now_ms() + 60000;
        /* the report, and the samples done with dropped: touched ones, ones the game gave back, and ones watched 15 minutes */
        int old[3] = {0, 0, 0}, cold[3] = {0, 0, 0};
        static const float ages[3] = {60, 300, 600};
        pthread_mutex_lock(&window_lock);
        int k = 0;
        for (int i = 0; i < cold_n; i++) {
            const uint32_t u = cold_sample[i].unit;
            const int watched = __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE);
            const float age = t - cold_sample[i].since;
            if (unit_state[u] != U_COMMITTED) { __atomic_store_n(&cold_watch[u], 0, __ATOMIC_RELEASE); continue; }
            for (int a = 0; a < 3; a++)
                if (age >= ages[a]) old[a]++, cold[a] += watched;
            if (!watched) continue;
            if (age >= 900) {   /* (watched long enough: its access back) */
                if (__atomic_exchange_n(&cold_watch[u], 0, __ATOMIC_ACQ_REL))
                    sceKernelMprotect((void *)(HOS_PS5_GUEST_LO + (uint64_t)u * UNIT), UNIT,
                                      PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW);
                continue;
            }
            cold_sample[k++] = cold_sample[i];
        }
        cold_n = k;
        uint64_t eligible = 0;
        for (uint64_t u = 0; u < GUEST_UNITS; u++) eligible += unit_state[u] == U_COMMITTED && !unit_pinned[u];
        pthread_mutex_unlock(&window_lock);
        const uint64_t mb = eligible * UNIT >> 20;
        char line[256];
        int n = snprintf(line, sizeof line, "[ps5] cold memory: of %llu MiB the game holds itself (no GPU or file buffers),",
                         (unsigned long long)mb);
        for (int a = 0; a < 3; a++)
            n += snprintf(line + n, sizeof line - n, " untouched %d min: %s", (int)(ages[a] / 60),
                          old[a] ? "" : "n/a");
        hos_ps5_klog_now("%s", line);
        for (int a = 0; a < 3; a++)
            if (old[a])
                hos_ps5_klog_now("[ps5] cold memory:   untouched for %d min: %d of %d sampled units, %.0f%%, about %llu MiB",
                                 (int)(ages[a] / 60), cold[a], old[a], 100.0 * cold[a] / old[a],
                                 (unsigned long long)(mb * (uint64_t)cold[a] / (uint64_t)old[a]));
    }
    return NULL;
}
void hos_ps5_cold_meter_start(void) {
    const char *e = getenv("HOS_PS5_COLD");
    if (e && *e == '0') return;
    const char *store = getenv("HOS_PS5_SWAP");   /* (the cold store watches the units itself: one or the other) */
    if (!(store && *store == '0')) return;
    cold_watch = calloc(GUEST_UNITS, 1);
    if (!cold_watch) return;
    pthread_t t;
    if (pthread_create(&t, NULL, cold_meter, NULL) == 0) pthread_detach(t);
    hos_ps5_klog_now("[ps5] cold memory: measured on a sample, reported every minute (HOS_PS5_COLD=0: off)");
}

/* ---- (base PS5) The cold store: game memory nothing touches for minutes goes to a file on the SSD ----
   HeyListen measured the game's memory on this very build (docs/native-engine/memory-boundary.md, sections 7, 8 and 10): of
   the ~3.6 GB in heaps outside the GPU pools 94% went untouched for 20 s (1.7 GB of it the texture files the game keeps as
   loaded, the Tex folder's .bntx files, after their texels went to the GPU's pool), and the game's code touched under 1 MB of its 3.35 GB of
   CPU-cached GPU pools in 35 s. On PC those pages leave the working set for the page file; the console has no page file, so
   this is one for the game's memory:
   - watch: units that are committed, not pinned (never a GPU import's or a kernel buffer's: hos_ps5_commit_now pins them) and
     read-write are made inaccessible to the CPU (the GPU bits kept), a run at a time, up to HOS_PS5_SWAP_RATE_MB (128) a
     second. A touch gives the unit back at once (hos_ps5_cold_touch, from the signal handler) and that unit is left alone a
     while, longer each time it comes back (30 s, 60, ... 8 minutes);
   - write out: a unit untouched for HOS_PS5_SWAP_AGE (180) s, while free memory is near HOS_PS5_SWAP_WANT_MB (1024), is made
     read-only (2: a write waits in hos_ps5_cold_touch), copied with up to 63 others and written to the file in pieces of
     512 KiB (<data>/cache/hyrule_swap.bin, 4 MiB extents), then unmapped, reserved again and its direct memory given back to the
     system (else kept for the next commits). Its slot is noted (swap_slot);
   - read back: any commit of such a unit (the game's touch through commit_on_touch, a file read's or an import's
     hos_ps5_commit_now, VirtualAlloc) maps memory at a scratch address, reads the slot into it, and only then maps it at the
     unit, so no thread ever sees it half-read (swap_restore);
   - a unit the game gives back (hos_ps5_decommit) forgets its slot: it reads as zero again, as before.
   The file is at most HOS_PS5_SWAP_MB (2048: half the title's data folder, sce_sys/param.json downloadDataSize). HOS_PS5_SWAP=0: off (the cold meter, HOS_PS5_COLD, measures instead). */
#include <fcntl.h>
#include <sys/stat.h>
/* (klog_11: 8 MB writes, up to 16 a second, kept the SSD busy while the game read units back: 43 commits over 200 ms, up to
   6.7 s, all a unit's read-back under the window's lock behind a write. Now chunks of 4 MiB, given up between two pieces
   for a thread that waits. At most in a round of cold_store, which is a second's sleep and the writing:
     free memory from the aim (HOS_PS5_SWAP_WANT_MB) + 768 MiB down to the aim + 256 MiB   2 chunks,   8 MiB
     from there down to the textures' reserve (HOS_PS5_TEX_RESERVE_MB)                     4 chunks,  16 MiB
     under the reserve                                                                    16 chunks,  64 MiB
     in the guard's emergency                                                             32 chunks, 128 MiB: klog_11's rate again
     for 3 s after a read-back, except in the emergency                   1 chunk under the aim, none above it) */
#define EXT_UNITS 64u   /* (klog_12: a chunk of direct memory is given back whole, CHUNK_UNITS = EXT_UNITS: 4 MiB) */
static int swap_on, swap_fd = -1;
static uint8_t *swap_back;                 /* (times a watched unit came back, for its rest) */
static uint16_t *ext_refs;                 /* (units an extent holds) */
static uint32_t *ext_free, ext_free_n, ext_next, ext_max;
/* The saves are in the same folder as the swap file, the title's own (data_dir.c), and nothing says how much is free there: the
   SDK's statvfs always answers 16 GiB. So a file of HOS_PS5_SAVE_ROOM_MB (64) keeps that much from the swap file. A write that finds
   the folder full removes it and lets the swap file grow no more: the saves have that room until the next start, which empties the
   swap file and keeps the room again */
static char save_room[MAX_PATH];
static int swap_full;
static uint32_t ext_lost;   /* (places in the file the folder had no room for: not used again) */
static void *swap_scratch;
static uint64_t swap_out_n, swap_in_n, swap_release_failed, swap_read_failed, swap_watch_n, swap_backs, swap_released;
static double swap_in_ms, swap_in_worst;
static pthread_mutex_t ext_lock = PTHREAD_MUTEX_INITIALIZER;

static void ext_put(uint32_t e) {   /* (ext_lock held) */
    if (--ext_refs[e] == 0) ext_free[ext_free_n++] = e;
}
static void swap_forget(uint64_t u) {
    const uint32_t slot = swap_slot[u] - 1;
    __atomic_store_n(&swap_slot[u], 0, __ATOMIC_RELEASE);
    pthread_mutex_lock(&ext_lock);
    ext_put(slot / EXT_UNITS);
    pthread_mutex_unlock(&ext_lock);
}
/* The scratch address stays reserved all the time: memory is mapped over the reservation and the reservation put back over the
   memory, each in one call, with no moment in between in which another thread's mapping (the driver's) could take the place and
   be mapped over (after Longshot Oberon, where one was) */
static void scratch_reserve(uint32_t units) {
    void *at = swap_scratch;
    if (sceKernelReserveVirtualRange(&at, units * UNIT, PS5_KERNEL_MAP_FIXED, UNIT) != 0 || at != swap_scratch) {
        sceKernelMunmap(swap_scratch, units * UNIT);
        at = swap_scratch;
        sceKernelReserveVirtualRange(&at, units * UNIT, PS5_KERNEL_MAP_FIXED, UNIT);
    }
}
static void swap_keep(int64_t phys);
/* (after Longshot Oberon's SWAPRUN1) Read back in runs. One 64 KiB unit at a time cost half a millisecond each under the
   window's lock, 8 ms a MiB, on the game's thread or the upload that wanted it. Now as many as lie one after another in the
   file go in one read, up to 2 MiB (a chunk is written in address order for that): a first touch takes 4, and where touches go
   on from one another 8, 16, 32. HOS_PS5_PIN_COUNT=0: one at a time, as before */
#define SCRATCH_UNITS 32u
static struct { uint64_t next; uint32_t len; } swap_seq[8];   /* (window_lock held) */
static uint32_t swap_seq_at, swap_seq_last;
static uint32_t swap_ahead(uint64_t u) {
    if (!pin_count) return 1;
    uint32_t len = 4, slot = 8;
    for (uint32_t i = 0; i < 8; i++)
        if (swap_seq[i].next && u >= swap_seq[i].next && u < swap_seq[i].next + 4) {
            len = swap_seq[i].len * 2 > SCRATCH_UNITS ? SCRATCH_UNITS : swap_seq[i].len * 2, slot = i;
            break;
        }
    if (slot == 8) slot = swap_seq_at++ % 8;
    swap_seq[slot].len = len, swap_seq[slot].next = u + 1, swap_seq_last = slot;
    return len;
}
static void swap_ahead_got(uint64_t next) { swap_seq[swap_seq_last].next = next; }
static uint64_t swap_in_calls;
/* A sum of each unit in the file, taken from what was written and compared with what is read back (some microseconds a unit beside
   half a millisecond for the read): a slot mixed up or a write that never reached the drive would otherwise change the game's
   memory without a sign. HOS_PS5_SWAP_CHECK=0: not compared */
static uint64_t *slot_sum;
static uint64_t unit_sum(const void *at) {
    const uint64_t *p = at, m = 0x9e3779b97f4a7c15ULL;
    uint64_t a = 1, b = 2, c = 3, d = 4;
    for (size_t i = 0; i < UNIT / 8; i += 4) {
        a = (a ^ p[i]) * m, b = (b ^ p[i + 1]) * m, c = (c ^ p[i + 2]) * m, d = (d ^ p[i + 3]) * m;
        a ^= a >> 32, b ^= b >> 32, c ^= c >> 32, d ^= d >> 32;
    }
    return ((a * m ^ b) * m ^ c) * m ^ d;
}
/* Units from u on (written out, at most `most`) committed with their contents, as many as follow on in the file. How many;
   0: no memory */
static uint32_t swap_restore(uint64_t u, uint64_t most) {
    const uint32_t slot = swap_slot[u] - 1;
    uint32_t n = 1;
    if (most > SCRATCH_UNITS) most = SCRATCH_UNITS;
    if (!pin_count) most = 1;
    while (n < most && u + n < GUEST_UNITS && unit_state[u + n] != U_COMMITTED && swap_slot[u + n] == slot + n + 1) n++;
    const double t0 = now_ms();
    struct { int64_t phys; uint32_t units; } piece[SCRATCH_UNITS];
    uint32_t pieces = 0, have = 0;
    while (have < n) {   /* (their memory, in as few pieces as there are, side by side at the scratch address) */
        uint64_t got = 0;
        int64_t phys;
        if (free_count) {
            uint64_t k = 1;
            while (k < n - have && k < free_count && free_units[free_count - 1 - k] == free_units[free_count - k] - (int64_t)UNIT) k++;
            free_count -= k;
            phys = free_units[free_count], got = k * UNIT;
        } else phys = direct_take((uint64_t)(n - have) * UNIT, &got);
        if (phys < 0) break;
        void *const to = (uint8_t *)swap_scratch + (size_t)have * UNIT;
        void *at = to;
        if (sceKernelMapDirectMemory(&at, got, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE, PS5_KERNEL_MAP_FIXED, phys, UNIT) ||
            at != to) {
            for (uint64_t k = got / UNIT; k-- > 0;) swap_keep(phys + (int64_t)(k * UNIT));
            hos_ps5_klog_now("[ps5] cold store: memory could not be mapped to read %u units back", n);
            break;
        }
        piece[pieces].phys = phys, piece[pieces++].units = (uint32_t)(got / UNIT);
        have += (uint32_t)(got / UNIT);
    }
    if (!have) return 0;
    n = have;
    size_t done = 0;
    uint32_t good = 0;
    for (int tries = 0; tries < 4; tries++) {   /* (a read that failed or came back different: again, then as it is) */
        if (tries) sceKernelUsleep(1000);
        done = 0, good = 0;
        while (done < (size_t)n * UNIT) {
            const ssize_t r = pread(swap_fd, (uint8_t *)swap_scratch + done, (size_t)n * UNIT - done, (off_t)slot * UNIT + (off_t)done);
            if (r < 0 && errno == EINTR) continue;
            if (r <= 0) break;
            done += (size_t)r;
        }
        while (good < n && (size_t)(good + 1) * UNIT <= done &&
               (!slot_sum || unit_sum((uint8_t *)swap_scratch + (size_t)good * UNIT) == slot_sum[slot + good])) good++;
        if (good == n) break;
    }
    if (good < n) {   /* (FATAL: said with HOS_KLOG=0 too) */
        if (done < (size_t)n * UNIT) memset((uint8_t *)swap_scratch + done, 0, (size_t)n * UNIT - done);
        if (swap_read_failed++ < 8)
            hos_ps5_klog_now("[ps5] cold store: FATAL: slots %u+%u NOT read back as written from %u on (%llu bytes read, errno %d): the "
                             "game's memory is wrong there", slot, n, good, (unsigned long long)done, errno);
    }
    scratch_reserve(n);
    uint64_t v = u;
    for (uint32_t i = 0; i < pieces; v += piece[i].units, i++) {
        void *const want = (void *)(HOS_PS5_GUEST_LO + v * UNIT);
        void *at = want;
        if (sceKernelMapDirectMemory(&at, piece[i].units * UNIT, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW,
                                     PS5_KERNEL_MAP_FIXED, piece[i].phys, UNIT) || at != want) {
            hos_ps5_klog_now("[ps5] cold store: unit %#llx could not be mapped back", (unsigned long long)(uintptr_t)want);
            for (uint32_t j = i; j < pieces; j++)   /* (still in the file: their memory kept for the next try) */
                for (uint32_t k = piece[j].units; k-- > 0;) swap_keep(piece[j].phys + (int64_t)(k * UNIT));
            break;
        }
        for (uint32_t k = 0; k < piece[i].units; k++) {
            unit_phys[v + k] = piece[i].phys + (int64_t)(k * UNIT);
            __atomic_store_n(&watch_after[v + k], store_now_s + 60, __ATOMIC_RELAXED);
            __atomic_store_n(&unit_state[v + k], U_COMMITTED, __ATOMIC_RELEASE);
            swap_forget(v + k);   /* (after: hos_ps5_unit_data asks with no lock, and in neither place means zeros) */
        }
        committed_bytes += piece[i].units * UNIT;
    }
    swap_in_n += v - u, swap_in_calls++;
    const double ms = now_ms() - t0;
    swap_in_ms += ms;
    if (ms > swap_in_worst) swap_in_worst = ms;
    return (uint32_t)(v - u);
}

/* one round of watching: up to `budget` units made inaccessible from the cursor on (window_lock held) */
/* (2026-11-23, base PS5) The window's lock is let go now and then while the store watches and sorts: every guest commit
   (commit_on_touch: the game's first touch of a page), every file read's and import's buffer (hos_ps5_commit_now) and every
   decommit takes it, and the store held it for a whole pass: up to HOS_PS5_SWAP_RATE_MB (128 MB, 2,048 units) a second, a
   memory query and an mprotect each, then a sort of every unit by its memory (~10 ms) whenever free memory is under
   HOS_PS5_SWAP_WANT_MB. klog_82's Hyrule Field sat at 2.0-2.3 GB free, under both lines, with nothing written out in the end
   (0 chunks taken): the passes ran every second for nothing, the game's commits and the 0.9 MB file reads waiting behind them
   (the reads took 31-48 ms each). Watching now lets the lock go every 32 units it makes inaccessible (or 4,096 looked at), and
   the sort runs without it: the chosen chunks are checked again under the lock as before (swap_chunk). The longest hold of
   each kind is in the minute's report. HOS_PS5_SWAP_YIELD=0: held throughout, as before */
static int swap_yield_on(void) {
    static int v = -1;
    if (v < 0) { const char *e = getenv("HOS_PS5_SWAP_YIELD"); v = !(e && *e == '0'); }
    return v;
}
static int cmp_u64(const void *a, const void *b) {
    const uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y;
}
static uint64_t swap_zero_n, swap_gave_up;   /* (units of zeros not written; writes given up for a thread that waited) */
static double swap_hold_watch_max, swap_hold_sort_max;   /* (ms: the longest single hold of the window's lock, since the report) */
/* (figures for the minute's report, the store's thread's own; nothing goes by them. Whether its writes and the game's reads of its
   package meet, and how long a chunk keeps the window's lock from the game: prepared (0: its warm units moved, the others copied) and
   given back (1: unmapped and released, or kept)) */
static struct { uint32_t n; double max, all; } swap_hold[2];
static uint64_t swap_wrote;   /* (bytes that went to the file, those of a write given up too) */
static struct { double at; uint64_t bytes, calls, wrote; } second_was;
static struct { uint64_t bytes, calls, wrote; double read_most, wrote_then, wrote_most, read_then; } minute;
static void swap_held(int what, double since) {
    const double ms = now_ms() - since;
    swap_hold[what].n++, swap_hold[what].all += ms;
    if (ms > swap_hold[what].max) swap_hold[what].max = ms;
}
static void store_second(void) {   /* (once a round of the store, which is a second and what it wrote in it: the figures are by the second) */
    void nup_romfs_read_sum(uint64_t *bytes, uint64_t *calls);
    uint64_t bytes, calls;
    nup_romfs_read_sum(&bytes, &calls);
    const double t = now_ms(), ms = t - second_was.at;
    if (second_was.at && ms > 0) {
        const uint64_t r = bytes - second_was.bytes, w = swap_wrote - second_was.wrote;
        const double rs = (double)r * 1000 / ms / (1 << 20), ws = (double)w * 1000 / ms / (1 << 20);
        minute.bytes += r, minute.calls += calls - second_was.calls, minute.wrote += w;
        if (rs > minute.read_most) minute.read_most = rs, minute.wrote_then = ws;
        if (ws > minute.wrote_most) minute.wrote_most = ws, minute.read_then = rs;
    }
    second_was.at = t, second_was.bytes = bytes, second_was.calls = calls, second_was.wrote = swap_wrote;
}
static void store_figures(void) {   /* (said, and begun anew) */
    hos_ps5_klog_now("[ps5] cold store: this minute %.1f MiB read from the game's package in %llu reads, %.1f MiB written by the store; most read "
                     "in a second %.1f MiB (%.1f written in it), most written in a second %.1f MiB (%.1f read in it)",
                     (double)minute.bytes / (1 << 20), (unsigned long long)minute.calls, (double)minute.wrote / (1 << 20), minute.read_most,
                     minute.wrote_then, minute.wrote_most, minute.read_then);
    hos_ps5_klog_now("[ps5] cold store: the window's lock held to prepare a chunk %u times, %.1f ms at most, %.1f ms in all; to give one back "
                     "%u times, %.1f ms at most, %.1f ms in all", swap_hold[0].n, swap_hold[0].max, swap_hold[0].all, swap_hold[1].n,
                     swap_hold[1].max, swap_hold[1].all);
    memset(&minute, 0, sizeof minute), memset(swap_hold, 0, sizeof swap_hold);
}
static void swap_watch(uint32_t now_s, uint64_t *cursor, uint64_t budget) {
    const int yield = swap_yield_on();
    double held_since = now_ms();
    uint32_t work = 0;
    for (uint64_t looked = 0; looked < GUEST_UNITS && budget; looked++) {
        if (yield && ++work >= 4096) {   /* (window_lock held on entry and on return; let go here between two units) */
            const double t = now_ms();
            if (t - held_since > swap_hold_watch_max) swap_hold_watch_max = t - held_since;
            pthread_mutex_unlock(&window_lock);
            sched_yield();
            pthread_mutex_lock(&window_lock);
            held_since = now_ms(), work = 0;
        }
        const uint64_t u = *cursor;
        *cursor = (u + 1) % GUEST_UNITS;
        if (unit_state[u] != U_COMMITTED) continue;
        if (!cold_watch[u] && watch_since[u]) {   /* (watched and touched since: it rests, longer each time) */
            watch_since[u] = 0;
            if (swap_back[u] < 255) swap_back[u]++;
            swap_backs++;
            watch_after[u] = now_s + (30u << (swap_back[u] < 4 ? swap_back[u] : 4));
            continue;
        }
        if (unit_pinned[u] || cold_watch[u] || watch_after[u] > now_s) continue;
        void *at = (void *)(HOS_PS5_GUEST_LO + u * UNIT), *start = NULL, *end = NULL;
        uint32_t prot = 0;
        if (sceKernelQueryMemoryProtection(at, &start, &end, &prot) != 0 || (prot & 3) != 3 ||
            (uintptr_t)start > (uintptr_t)at || (uintptr_t)end < (uintptr_t)at + UNIT)
            continue;
        __atomic_store_n(&cold_watch[u], 1, __ATOMIC_RELEASE);
        if (sceKernelMprotect(at, UNIT, GPU_RW) != 0) { __atomic_store_n(&cold_watch[u], 0, __ATOMIC_RELEASE); continue; }
        __atomic_store_n(&watch_since[u], now_s ? now_s : 1, __ATOMIC_RELEASE);   /* (after it was made inaccessible: cold_claim) */
        swap_watch_n++;
        budget--;
        work += 128;   /* (2026-11-23: two system calls a unit made inaccessible: 32 of them a hold) */
    }
    const double t = now_ms();
    if (t - held_since > swap_hold_watch_max) swap_hold_watch_max = t - held_since;
}

static void save_room_make(void) {
    const uint64_t want = env_mb("HOS_PS5_SAVE_ROOM_MB", 64);
    const size_t piece = 1u << 20;
    struct stat st;
    snprintf(save_room, sizeof save_room, "%s/cache/room-for-saves.bin", hos_ps5_data_dir());
    if (!want || (stat(save_room, &st) == 0 && (uint64_t)st.st_size == want)) return;
    uint8_t *some = malloc(piece);
    const int to = some ? open(save_room, O_WRONLY | O_CREAT | O_TRUNC, 0666) : -1;
    int ok = to >= 0;
    if (ok) memset(some, 0x5a, piece);
    for (uint64_t at = 0; ok && at < want; at += piece) ok = write(to, some, piece) == (ssize_t)piece;
    if (to >= 0) close(to);
    free(some);
    if (ok) return;
    unlink(save_room);
    hos_ps5_klog_now("[ps5] cold store: no %llu MiB in the data folder to keep for the saves", (unsigned long long)(want >> 20));
}
static void swap_is_full(void) {
    if (swap_full) return;
    swap_full = 1;
    pthread_mutex_lock(&ext_lock);
    ext_max = ext_next;
    pthread_mutex_unlock(&ext_lock);
    unlink(save_room);
    hos_ps5_klog_now("[ps5] cold store: the data folder is full: the swap file stays at %llu MiB, the rest is for the saves",
                     (unsigned long long)((uint64_t)ext_next * EXT_UNITS * UNIT >> 20));
}

/* one batch written out: up to EXT_UNITS units untouched for age seconds. 0: none found */
/* The direct memory of the units written out (window_lock held). Given back to the system only in runs of at least
   SWAP_RUN_UNITS one after another (2 MiB): 64 KiB pieces scattered over the pool are of no use to the renderer's blocks,
   and every piece is a range the free-memory count walks (direct_room_now). Shorter runs are kept for the game's next commits */
#define SWAP_RUN_UNITS 8u   /* (512 KiB: klog_11 gave back 803 of 3,229 MiB written out with 2 MiB runs) */
static int cmp_i64(const void *a, const void *b) {
    const int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return x < y ? -1 : x > y;
}
static void swap_keep(int64_t phys) {
    if (free_count + 1 > free_cap) {
        size_t cap = free_cap ? free_cap * 2 : 65536;
        int64_t *grown = realloc(free_units, cap * sizeof *grown);
        if (grown) free_units = grown, free_cap = cap;
    }
    if (free_count < free_cap) free_units[free_count++] = phys;
}
static __attribute__((unused)) void swap_give_back(int64_t *phys, uint32_t n) {
    qsort(phys, n, sizeof *phys, cmp_i64);
    for (uint32_t i = 0; i < n;) {
        uint32_t k = 1;
        while (i + k < n && phys[i + k] == phys[i] + (int64_t)(k * UNIT)) k++;
        if (k >= SWAP_RUN_UNITS && sceKernelReleaseDirectMemory(phys[i], (size_t)k * UNIT) == 0) swap_released += k, own_gave((uint64_t)k * UNIT);
        else {
            if (k >= SWAP_RUN_UNITS && swap_release_failed++ < 4)
                hos_ps5_klog_now("[ps5] cold store: %u units' direct memory not given back to the system: kept for the game", k);
            for (uint32_t j = k; j-- > 0;) swap_keep(phys[i + j]);   /* (highest first: commit_units takes a run off the top) */
        }
        i += k;
    }
}
/* The units kept for the game's next commits (free_units) past 256 MiB: their runs of SWAP_RUN_UNITS and more given back to the
   system (klog_11: the cold store took the game's pages from 6.9 to 4.8 GB, but most of that memory stayed kept, out of the
   renderer's reach). The array stays sorted lowest first, as commit_units takes it off the top */
/* (2026-11-26, KU1) HOS_PS5_KEPT_MB=<MB> (64 by default since 52/53.log, 256 before; 32 at least): how much of it is kept. 50/51.log: 207-236 MiB
   kept while the textures were short of room; the game takes new units from the system again past it (one mapping each) */
static uint64_t kept_cap(void) {
    static uint64_t v;
    if (!v) {
        const char *e = getenv("HOS_PS5_KEPT_MB");
        const long mb = e ? atol(e) : 256;   /* (back to 256: 52/56.log crashed at start with 64, see CHANGES) */
        v = (uint64_t)(mb < 32 ? 32 : mb) << 20;
    }
    return v;
}
/* (after Longshot Oberon's KEPT_PRESSURE) The 256 MiB are for a start and for play with room; with under 1 GiB free they are
   memory the renderer's textures do without: 64 MiB then, 32 in the guard's emergency or under 512 MiB. HOS_PS5_KEPT_MB where it
   is lower */
static uint64_t kept_cap_for(uint64_t room) {
    const uint64_t most = kept_cap(), least = hos_ps5_mem_emergency() || room < (512ULL << 20) ? 32ULL << 20
                                              : room < (1024ULL << 20)                         ? 64ULL << 20 : most;
    return most < least ? most : least;
}
static void swap_trim_pass(uint64_t cap, uint32_t chunk_units) {   /* (window_lock held) */
    if ((uint64_t)free_count * UNIT <= cap) return;
    qsort(free_units, free_count, sizeof *free_units, cmp_i64);
    size_t out = 0;
    for (size_t i = 0; i < free_count;) {
        size_t k = 1;
        while (i + k < free_count && free_units[i + k] == free_units[i] + (int64_t)(k * UNIT)) k++;
        size_t j = 0;
        while (j < k) {
            const int64_t at = free_units[i + j], csz = (int64_t)chunk_units * (int64_t)UNIT;
            const int over = (uint64_t)(free_count - (i + j) + out) * UNIT > cap;
            if (over && !(at % csz) && j + chunk_units <= k && sceKernelReleaseDirectMemory(at, (size_t)csz) == 0) {
                swap_released += chunk_units, j += chunk_units, own_gave((uint64_t)csz);
                continue;
            }
            free_units[out++] = at, j++;
        }
        i += k;
    }
    free_count = out;
}
static void swap_trim_kept(void) {
    const uint64_t room = hos_ps5_direct_room(), cap = kept_cap_for(room);
    pthread_mutex_lock(&window_lock);
    swap_trim_pass(cap, EXT_UNITS);   /* (only the aligned 4 MiB chunks inside the runs: no small pieces, klog_12) */
    /* (short of memory: aligned pieces of 2 MiB too, a large page of the driver's, and of 1 MiB when it is shorter still) */
    if (room < (1024ULL << 20)) swap_trim_pass(cap, EXT_UNITS / 2);
    if (room < (768ULL << 20) || hos_ps5_mem_emergency()) swap_trim_pass(cap, EXT_UNITS / 4);
    pthread_mutex_unlock(&window_lock);
}
/* One chunk written out: CHUNK_UNITS units (4 MiB) whose direct memory is one aligned 4 MiB piece and which are ALL cold
   (untouched for age seconds, not pinned), so that the whole piece goes back to the system in one release. klog_12 gave
   memory back in runs from 512 KiB: 2.4 GB free in 2,061 pieces, the largest 7-36 MB; a heap segment then found no room,
   the parachute went, could never be taken back in one piece, and the guard stayed in its emergency, the renderer letting
   textures go and making them again: the late hitches. A chunk with one warm unit stays as it is. 0: none found */
#define CHUNK_UNITS EXT_UNITS
typedef struct { int64_t phys; uint64_t u; } Cand;
static int cmp_cand(const void *a, const void *b) {
    const int64_t x = ((const Cand *)a)->phys, y = ((const Cand *)b)->phys;
    return x < y ? -1 : x > y;
}
static Cand *cands;
/* (klog_13: with every unit of a chunk required cold, 660 MiB went out where klog_12 wrote 2.9 GB: one warm unit kept its
   whole chunk. Now up to MOVE_MAX warm units of a chunk otherwise cold are first moved to memory elsewhere (copied while
   read-only, as a unit written out is, then mapped at their address over the new memory), and the chunk goes whole. Units
   the GPU imported (pinned) are never moved: the import holds their memory; a chunk with one stays) */
#define MOVE_MAX 32u   /* (16: klog_27 wrote 1.2 GB of a 2.5 GB aim; a unit moved is a 64 KiB copy) */
/* (why the chunks were passed over, since the last report: not all 64 units the game's or kept ones, a unit the GPU imported or
   being written, too many warm, too few cold) */
static uint64_t sw_chunks, sw_split, sw_pinned, sw_warm, sw_young, sw_taken;
static uint64_t swap_moved;
/* one unit's contents moved to direct memory outside [avoid, avoid + csize) (window_lock held). 0: not moved, as it was */
static int swap_move(uint64_t u, int64_t avoid, int64_t csize) {
    if (unit_state[u] != U_COMMITTED || unit_pinned[u]) return 0;   /* (given back, or the GPU's now: not moved) */
    void *at = (void *)(HOS_PS5_GUEST_LO + u * UNIT), *start = NULL, *end = NULL;
    uint32_t prot = 0;
    if (sceKernelQueryMemoryProtection(at, &start, &end, &prot) != 0 || (prot & 3) != 3) return 0;
    int64_t phys = -1;
    for (size_t i = free_count; i-- > 0;)   /* (a kept unit not in the chunk, else the block's next) */
        if (free_units[i] < avoid || free_units[i] >= avoid + csize) {
            phys = free_units[i];
            free_units[i] = free_units[--free_count];
            break;
        }
    if (phys < 0) {
        uint64_t got = 0;
        phys = direct_take(UNIT, &got);
        if (phys < 0) return 0;
    }
    uint8_t zero = 0;
    if (!__atomic_compare_exchange_n(&cold_watch[u], &zero, 2, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        swap_keep(phys);
        return 0;
    }
    int ok = sceKernelMprotect(at, UNIT, PS5_KERNEL_PROT_CPU_READ | GPU_RW) == 0;
    void *s2 = swap_scratch;
    if (ok) {
        ok = sceKernelMapDirectMemory(&s2, UNIT, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE, PS5_KERNEL_MAP_FIXED, phys, UNIT) == 0 &&
             s2 == swap_scratch;
        if (ok) memcpy(swap_scratch, at, UNIT);
        scratch_reserve(1);
    }
    if (ok) {   /* (the copy mapped over the unit: no moment unmapped, MAP_FIXED replaces the old mapping) */
        void *w = at;
        ok = sceKernelMapDirectMemory(&w, UNIT, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW, PS5_KERNEL_MAP_FIXED,
                                      phys, UNIT) == 0 && w == at;
    }
    if (!ok) {
        sceKernelMprotect(at, UNIT, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW);
        swap_keep(phys);
    } else {
        unit_phys[u] = phys;
        swap_moved++;
    }
    /* (after Longshot Oberon's SWAP_RO_RECLAIM_NOTE: a write that faulted while the unit was read-only may be looked at only after
       the mark is gone, and was taken for a crash: noted as the zero reclaim's are, so it is tried again) */
    reclaim_note((uintptr_t)at);
    __atomic_store_n(&cold_watch[u], 0, __ATOMIC_RELEASE);
    return ok;
}
/* One chosen chunk written out (cands[best .. best + CHUNK_UNITS), as sorted by the pass). window_lock held on entry, not on
   return. The pass's list may have gone stale while an earlier chunk was written: every unit is checked again here */
static int swap_chunk(size_t best, uint32_t now_s, uint32_t age, uint8_t *staging) {
    uint64_t pick[CHUNK_UNITS];
    uint8_t at_slot[CHUNK_UNITS];   /* (its place in the extent; 255: all zeros, nothing written: its next touch backs a zeroed unit) */
    int64_t removed[CHUNK_UNITS];   /* (the chunk's kept units, off the kept list while it is written out, and what its warm units left) */
    uint32_t n = 0, nw = 0, nremoved = 0;
    int64_t chunk = -1;
    const int64_t csize = (int64_t)CHUNK_UNITS * (int64_t)UNIT;
    double held_since = now_ms();
    {   /* (still all of it ours: each 64 KiB of the chunk mapped by one of the listed units, or kept. Else part of it went to a
           commit since the pass looked, and the chunk is left: given back, it would free memory in use) */
        const int64_t c0 = cands[best].phys;
        uint32_t acc = 0;
        for (uint32_t k = 0; k < CHUNK_UNITS; k++) {
            const uint64_t u = cands[best + k].u;
            if (u != UINT64_MAX && unit_state[u] == U_COMMITTED && unit_phys[u] >= c0 && unit_phys[u] < c0 + csize) acc++;
        }
        for (size_t i = 0; i < free_count; i++) acc += free_units[i] >= c0 && free_units[i] < c0 + csize;
        if (acc != CHUNK_UNITS) {
            swap_held(0, held_since);
            pthread_mutex_unlock(&window_lock);
            return 0;
        }
    }
    {
        const int64_t c = cands[best].phys;
        /* the warm ones moved out first; one that will not move: the chunk is left */
        int moved_all = 1;
        for (uint32_t k = 0; k < CHUNK_UNITS && moved_all; k++) {
            const uint64_t u = cands[best + k].u;
            if (u == UINT64_MAX) continue;
            if (unit_state[u] == U_COMMITTED && (unit_phys[u] < c || unit_phys[u] >= c + csize)) continue;   /* (given back since the
                pass looked, and backed elsewhere: not the chunk's any more. Moved all the same, what it left was lost) */
            const uint8_t w = __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE);
            if (w == 1 && watch_since[u] && now_s - watch_since[u] >= age) continue;
            if (w == 1) {   /* (watched, not long enough: given its access back, then moved) */
                uint8_t one = 1;
                if (__atomic_compare_exchange_n(&cold_watch[u], &one, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
                    sceKernelMprotect((void *)(HOS_PS5_GUEST_LO + u * UNIT), UNIT, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW);
                watch_since[u] = 0;
            }
            const int64_t left = unit_phys[u];
            moved_all = swap_move(u, c, csize);
            /* (what it left is nobody's until the chunk goes: kept for the game if the chunk stays. It was lost then, 64 KiB for each
               unit moved, and the chunk, no longer whole, never went) */
            if (moved_all) removed[nremoved++] = left;
        }
        /* the cold ones taken for writing (2) and read-only; the kept ones out of the kept list */
        uint32_t k = 0, taken = 0;
        uint64_t took[CHUNK_UNITS];
        for (; moved_all && k < CHUNK_UNITS; k++) {
            const uint64_t u = cands[best + k].u;
            if (u == UINT64_MAX) continue;
            if (unit_phys[u] < c || unit_phys[u] >= c + csize) continue;   /* (moved out) */
            uint8_t one = 1;
            if (!__atomic_compare_exchange_n(&cold_watch[u], &one, 2, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) break;
            if (sceKernelMprotect((void *)(HOS_PS5_GUEST_LO + u * UNIT), UNIT, PS5_KERNEL_PROT_CPU_READ | GPU_RW) != 0) {
                __atomic_store_n(&cold_watch[u], 1, __ATOMIC_RELEASE);
                break;
            }
            took[taken++] = u;
        }
        if (!moved_all || k < CHUNK_UNITS) {   /* (back to watched, as before) */
            while (taken-- > 0) {
                sceKernelMprotect((void *)(HOS_PS5_GUEST_LO + took[taken] * UNIT), UNIT, GPU_RW);
                __atomic_store_n(&cold_watch[took[taken]], 1, __ATOMIC_RELEASE);
            }
            while (nremoved) swap_keep(removed[--nremoved]);
        } else {
            /* the chunk's kept units leave the kept list: the chunk goes whole */
            size_t out = 0;
            for (size_t i = 0; i < free_count; i++) {
                if (free_units[i] < c || free_units[i] >= c + csize) free_units[out++] = free_units[i];
                else if (nremoved < CHUNK_UNITS) removed[nremoved++] = free_units[i];
            }
            free_count = out;
            chunk = c;
            qsort(took, taken, sizeof *took, cmp_u64);   /* (in address order, so that a run of them is read back at once) */
            for (uint32_t i = 0; i < taken; i++) {
                const void *src = (void *)(HOS_PS5_GUEST_LO + took[i] * UNIT);
                pick[i] = took[i];
                if (pin_count && unit_all_zero(src)) { at_slot[i] = 255; continue; }
                at_slot[i] = (uint8_t)nw;
                memcpy(staging + (size_t)nw++ * UNIT, src, UNIT);
            }
            n = taken;
        }
    }
    swap_held(0, held_since);
    pthread_mutex_unlock(&window_lock);
    if (chunk < 0) return 0;
    uint32_t e = UINT32_MAX;
    int wrote = 1, gave_up = 0, full = 0;
    if (nw) {
        pthread_mutex_lock(&ext_lock);
        if (ext_free_n) e = ext_free[--ext_free_n];
        else if (ext_next < ext_max) e = ext_next++;
        pthread_mutex_unlock(&ext_lock);
        /* (the file's write, without the window's lock: the units stay readable, a write to one waits in hos_ps5_cold_touch) */
        wrote = e != UINT32_MAX;
        for (size_t at = 0, all = (size_t)nw * UNIT; wrote && at < all;) {   /* (in pieces: given up for a thread that wants one of them) */
            const size_t k = !pin_count || all - at < (512u << 10) ? all - at : (512u << 10);
            const ssize_t put = pwrite(swap_fd, staging + at, k, (off_t)e * EXT_UNITS * UNIT + (off_t)at);
            wrote = put == (ssize_t)k;
            if (!wrote) full = put >= 0 || errno == ENOSPC;
            at += k;
            if (wrote) swap_wrote += k;
            if (wrote && pin_count && at < all && __atomic_load_n(&swap_waiters, __ATOMIC_ACQUIRE)) wrote = 0, gave_up = 1, swap_gave_up++;
        }
        for (uint32_t i = 0; wrote && slot_sum && i < nw; i++) slot_sum[(size_t)e * EXT_UNITS + i] = unit_sum(staging + (size_t)i * UNIT);
        static uint32_t failed;
        if (full) swap_is_full();
        else if (e != UINT32_MAX && !wrote && !gave_up && failed++ % 64 < 4) hos_ps5_klog_now("[ps5] cold store: the file's write failed (errno %d): the units stay in memory", errno);
    }
    pthread_mutex_lock(&window_lock);
    held_since = now_ms();
    /* (all of the chunk's taken units still as taken, and no unit of ours newly in the chunk, or none of it goes) */
    int whole = wrote;
    for (uint32_t i = 0; i < n && whole; i++) {
        const uint64_t u = pick[i];
        whole = unit_state[u] == U_COMMITTED && !unit_pinned[u] && unit_phys[u] >= chunk && unit_phys[u] < chunk + csize &&
                __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) == 2;
    }
    for (size_t i = 0; i < free_count && whole; i++) whole = free_units[i] < chunk || free_units[i] >= chunk + csize;
    uint32_t held = 0;
    for (uint32_t i = 0; i < n; i++) {
        const uint64_t u = pick[i];
        void *at = (void *)(HOS_PS5_GUEST_LO + u * UNIT);
        if (!whole) {
            if (unit_state[u] == U_COMMITTED && __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) == 2)
                sceKernelMprotect(at, UNIT, PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | GPU_RW);
            if (__atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE) == 2) {
                reclaim_note((uintptr_t)at);
                __atomic_store_n(&cold_watch[u], 0, __ATOMIC_RELEASE);
            }
            watch_since[u] = 0;
            continue;
        }
        void *place = at;
        if (sceKernelMunmap(place, UNIT) != 0 || sceKernelReserveVirtualRange(&place, UNIT, PS5_KERNEL_MAP_FIXED, UNIT) != 0 ||
            place != at)
            hos_ps5_klog_now("[ps5] cold store: %#llx could not be reserved again", (unsigned long long)(uintptr_t)at);
        if (at_slot[i] != 255) swap_slot[u] = e * EXT_UNITS + at_slot[i] + 1, held++;
        else swap_zero_n++;
        __atomic_store_n(&unit_state[u], U_RESERVED, __ATOMIC_RELEASE);
        committed_bytes -= UNIT;
        watch_since[u] = 0;
        reclaim_note((uintptr_t)at);   /* (a write stopped while it was read-only may be looked at only once another touch has it back) */
        __atomic_store_n(&cold_watch[u], 0, __ATOMIC_RELEASE);   /* (a write that waited is tried again: it reads the unit back) */
    }
    if (whole) {   /* (the chunk's memory back to the system in one piece; refused: all of it kept for the game's next commits) */
        if (sceKernelReleaseDirectMemory(chunk, (size_t)csize) == 0) swap_released += CHUNK_UNITS, own_gave((uint64_t)csize);
        else {
            if (swap_release_failed++ < 4) hos_ps5_klog_now("[ps5] cold store: a chunk's direct memory not given back: kept for the game");
            for (uint32_t i = CHUNK_UNITS; i-- > 0;) swap_keep(chunk + (int64_t)(i * UNIT));
        }
    } else {
        for (uint32_t i = 0; i < nremoved; i++) swap_keep(removed[i]);   /* (the chunk stays: its kept units kept again) */
    }
    /* (after Longshot Oberon's EXT_REF_RACE) The extent's count is set before the window's lock goes: its units can be read back or
       given back from then on, and counted down an extent not counted yet: below zero, and its place in the file lost */
    if (e != UINT32_MAX) {
        pthread_mutex_lock(&ext_lock);
        ext_refs[e] = (uint16_t)held;
        if (!held && !full) ext_free[ext_free_n++] = e;
        else if (full) ext_lost++;   /* (not tried again) */
        pthread_mutex_unlock(&ext_lock);
    }
    swap_held(1, held_since);
    pthread_mutex_unlock(&window_lock);
    swap_out_n += held;
    return 1;
}

static int swap_write(uint32_t now_s, uint32_t age, uint8_t *staging, uint64_t *cursor, int want_chunks) {
    (void)cursor;
    enum { CANDS = 1 << 18 };
    if (!cands && !(cands = malloc(CANDS * sizeof *cands))) return 0;
    const int64_t csize = (int64_t)CHUNK_UNITS * (int64_t)UNIT;
    if (want_chunks > 8) want_chunks = 8;
    pthread_mutex_lock(&window_lock);
    const double held_since = now_ms();
    /* every committed unit by its direct memory, and the kept ones (u = UINT64_MAX): which chunk is cold enough */
    size_t nc = 0;
    for (uint64_t u = 0; u < GUEST_UNITS && nc < CANDS; u++)
        if (unit_state[u] == U_COMMITTED) cands[nc].phys = unit_phys[u], cands[nc].u = u, nc++;
    for (size_t i = 0; i < free_count && nc < CANDS; i++) cands[nc].phys = free_units[i], cands[nc].u = UINT64_MAX, nc++;
    /* (2026-11-23, HOS_PS5_SWAP_YIELD: the sort and the choice without the window's lock. What they read past the list is the
       store's own (watch_since) or atomic (cold_watch), or a pin a commit may set meanwhile (unit_pinned): a chunk chosen from a
       stale read is checked again under the lock, unit by unit, by swap_chunk, as a list gone stale while an earlier chunk was
       written already is) */
    const int yield = swap_yield_on();
    if (yield) {
        const double t = now_ms();
        if (t - held_since > swap_hold_sort_max) swap_hold_sort_max = t - held_since;
        pthread_mutex_unlock(&window_lock);
    }
    qsort(cands, nc, sizeof *cands, cmp_cand);
    /* (the chunks that qualify, the coldest first: up to `want_chunks` of them this pass) */
    enum { PICK = 8 };
    size_t chosen[PICK];
    uint32_t chosen_cold[PICK], nchosen = 0;
    for (size_t i = 0; i + CHUNK_UNITS <= nc;) {
        const int64_t c = cands[i].phys - cands[i].phys % csize;
        size_t j = i;
        uint32_t cold = 0, warm = 0, bad = 0;   /* (kept units, u UINT64_MAX, count as the chunk's own) */
        while (j < nc && cands[j].phys < c + csize) {
            const uint64_t u = cands[j].u;
            if (u == UINT64_MAX) {
            } else if (unit_pinned[u]) bad++;
            else {
                const uint8_t w = __atomic_load_n(&cold_watch[u], __ATOMIC_ACQUIRE);
                if (w == 1 && watch_since[u] && now_s - watch_since[u] >= age) cold++;
                else if (w == 0 || w == 1) warm++;
                else bad++;
            }
            j++;
        }
        /* (all 64 units of the chunk are ours, contiguous, none pinned, few warm) */
        sw_chunks++;
        if (!(j - i == CHUNK_UNITS && cands[i].phys == c)) sw_split++;
        else if (bad) sw_pinned++;
        else if (warm > MOVE_MAX) sw_warm++;
        else if (cold < CHUNK_UNITS / 2) sw_young++;
        if (j - i == CHUNK_UNITS && cands[i].phys == c && !bad && warm <= MOVE_MAX && cold >= CHUNK_UNITS / 2) {
            uint32_t at = nchosen < (uint32_t)want_chunks ? nchosen++ : (uint32_t)want_chunks;
            if (at == (uint32_t)want_chunks) {   /* (full: it replaces the least cold, if colder) */
                uint32_t lo = 0;
                for (uint32_t q = 1; q < nchosen; q++) if (chosen_cold[q] < chosen_cold[lo]) lo = q;
                if (cold > chosen_cold[lo]) at = lo;
            }
            if (at < (uint32_t)want_chunks) chosen[at] = i, chosen_cold[at] = cold;
        }
        i = j;
    }
    if (!nchosen) {
        if (!yield) {
            const double t = now_ms();
            if (t - held_since > swap_hold_sort_max) swap_hold_sort_max = t - held_since;
            pthread_mutex_unlock(&window_lock);
        }
        return 0;
    }
    int done = 0;
    for (uint32_t q = 0; q < nchosen; q++) {
        if (q || yield) pthread_mutex_lock(&window_lock);   /* (swap_chunk lets it go) */
        done += swap_chunk(chosen[q], now_s, age, staging);
    }
    sw_taken += nchosen;
    return done;
}

static void *cold_store(void *unused) {
    (void)unused;
    /* (after Longshot Oberon's SWAP_TUNE, SWAP_PRESS_TIER and PIN1) It aimed for 2,560 MiB free and wrote out what was untouched for
       60 s (HOS_PS5_SWAP_AGE in the title's defaults), watching below 3,584: with over 2 GiB free and nothing short, 62,000 faults on
       watched memory in a session, and a quarter of what went out read back at once, half a millisecond a unit on the game's
       threads. It aims for 1,024 MiB now, after 180 s; that age is halved once less than the textures' reserve and 256 MiB is free,
       and a third of it under the reserve or in the guard's emergency. And as the files' and the GPU's old memory is no longer held
       for good, it begins early and slowly: from 1,792 MiB down, what was untouched for seven minutes, two chunks a second. It
       watches from 2,560 MiB down */
    const uint64_t want = env_mb("HOS_PS5_SWAP_WANT_MB", 1024), rate = env_mb("HOS_PS5_SWAP_RATE_MB", 128) / UNIT;
    const uint64_t reserve = env_mb("HOS_PS5_TEX_RESERVE_MB", 1024);   /* (as gpu/vk/vk_texture.cpp ps5_tex_reserve) */
    const uint64_t early = pin_count ? want + (768ULL << 20) : want, watch_line = want + ((pin_count ? 1536ULL : 512ULL) << 20);
    const char *ae = getenv("HOS_PS5_SWAP_AGE");
    const uint32_t age = ae && atoi(ae) >= 10 ? (uint32_t)atoi(ae) : 180;
    uint8_t *staging = malloc((size_t)EXT_UNITS * UNIT);
    if (!staging) return NULL;
    save_room_make();   /* (here, not at the start: the first one is 64 MB written) */
    uint64_t watch_cursor = 0, write_cursor = 0, last_in = 0;
    uint32_t quiet_until = 0, none_until = 0;
    const double t0 = now_ms();
    double next_report = t0 + 60000;
    store_second();
    for (;;) {
        sceKernelUsleep(1000000);
        if (!window_reserved || !unit_pinned) continue;
        store_second();
        const uint32_t now_s = (uint32_t)((now_ms() - t0) / 1000) + 1;
        const uint64_t room = hos_ps5_direct_room();
        store_now_s = now_s;
        unpin_due();
        if (room < watch_line) {   /* (watching costs a fault per unit touched: only when it may be needed) */
            pthread_mutex_lock(&window_lock);
            swap_watch(now_s, &watch_cursor, rate);
            pthread_mutex_unlock(&window_lock);
        }
        /* (short of the target: batches out until it is met, a quicker age and more of them in the guard's emergency; none
           while the game is reading units back, which waits behind a write) */
        const int em = hos_ps5_mem_emergency(), hard = em || room < reserve, easy = pin_count && room >= want + (256ULL << 20);
        const uint32_t a = hard ? age / 3 : room < reserve + (256ULL << 20) ? age / 2 : easy ? age * 7 / 3 : age;
        if (swap_in_n != last_in) last_in = swap_in_n, quiet_until = now_s + 3;
        /* (while units come back, one chunk a second where memory is under the aim rather than none: the writes are in pieces and
           stop for a thread that waits) */
        const int quiet = now_s < quiet_until && !em;
        const int chunks = quiet ? 1 : hard ? 8 : easy ? 2 : 4;
        if ((!quiet || (pin_count && room < want)) && (now_s >= none_until || em))
            for (int b = 0; b < (em ? 4 : hard ? 2 : 1) && room < early; b++) {   /* (a pass sorts every unit: ~10 ms) */
                if (!swap_write(now_s, a, staging, &write_cursor, chunks)) {
                    if (pin_count && !b) none_until = now_s + 4;   /* (nothing cold enough: not looked for every second) */
                    break;
                }
                if (quiet) break;
            }
        swap_trim_kept();
        if (now_ms() >= next_report) {
            next_report = now_ms() + 60000;
            hos_ps5_klog_now("[ps5] cold store: %llu MiB written out (%llu MiB read back, %.2f ms each, worst %.1f), %llu MiB of "
                             "watching, %llu came back, %llu moved; %llu MiB given back to the system (the rest kept for the game); file %llu MiB of %llu; "
                             "%llu MiB free (aim %llu)",
                             (unsigned long long)(swap_out_n * UNIT >> 20), (unsigned long long)(swap_in_n * UNIT >> 20),
                             swap_in_n ? swap_in_ms / swap_in_n : 0.0, swap_in_worst, (unsigned long long)(swap_watch_n * UNIT >> 20),
                             (unsigned long long)swap_backs, (unsigned long long)swap_moved, (unsigned long long)(swap_released * UNIT >> 20),
                             (unsigned long long)((uint64_t)ext_next * EXT_UNITS * UNIT >> 20),
                             (unsigned long long)((uint64_t)ext_max * EXT_UNITS * UNIT >> 20), (unsigned long long)(room >> 20),
                             (unsigned long long)(want >> 20));
            uint64_t held_now = 0, committed_now = 0;
            for (uint64_t u = 0; u < GUEST_UNITS; u++)
                if (unit_state[u] == U_COMMITTED) committed_now++, held_now += __atomic_load_n(&unit_pinned[u], __ATOMIC_RELAXED) != 0;
            hos_ps5_klog_now("[ps5] cold store: %llu of %llu MiB of the game's memory held by the GPU or a file call now; %llu MiB of zeros "
                             "not written; %llu writes given up for a thread that waited",
                             (unsigned long long)(held_now * UNIT >> 20), (unsigned long long)(committed_now * UNIT >> 20),
                             (unsigned long long)(swap_zero_n * UNIT >> 20), (unsigned long long)swap_gave_up);
            hos_ps5_klog_now("[ps5] cold store: read back in %llu runs, %.1f units each; %llu faults on watched memory gave back %llu units "
                             "(with those of readers that asked first)", (unsigned long long)swap_in_calls,
                             swap_in_calls ? (double)swap_in_n / (double)swap_in_calls : 0.0,
                             (unsigned long long)__atomic_load_n(&cold_faults, __ATOMIC_RELAXED),
                             (unsigned long long)__atomic_load_n(&cold_opened, __ATOMIC_RELAXED));
            hos_ps5_klog_now("[ps5] cold store: chunks looked at %llu: %llu not whole ours, %llu with a GPU-held unit, %llu too warm, "
                             "%llu not cold enough, %llu taken", (unsigned long long)sw_chunks, (unsigned long long)sw_split,
                             (unsigned long long)sw_pinned, (unsigned long long)sw_warm, (unsigned long long)sw_young,
                             (unsigned long long)sw_taken);
            hos_ps5_klog_now("[ps5] cold store: the window's lock held at most %.1f ms at a time watching, %.1f ms choosing chunks "
                             "(HOS_PS5_SWAP_YIELD=%s)", swap_hold_watch_max, swap_hold_sort_max,
                             swap_yield_on() ? "0: held for whole passes, as before" : "0: held for whole passes");
            swap_hold_watch_max = swap_hold_sort_max = 0;
            store_figures();
            sw_chunks = sw_split = sw_pinned = sw_warm = sw_young = sw_taken = 0;
        }
    }
    return NULL;
}

void hos_ps5_cold_store_start(void) {
    const char *e = getenv("HOS_PS5_SWAP");
    if (e && *e == '0') return;
    if (cold_watch) return;   /* (the cold meter runs: HOS_PS5_COLD) */
    const char *run = getenv("HOS_PS5_COLD_RUN"), *pins = getenv("HOS_PS5_PIN_COUNT");
    cold_run = !(run && *run == '0');
    pin_count = !(pins && *pins == '0');
    const uint64_t max = env_mb("HOS_PS5_SWAP_MB", 2048);
    ext_max = (uint32_t)(max / (EXT_UNITS * UNIT));
    cold_watch = calloc(GUEST_UNITS, 1);
    swap_slot = calloc(GUEST_UNITS, sizeof *swap_slot);
    swap_back = calloc(GUEST_UNITS, 1);
    watch_since = calloc(GUEST_UNITS, sizeof *watch_since);
    watch_after = calloc(GUEST_UNITS, sizeof *watch_after);
    ext_refs = calloc(ext_max + 1, sizeof *ext_refs);
    ext_free = calloc(ext_max + 1, sizeof *ext_free);
    const char *sums = getenv("HOS_PS5_SWAP_CHECK");
    if (!(sums && *sums == '0')) slot_sum = calloc((size_t)ext_max * EXT_UNITS + 1, sizeof *slot_sum);
    void *scratch = NULL;
    if (!cold_watch || !swap_slot || !swap_back || !watch_since || !watch_after || !ext_refs || !ext_free || !ext_max ||
        ps5_vrange_reserve(SCRATCH_UNITS * UNIT, NULL, UNIT, &scratch) != 0) {   /* (outside the driver's windows) */
        hos_ps5_klog_now("[ps5] cold store: off (no room for its tables)");
        free(swap_slot), swap_slot = NULL;
        free(cold_watch), cold_watch = NULL;
        return;
    }
    swap_scratch = scratch;
    char swap_path[MAX_PATH];
    snprintf(swap_path, sizeof swap_path, "%s/cache/hyrule_swap.bin", hos_ps5_data_dir());
    swap_fd = open(swap_path, O_RDWR | O_CREAT | O_TRUNC, 0666);
    if (swap_fd < 0) {
        hos_ps5_klog_now("[ps5] cold store: off (%s not made, errno %d)", swap_path, errno);
        free(swap_slot), swap_slot = NULL;
        return;
    }
    swap_on = 1;
    pthread_t t;
    if (pthread_create(&t, NULL, cold_store, NULL) == 0) pthread_detach(t);
    hos_ps5_klog_now("[ps5] cold store: game memory untouched for %s s goes to %s while free memory is under "
                     "%llu MiB (at most %llu MiB; HOS_PS5_SWAP=0: off)",
                     getenv("HOS_PS5_SWAP_AGE") ? getenv("HOS_PS5_SWAP_AGE") : "180", swap_path,
                     (unsigned long long)(env_mb("HOS_PS5_SWAP_WANT_MB", 1024) >> 20), (unsigned long long)(max >> 20));
}

/* ---- the driver's queue (--wrap, as above) --------------------------------------------------------------------
   (after Longshot Oberon's WS1, itself after Galaxydog PS5) RADV waits for a submission by spinning 1.5 ms, then sleeping
   1 ms between looks (radv_ps5_queue_wait_seq): work done just after the spin is seen up to a millisecond late. Those 1 ms
   sleeps become HOS_RADV_WAIT_SLEEP_US microseconds (20 to 1000; 100 when unset; 0: the driver's 1 ms). Others pass */
void __real_radv_ps5_sleep_us(unsigned us);
void __wrap_radv_ps5_sleep_us(unsigned us) {
    static int fine = -1;
    if (fine < 0) {
        const char *e = getenv("HOS_RADV_WAIT_SLEEP_US");
        const int v = e && *e ? atoi(e) : 100;
        fine = v <= 0 ? 0 : v < 20 ? 20 : v > 1000 ? 1000 : v;
    }
    __real_radv_ps5_sleep_us(us == 1000 && fine ? (unsigned)fine : us);
}

/* (after Longshot Oberon's SEQ1) How far the GPU is, counted so that it stays right. The driver numbers its submissions; the
   GPU writes the number of the last one done into a 32-bit word, which radv_ps5_queue_poll makes 64 bits of with the number
   of the newest submission. It reads that number first and the word after it: a thread that loses its processor in between
   finds a word past the number it holds, the difference wraps round, and "done" becomes a number near 2^64. The driver keeps
   the highest it has seen, so from then on every submission counts as done once handed over: the renderer writes over and
   frees what the GPU still reads. Here the word is read first and the number after it, which is never behind the word (the
   driver sets it before it hands the submission over). The count is kept here, and the driver's own is put right where its
   one caller within its file (vkQueueWaitIdle) broke it. HOS_PS5_SEQ=0, or a driver whose queue is laid out another way: the
   driver's functions, as before */
uint64_t __real_radv_ps5_queue_poll(void *queue);
_Bool __real_radv_ps5_queue_wait_seq(void *queue, uint64_t seq, uint64_t until_ns);
void radv_ps5_cpu_flush(const void *address, size_t bytes);
int64_t os_time_get_nano(void);
struct radv_queue_counts { volatile uint32_t *marker; uint64_t submitted, completed; };
#define RADV_QUEUE_COUNTS 0x40078   /* (offsetof(struct radv_ps5_queue, marker) at ps5/driver/manifest.json's Mesa revision) */
static int seq_mode;                /* (0 not looked at, 1 counted here, -1 by the driver) */
static uint64_t seq_done;
static uint32_t seq_saved;          /* (how often the driver's order would have broken its count) */
static int seq_here(void *queue) {
    int m = __atomic_load_n(&seq_mode, __ATOMIC_ACQUIRE);
    if (m) return m > 0;
    const char *e = getenv("HOS_PS5_SEQ");
    const struct radv_queue_counts *c = (const struct radv_queue_counts *)((const char *)queue + RADV_QUEUE_COUNTS);
    const uintptr_t at = (uintptr_t)c->marker;   /* (a page of its own, in the shaders' 4 GiB at 2 << 32) */
    const int known = at >> 32 == 2 && !(at & 0x3fff) && c->completed <= c->submitted && c->submitted < 1u << 20;
    m = !(e && *e == '0') && known ? 1 : -1;
    __atomic_store_n(&seq_mode, m, __ATOMIC_RELEASE);
    fprintf(stderr, "[ps5] the GPU's progress is counted by the %s\n", m > 0 ? "title (HOS_PS5_SEQ=0: the driver)" :
            known ? "driver (HOS_PS5_SEQ=0)" : "driver (its queue is laid out another way)");
    return m > 0;
}
uint64_t __wrap_radv_ps5_queue_poll(void *queue) {
    if (!seq_here(queue)) return __real_radv_ps5_queue_poll(queue);
    struct radv_queue_counts *c = (struct radv_queue_counts *)((char *)queue + RADV_QUEUE_COUNTS);
    const uint64_t before = __atomic_load_n(&c->submitted, __ATOMIC_ACQUIRE);   /* (the driver's order: for seq_saved alone) */
    radv_ps5_cpu_flush((const void *)c->marker, sizeof *c->marker);
    const uint32_t word = __atomic_load_n(c->marker, __ATOMIC_ACQUIRE);
    const uint64_t submitted = __atomic_load_n(&c->submitted, __ATOMIC_ACQUIRE);
    const uint64_t done = submitted - (uint32_t)((uint32_t)submitted - word);
    if (__builtin_expect((int32_t)(word - (uint32_t)before) > 0, 0)) {
        const uint32_t n = __atomic_add_fetch(&seq_saved, 1, __ATOMIC_RELAXED);
        if (n <= 3 || !(n & (n - 1)))
            hos_ps5_klog_now("[ps5] the GPU went past the submission a thread had just looked up: %u times so far", n);
    }
    uint64_t known = __atomic_load_n(&seq_done, __ATOMIC_ACQUIRE);
    while (done > known && !__atomic_compare_exchange_n(&seq_done, &known, done, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {}
    if (done > known) known = done;
    if (__builtin_expect(__atomic_load_n(&c->completed, __ATOMIC_RELAXED) > submitted, 0))
        __atomic_store_n(&c->completed, known, __ATOMIC_RELAXED);
    return known;
}
_Bool __wrap_radv_ps5_queue_wait_seq(void *queue, uint64_t seq, uint64_t until_ns) {   /* (the driver's, with the count above) */
    if (!seq_here(queue)) return __real_radv_ps5_queue_wait_seq(queue, seq, until_ns);
    uint64_t done = __wrap_radv_ps5_queue_poll(queue), last = done;
    if (done >= seq) return 1;
    uint64_t now = (uint64_t)os_time_get_nano(), moved_at = now;
    const uint64_t spin_until = now + 1500000;
    for (;;) {
        done = __wrap_radv_ps5_queue_poll(queue);
        if (done >= seq) return 1;
        now = (uint64_t)os_time_get_nano();
        if (now >= until_ns) return 0;
        if (done != last) last = done, moved_at = now;
        else if (now - moved_at > 10000000000ull) {
            hos_ps5_klog_terminal("[ps5] gpu hang: submission %llu not reached in 10 s (the GPU is at %llu)", (unsigned long long)seq,
                                  (unsigned long long)done);
            return 0;
        }
        if (now < spin_until) __builtin_ia32_pause();
        else __wrap_radv_ps5_sleep_us(1000);
    }
}

/* (after Longshot Oberon's KP1) The console starts what sceAgcDriverSubmitDcb hands it promptly only when a suspend point
   follows (sceAgcSuspendPoint), and the driver makes those on a thread of its own, which has the priority and processors of
   whichever thread made the first submission: where its turn comes late, the GPU stands still with work in hand.
   HOS_PS5_KICK: unset or 0: that thread as it was made; 1: the submit thread's priority and every processor but the replay's
   core; 2: ten seconds each way in turns, to compare; 3: as it was made, but counted. With 1 to 3 both calls are counted, a
   line every 10 s with RX_VK_DIAG=1. Should the thread turn out to spin rather than sleep, its priority goes back by itself */
int32_t __real_sceAgcSuspendPoint(void);
int32_t __real_sceAgcDriverSubmitDcb(void *description);
static struct {
    int64_t since;   /* (the oldest submission no suspend point has begun for yet; 0: none) */
    int64_t submits, submit_ns, submit_worst;
    int64_t kicks, late_ns, late_worst, ns, worst, cpu_ns, told;   /* (the suspend points' thread alone) */
    int raised, was_prio;
    uint64_t was_mask;
} kick;
static int kick_mode = -1;
static int kick_on(void) {
    int m = __atomic_load_n(&kick_mode, __ATOMIC_RELAXED);
    if (__builtin_expect(m < 0, 0)) {
        const char *e = getenv("HOS_PS5_KICK");
        m = e ? atoi(e) : 0;
        if (m < 0 || m > 3) m = 0;
        __atomic_store_n(&kick_mode, m, __ATOMIC_RELAXED);
    }
    return m;
}
static int64_t kick_now(void) { LARGE_INTEGER c; QueryPerformanceCounter(&c); return c.QuadPart; }   /* (ns) */
static int64_t kick_cpu(void) {
    struct timespec t;
    return clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) == 0 ? (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec : 0;
}
static void kick_place(int raise) {
    extern int32_t scePthreadSetprio(pthread_t thread, int32_t prio) __attribute__((weak));
    if (!scePthreadSetprio || !kick.was_prio) return;
    const int prio = kick.was_prio < 636 ? kick.was_prio : 636;   /* (the smaller number is served first; 636: the submit thread's) */
    const uint64_t mask = kick.was_mask & ~0xc00ull ? kick.was_mask & ~0xc00ull : kick.was_mask;
    scePthreadSetprio(pthread_self(), raise ? prio : kick.was_prio);
    scePthreadSetaffinity(pthread_self(), raise ? (mask | 0x13ffull) : kick.was_mask);
    kick.raised = raise;
}
static void kick_first(void) {   /* (the driver's thread, once) */
    static __thread int seen;
    static int one;
    if (seen) return;
    seen = 1;
    if (__atomic_exchange_n(&one, 1, __ATOMIC_ACQ_REL)) return;   /* (another thread's own suspend point: left alone) */
    extern int32_t scePthreadGetprio(pthread_t thread, int32_t *prio) __attribute__((weak));
    const int mode = kick_on();
    int32_t prio = 0;
    uint64_t mask = 0;
    if (scePthreadGetprio && scePthreadGetprio(pthread_self(), &prio) == 0 && scePthreadGetaffinity(pthread_self(), &mask) == 0)
        kick.was_prio = prio, kick.was_mask = mask;
    if (mode == 1 || mode == 2) kick_place(1);
    fprintf(stderr, "[ps5] the driver's thread that starts the GPU's work: priority %d on processors %#llx as it was made%s "
            "(HOS_PS5_KICK=%d)\n", (int)prio, (unsigned long long)mask,
            kick.raised ? "; now the submit thread's priority, off the replay's core" : "", mode);
}
static void kick_tell(int64_t now) {
    if (!kick.told) kick.told = now;
    if (now - kick.told < 10000000000LL) return;
    kick.told = now;
    const int64_t n = kick.kicks ? kick.kicks : 1, sn = __atomic_exchange_n(&kick.submits, 0, __ATOMIC_RELAXED), m = sn ? sn : 1;
    const int64_t sns = __atomic_exchange_n(&kick.submit_ns, 0, __ATOMIC_RELAXED);
    const int64_t sw = __atomic_exchange_n(&kick.submit_worst, 0, __ATOMIC_RELAXED);
    const int cpu = kick.ns ? (int)(100 * kick.cpu_ns / kick.ns) : 0;
    static int test = -1;
    if (test < 0) { const char *d = getenv("RX_VK_DIAG"); test = d && atoi(d) != 0; }
    if (test && kick.kicks > 100)
        fprintf(stderr, "[ps5] the GPU's start calls, 10 s%s: %lld submissions, %.3f ms each (the longest %.1f); %lld suspend points, "
                "begun %.3f ms after their submission (the longest %.1f), %.3f ms each (the longest %.1f), %d %% of that on the CPU\n",
                kick.raised ? ", their thread raised" : ", their thread as it was made", (long long)sn, sns / 1e6 / m, sw / 1e6,
                (long long)kick.kicks, kick.late_ns / 1e6 / n, kick.late_worst / 1e6, kick.ns / 1e6 / n, kick.worst / 1e6, cpu);
    if (kick_on() == 2) kick_place(!kick.raised);
    else if (kick.raised && cpu > 30 && kick.ns > 1000000000LL) {   /* (it spins, a tenth of the time and more: not ahead of the game's threads) */
        kick_place(0), __atomic_store_n(&kick_mode, 3, __ATOMIC_RELAXED);
        fprintf(stderr, "[ps5] suspend points take the CPU while they wait (%d %%): their thread's priority as it was made again\n", cpu);
    }
    kick.kicks = kick.late_ns = kick.late_worst = kick.ns = kick.worst = kick.cpu_ns = 0;
}
extern void qssrStreamSubmitting(const void *description) __attribute__((weak));   /* (gpu/vk/qssr_stream.cpp, in a build with it) */
int32_t __wrap_sceAgcDriverSubmitDcb(void *description) {
    if (qssrStreamSubmitting) qssrStreamSubmitting(description);
    if (!kick_on()) return __real_sceAgcDriverSubmitDcb(description);
    const int64_t t0 = kick_now();
    const int32_t r = __real_sceAgcDriverSubmitDcb(description);
    const int64_t t1 = kick_now();
    int64_t none = 0;
    __atomic_compare_exchange_n(&kick.since, &none, t1, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
    __atomic_add_fetch(&kick.submits, 1, __ATOMIC_RELAXED), __atomic_add_fetch(&kick.submit_ns, t1 - t0, __ATOMIC_RELAXED);
    if (t1 - t0 > __atomic_load_n(&kick.submit_worst, __ATOMIC_RELAXED)) __atomic_store_n(&kick.submit_worst, t1 - t0, __ATOMIC_RELAXED);
    return r;
}
int32_t __wrap_sceAgcSuspendPoint(void) {
    if (!kick_on()) return __real_sceAgcSuspendPoint();
    kick_first();
    const int64_t c0 = kick_cpu(), since = __atomic_exchange_n(&kick.since, 0, __ATOMIC_ACQUIRE), t0 = kick_now();
    const int32_t r = __real_sceAgcSuspendPoint();
    const int64_t t1 = kick_now(), c1 = kick_cpu(), late = since ? t0 - since : 0;
    kick.kicks++, kick.ns += t1 - t0, kick.cpu_ns += c1 - c0, kick.late_ns += late;
    if (t1 - t0 > kick.worst) kick.worst = t1 - t0;
    if (late > kick.late_worst) kick.late_worst = late;
    kick_tell(t1);
    return r;
}
