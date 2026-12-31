/* (after Longshot Oberon's D1, D2 and R4: its host/game_turbo6.c) The game's frame without its waits for the GPU: what its lifted code asks at the places
   nx2/oot_patches.py patch_console_order names. gpu/vk/console_order.h has the frame, gpu/vk/vk_replay.cpp ("the frame loop in the console's order") the
   renderer's side, gpu/vk/vk_api.h (CO_HOOK_*) what is between them. With hos_co_mode 0, as it is unless RX_VK_TURBO=1, RX_VK_OVERLAP2=4 and one of these is set, every
   place runs the instruction it had and nothing here is called but hos_co_depth_pick, which then gives the answer the place had before.

   D1, RX_VK_CO_NOWAIT=1. At a frame's end the game's main thread runs what may change only while the GPU is idle, and reads some of the GPU's
   results of the frame before there, each a wait: that frame is still being drawn. Not read any more, but:
   - the visible counts of glows and flares (per object a slot a frame, read, turned into 0..1, set to zero): the object's slot of the frame before
     that, which is done; this one is read, and set to zero, a frame later;
   - the block the GPU gathers the sky's light in (0x90 bytes, never read, reset each frame): reset on the GPU, in the commands of the frame that is about
     to go, where the game's own store would change it under the frame still being drawn.
   The exposure's sums are waited for as before: Oberon reads them from copies of its own (MT1, MT2), which are not here, and a sum set to zero while the
   GPU adds to it is counted twice. Their places are in the lift all the same (CO_MODE_SUMS, never on), so that they need no new translation.
   D2, RX_VK_CO_LATE=1. The wait for the GPU, right after the main thread's signal else, where the frame first writes what the GPU may still read: the
   heads of five functions (the actors' last update, the draw step, the culling, the per-draw blocks). A page written before those that the GPU was still
   reading is learned and bound as a copy, but only after it was seen once: that frame may have read it half written.
   R4, RX_VK_CO_DEPTH_OLD=1. The light update reads a record the GPU makes each frame, of the frame before when the GPU is that far, else of the one
   before that. Which of the two it got changed with the GPU's timing; always the older, whole one then. */
#include "hos.h"
#include "../gpu/vk/vk_api.h"

#include <stdint.h>
#include <string.h>

int hos_nvn_main_thread(void);                              /* nvn_native.c */
int hos_oot_light_late(uint32_t stamp, uint32_t want);      /* oot_light_stamp.c */

/* read by the lifted code: what is on (CO_MODE_*), and 1 while the main thread has signalled and still owes its wait (D2) */
volatile int hos_co_mode __attribute__((aligned(64)));
volatile int hos_co_owed;

/* ---- D2 ---- */
static uint32_t signals;   /* (the main thread's: one a frame, or a few) */
/* (nvnEventSignal, any thread, after the signal) */
void hos_co_signalled(void) {
    static int known;
    if (!__atomic_load_n(&known, __ATOMIC_ACQUIRE)) {
        const int64_t v = mkwvk_co_hook(CO_HOOK_MODE, 0, 0);
        if (v < 0) return;   /* (no renderer yet) */
        if (!__atomic_exchange_n(&known, 1, __ATOMIC_ACQ_REL) && v) {
            hos_log("co: a frame's end %s; the wait for the GPU %s; a light's record %s (D1, D2, R4)",
                    v & CO_MODE_NOWAIT ? "without waits for the glows' counts and the sky light's block" : "waits for its GPU results",
                    v & CO_MODE_LATE ? "where the frame first writes what the GPU reads" : "right after the signal",
                    v & CO_MODE_DEPTH_OLD ? "always of the frame before last" : "the newest that is done");
            __atomic_store_n(&hos_co_mode, (int)v, __ATOMIC_RELEASE);
        }
    }
    const int m = hos_co_mode;
    if (!m || !hos_nvn_main_thread()) return;
    __atomic_add_fetch(&signals, 1, __ATOMIC_RELAXED);
    if ((m & CO_MODE_LATE) && mkwvk_co_hook(CO_HOOK_OWED, 0, 0) > 0) __atomic_store_n(&hos_co_owed, 1, __ATOMIC_RELEASE);
}
/* (the heads of the functions that write what the GPU may still read, while hos_co_owed) */
void hos_co_pay_at(int place) {
    mkwvk_co_hook(CO_HOOK_PAY, (uint64_t)place, 0);
    __atomic_store_n(&hos_co_owed, 0, __ATOMIC_RELEASE);
}
/* the pages marked as written in the ranges, `most` at most, and the marks left for the next collection: what the game wrote since its signal
   (gpu/vk/vk_memory.cpp memory_co_peek) */
int64_t hos_co_peek_written(const uint64_t (*ranges)[2], int n, uint32_t *pages, int64_t most) {
    int64_t got = 0;
    for (int r = 0; r < n && got < most; r++) {
        const uint64_t limit = hos_guest_size(), hi = ranges[r][1] < limit ? ranges[r][1] : limit;
        uint64_t end = (hi + 4095) >> 12;
        if (end > A64_DIRTY_PAGES) end = A64_DIRTY_PAGES;
        for (uint64_t p = ranges[r][0] >> 12; p < end && got < most;) {
            if (!(p & 7) && p + 8 <= end) {   /* (eight pages a load while none is marked) */
                uint64_t w;
                memcpy(&w, &a64_dirty[p], 8);
                if (!w) {
                    p += 8;
                    continue;
                }
            }
            if (__atomic_load_n(&a64_dirty[p], __ATOMIC_RELAXED)) pages[got++] = (uint32_t)p;
            p++;
        }
    }
    return got;
}

/* ---- D1: the reads that go ---- */
/* (nvnMemoryPoolInvalidateMappedRange) whether the read this call is for no longer waits: its return address in the game */
int hos_co_quiet_read(uint64_t lr) {
    if (!(hos_co_mode & CO_MODE_NOWAIT)) return 0;
    return lr == 0x80354174ULL       /* a visible count (hos_co_count_take) */
           || lr == 0x80357cc8ULL    /* the sky light's block, before the reset (hos_co_reset_at) */
           || lr == 0x80357d10ULL;   /* and after it */
}

/* The slots of an object whose count the GPU had not written when it was read: read the next time. By the object's address. One not looked at for
   GONE signals may be another object by then, and the slot it left another's memory: forgotten, not read and not set to zero. One not looked at for OLD
   gives its place to a new object where there is no free one */
#define COUNTS 1024
#define COUNTS_NEAR 32
#define COUNTS_GONE 16
#define COUNTS_OLD 512
typedef struct {
    uint64_t object;   /* (0: free) */
    uint64_t slot;     /* (the slot left to be read, 0: none) */
    uint32_t last;     /* (the count last given, as its float's bits) */
    uint32_t used;     /* (signals, when it was last looked at) */
} count_left;
static count_left counts[COUNTS];
static __thread int left_as_it_is;
static count_left *count_of(uint64_t object) {
    const uint32_t now = __atomic_load_n(&signals, __ATOMIC_RELAXED);
    for (int tries = 0; tries < 4; tries++) {
        uint32_t h = (uint32_t)((object >> 4) * 0x9E3779B1u) >> 22, most = COUNTS_OLD;
        count_left *place = NULL;
        uint64_t was = 0;
        for (int i = 0; i < COUNTS_NEAR; i++, h = (h + 1) & (COUNTS - 1)) {
            count_left *o = &counts[h];
            const uint64_t have = __atomic_load_n(&o->object, __ATOMIC_ACQUIRE);
            const uint32_t age = now - __atomic_load_n(&o->used, __ATOMIC_RELAXED);
            if (have == object) {
                if (age > COUNTS_GONE) o->slot = 0, o->last = 0;
                __atomic_store_n(&o->used, now, __ATOMIC_RELAXED);
                return o;
            }
            if (!have) {
                place = o, was = 0;
                break;
            }
            if ((int32_t)age >= (int32_t)most) most = age, place = o, was = have;
        }
        if (!place) return NULL;   /* (all in use: read where it is, as it is) */
        __atomic_store_n(&place->used, now, __ATOMIC_RELAXED);   /* (first: nobody else takes it for an old one then) */
        if (__atomic_compare_exchange_n(&place->object, &was, object, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            place->slot = 0, place->last = 0;
            return place;
        }
    }
    return NULL;
}
static uint32_t word_at(uint64_t at) {
    uint32_t v;
    memcpy(&v, GP(at), 4);
    return v;
}
static void zero_at(uint64_t at) {
    const uint32_t v = 0;
    memcpy(GP(at), &v, 4);
    HOS_WRITTEN(GP(at), 4);   /* (as the game's own store there marks its page) */
}
static volatile long long st_counts, st_counts_late;
/* The count of object, whose slot of this frame is at at: the float's bits. Its slot's own when the GPU has written it; else the one left the last
   time, which it has by now, and this one is left until then (hos_co_count_left: not set to zero either) */
uint32_t hos_co_count_take(uint64_t at, uint64_t object) {
    left_as_it_is = 0;
    count_left *o = count_of(object);
    const long long n = __atomic_add_fetch(&st_counts, 1, __ATOMIC_RELAXED);
    uint32_t v;
    if (!o || mkwvk_co_hook(CO_HOOK_PENDING, at & ~63ULL, 64) <= 0) {
        v = word_at(at);
        if (o && o->slot) {   /* (the one left is older than this: gone past, and set to zero for the frame that uses it next) */
            if (o->slot != at) zero_at(o->slot);
            o->slot = 0;
        }
    } else {
        __atomic_add_fetch(&st_counts_late, 1, __ATOMIC_RELAXED);
        v = o->last;
        if (o->slot && o->slot != at) v = word_at(o->slot), zero_at(o->slot);
        o->slot = at, left_as_it_is = 1;
    }
    if (o) o->last = v;
    if (n % 60000 == 0) hos_log("co: %lld visible counts read, %lld of them a frame older than their slot's (D1)", n, st_counts_late);
    return v;
}
/* (and the zero the game stores after it: 1, not now) */
int hos_co_count_left(void) {
    const int left = left_as_it_is;
    left_as_it_is = 0;
    return left;
}

/* The sky light's block, at at, is about to be reset: where the game is to write it instead (at itself: there) */
static uint64_t reset_shadow;
static __thread uint64_t reset_real;
uint64_t hos_co_reset_at(uint64_t at) {
    reset_real = 0;
    if (!at) return at;
    uint64_t s = __atomic_load_n(&reset_shadow, __ATOMIC_ACQUIRE);
    if (!s) {
        s = hos_region_alloc(0x10000, 0x10000);
        if (!s) return at;
        memset(GP(s), 0, 0x1000);
        __atomic_store_n(&reset_shadow, s, __ATOMIC_RELEASE);
    }
    reset_real = at;
    return s;
}
/* (written) */
void hos_co_reset_done(void) {
    if (!reset_real) return;
    if (mkwvk_co_hook(CO_HOOK_RESET, reset_real, reset_shadow) <= 0) {   /* (not taken: as the game's own stores) */
        memcpy(GP(reset_real), GP(reset_shadow), CO_RESET_BYTES);
        HOS_WRITTEN(GP(reset_real), CO_RESET_BYTES);
    }
    reset_real = 0;
}

/* ---- the exposure's sums (Oberon's MT2): only the places in the lift, never asked here (CO_MODE_SUMS) ---- */
uint64_t hos_co_sums_read(uint64_t at) { return at; }
uint64_t hos_co_sums_zero(uint64_t at) { return at; }

/* ---- R4: a light's record ---- */
/* The light update has two of them, by frame: it takes the one the frame before made (taken: its stamp is that frame's), else the one before that.
   Whether it takes the first. object: the view's, block: the first record, want: the stamp it must have. Off: the frame-late test alone, as it was
   (oot_light_stamp.c) */
int hos_co_depth_pick(uint64_t object, uint64_t block, uint32_t stamp, uint32_t want, int taken) {
    if (!(hos_co_mode & CO_MODE_DEPTH_OLD)) return taken ? taken : hos_oot_light_late(stamp, want);
    static struct { uint64_t object, block; } seen[64];
    static volatile long long n, older;
    const uint32_t h = (uint32_t)((object >> 5) * 0x9E3779B1u) >> 26;
    /* (one thread has a view at a time; two views on one entry: the other block is not known then, and the game's own choice stands) */
    const uint64_t other = seen[h].object == object ? seen[h].block : 0;
    seen[h].object = object, seen[h].block = block;
    const long long k = __atomic_add_fetch(&n, 1, __ATOMIC_RELAXED);
    int use = taken ? taken : hos_oot_light_late(stamp, want);
    if (taken && other && other != block && word_at(other + 0x1540) == want - 1) {
        use = 0;   /* (the other is of the frame before last, whole: the game's second choice) */
        __atomic_add_fetch(&older, 1, __ATOMIC_RELAXED);
    }
    if (k % 20000 == 0) hos_log("co: a light's record: %lld reads, %lld of them of the frame before last instead of the one just made (R4)", k, older);
    return use;
}
