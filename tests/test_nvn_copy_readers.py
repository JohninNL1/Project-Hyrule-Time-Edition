"""A recording's copy is kept while a thread reads it (host/nvn_native.c, Longshot #4051): the copies' bookkeeping, a call and a submission
cut from their source, with the release and the free of another thread run in the middle of them.

python -I -B tests/test_nvn_copy_readers.py [path of another nvn_native.c]
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
from srccut import between, block  # noqa: E402

SOURCE = Path(sys.argv.pop()) if len(sys.argv) > 1 and sys.argv[-1].endswith(".c") else ROOT / "host/nvn_native.c"

HEAD = r"""
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "../gpu/vk/compat/hyrule_env.h"
typedef int LONG;
typedef long long LONG64;
typedef struct { uint64_t x[32]; } Ctx;
typedef pthread_rwlock_t SRWLOCK;
typedef int CRITICAL_SECTION;
#define SRWLOCK_INIT PTHREAD_RWLOCK_INITIALIZER
#define AcquireSRWLockExclusive pthread_rwlock_wrlock
#define ReleaseSRWLockExclusive pthread_rwlock_unlock
#define AcquireSRWLockShared pthread_rwlock_rdlock
#define ReleaseSRWLockShared pthread_rwlock_unlock
#define TryAcquireSRWLockExclusive(l) (!pthread_rwlock_trywrlock(l))
#define EnterCriticalSection(l) ((void)(l))
#define LeaveCriticalSection(l) ((void)(l))
#define InterlockedIncrement(p) __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST)
#define InterlockedAdd64(p, v) __atomic_add_fetch(p, v, __ATOMIC_SEQ_CST)
#define hos_log(...) ((void)0)
#define die(...) (printf(__VA_ARGS__), putchar('\n'), exit(3))
#define hos_xcalloc(n, s, what) calloc(n, s)
#define hos_xmalloc(n, what) malloc(n)
#define hos_xrealloc(p, n, what) realloc(p, n)
static void *hos_guest_range(uint64_t at, uint64_t n) { (void)at, (void)n; return NULL; }   /* (no control memory: no marks) */
static int hos_vcore_away(void) { return 0; }
static void hos_vcore_back(void) {}
static int64_t hos_now_ns(void) { return 0; }
static int busy_seconds(void) { return 0; }
static void busy_note(int64_t a, int64_t b, int p) { (void)a, (void)b, (void)p; }
void hos_renderer_wait(void) {}
typedef struct { uint64_t submits; } nvn_queue;
typedef struct { uint8_t *seg, *cur, *end; } cmd_rec;
typedef struct { uint64_t cmd_used, hw_used, last_rec; cmd_rec rec; } nvn_cmd;
/* the pool: a block let go is written over and counted */
static volatile int frees;
static void *pool_get(size_t n, unsigned *cls, const char *what) { (void)what; *cls = (unsigned)n; return malloc(n); }
static void pool_put(void *p, unsigned cls) { memset(p, 0xEE, cls); frees++; }   /* (not given to free: a late reader sees 0xEE) */
/* the replay: a push takes the next number, and `replayed` is how far it is */
static uint64_t pushed, replayed;
static void (*at_push)(void), (*at_copy)(void), (*at_resolve)(void);   /* (another thread's work, once, at that moment) */
static void run(void (**f)(void)) { void (*g)(void) = *f; *f = NULL; if (g) g(); }
static uint64_t rx_nvn_replayed(void) { return replayed; }
static uint64_t rx_nvn_pushed(void) { return pushed; }
static void rx_nvn_submit(const uint64_t *h, int n) { (void)h, (void)n; pushed++; }
static void rx_nvn_submit_q(const uint64_t *h, int n, uint64_t q) { (void)q; run(&at_push); rx_nvn_submit(h, n); }
typedef struct { int n; uint64_t h[64]; } held_submit;
static held_submit held[256];
static volatile LONG nheld;
static CRITICAL_SECTION held_cs;
static int hold_on;
static void held_init(void) {}
static uint64_t held_count(void) { return (uint64_t)nheld; }
static cmd_rec *cmd_host(nvn_cmd *o) { run(&at_copy); return &o->rec; }
static void cmd_reserve_rec(cmd_rec *r, size_t n) { (void)n; r->cur = r->seg; }
static uint8_t walked[4096];
static void resolve_deferred(uint8_t *p) { run(&at_resolve); memcpy(walked, p + 8, 8); }
#define NV(name) static void name(Ctx *c)
#define P(i) ((void *)(uintptr_t)c->x[i])
#define PN(i, n) ((void *)(uintptr_t)c->x[i])
#define U64(i) (c->x[i])
#define I(i) ((int)c->x[i])
"""

MAIN = r"""
/* a finished recording of the game's, its control memory at ctl: what EndRecording does */
static uint64_t recording(uint64_t ctl, uint64_t what) {
    const uint64_t body[4] = {0, what, what, 0};
    uint8_t *copy = flatten((const uint8_t *)body, sizeof body);
#ifdef RS_LOCKS
    if (rs_on()) {
        rs_add((copy_prefix *)copy - 1, ctl, 0);
        return (uint64_t)(uintptr_t)copy;
    }
#endif
    rec_node *n = (rec_node *)calloc(1, sizeof *n);
    n->ctl = ctl, n->copy = copy;
    AcquireSRWLockExclusive(&copy_lock);
    if (!rec_buckets) rec_buckets = (rec_node **)calloc(REC_BUCKETS, sizeof *rec_buckets);
    const unsigned b = rec_bucket(ctl);
    n->next = rec_buckets[b], rec_buckets[b] = n, ncopies++;
    live_handle_add((uint64_t)(uintptr_t)copy);
    ReleaseSRWLockExclusive(&copy_lock);
    return (uint64_t)(uintptr_t)copy;
}
static void walk(void) {
#ifdef RS_LOCKS
    if (rs_on()) return rs_collect();
#endif
    AcquireSRWLockExclusive(&copy_lock);
    free_dead_copies();
    ReleaseSRWLockExclusive(&copy_lock);
}
static void release(uint64_t lo, uint64_t hi) {
#ifdef RS_LOCKS
    if (rs_on()) return rs_release(lo, hi);
#endif
    release_copies(lo, hi);
}
static int live(uint64_t h) {
#ifdef RS_LOCKS
    if (rs_on()) return 1;   /* (its mark alone says so) */
#endif
    return live_handle_seen(h);
}
static void let_go(void) { release(0x1000, 0x1040); walk(); }   /* (AddControlMemory over it, and the next one's walk) */
static void let_go_passed(void) { let_go(); replayed = pushed; walk(); }
static nvn_queue queue;
static void submit(const uint64_t *h, int n) { Ctx c = {{(uint64_t)(uintptr_t)&queue, (uint64_t)n, (uint64_t)(uintptr_t)h}}; nvnQueueSubmitCommands(&c); }
static uint64_t called(uint64_t h) {   /* what a call copied into its caller */
    static _Thread_local uint8_t seg[4096];
    nvn_cmd o = {.rec = {seg, seg, seg + sizeof seg}};
    inline_recording(&o, h);
    uint64_t v;
    memcpy(&v, seg, 8);
    return v;
}
static uint64_t H;
static void *call_thread(void *a) { return (void *)(uintptr_t)called(*(uint64_t *)a); }
static uint64_t on_a_thread(uint64_t h) { pthread_t t; void *r; pthread_create(&t, NULL, call_thread, &h); pthread_join(t, &r); return (uint64_t)(uintptr_t)r; }
#ifdef COPY_READERS
static int slots_taken(void) { int n = 0; for (int k = 0; k < COPY_READERS; k++) n += copy_readers[k].used != 0; return n; }
static void fill(int on) { for (int k = 0; k < COPY_READERS; k++) copy_readers[k].used = on; }
static void fill_submits(int on) { for (int k = 0; k < SUBMIT_READERS; k++) submit_reading[k].used = on; }
#else
static int slots_taken(void) { return 0; }
static void fill(int on) { (void)on; }
static void fill_submits(int on) { (void)on; }
#endif
/* threads that call and submit recordings while others make, release and free them: each reads its own content or dies as a handle let go */
enum { SHARED = 64 };
static uint64_t shared[SHARED];
static volatile int stop;
static volatile long bad, reads;
static void *reader(void *a) {
    unsigned s = (unsigned)(uintptr_t)a * 7919u;
    while (!stop) {
        s = s * 1103515245u + 12345u;
        const int k = (int)(s >> 16) % SHARED;
        const uint64_t h = __atomic_load_n(&shared[k], __ATOMIC_ACQUIRE);
        copy_read_begin_test(h);
        if (live(h) && __atomic_load_n(&((const copy_prefix *)(uintptr_t)h - 1)->magic, __ATOMIC_SEQ_CST) == COPY_MAGIC) {
            for (int spin = 0; spin < (int)(s & 255); spin++) __asm__ volatile("");
            uint64_t v;
            memcpy(&v, (const uint8_t *)(uintptr_t)h + 8, 8);
            if (v >> 32 != 0xC0DE) __atomic_add_fetch(&bad, 1, __ATOMIC_RELAXED);
            __atomic_add_fetch(&reads, 1, __ATOMIC_RELAXED);
        }
        copy_read_end_test();
    }
    return NULL;
}
int main(int argc, char **argv) {
    (void)argc;
    const char *what = argv[1];
    H = recording(0x1000, 0xC0DE00000001ull);
    uint64_t v = 0;
    if (!strcmp(what, "call")) {   /* let go between a call's check and its copy */
        at_copy = let_go;
        v = called(H);
        printf("%d %llx", frees, (unsigned long long)v), walk(), printf(" %d", frees);
    } else if (!strcmp(what, "submit")) {   /* let go while a submission reads its recording: a resubmit, the replay past the first */
        submit(&H, 1), replayed = pushed;
        at_resolve = let_go;
        submit(&H, 1);
        memcpy(&v, walked, 8);
        printf("%d %llx", frees, (unsigned long long)v), walk(), printf(" %d", frees);
        replayed = pushed, walk(), printf(" %d", frees);
    } else if (!strcmp(what, "push")) {   /* released just before the push: kept until the replay passes that push, not the one before */
        submit(&H, 1), replayed = pushed;
        at_push = let_go;
        submit(&H, 1);
        printf("%d", frees), walk(), printf(" %d", frees);
        replayed = pushed, walk(), printf(" %d", frees);
    } else if (!strcmp(what, "second")) {   /* the second of a submission's two, let go while the first is read */
        const uint64_t two[2] = {recording(0x5000, 0xC0DE00000002ull), H};
        at_resolve = NULL;
        submit(two, 2), replayed = pushed;
        at_push = let_go;
        submit(two, 2);
        printf("%d", frees), walk(), printf(" %d", frees);
        replayed = pushed, walk(), printf(" %d", frees);
    } else if (!strcmp(what, "held")) {   /* HOS_NVN_HOLD=1 */
        hold_on = 1;
        submit(&H, 1), let_go(), printf("%d", frees);
        pushed = 1, nheld = 0, walk(), printf(" %d", frees);
        replayed = 1, walk(), printf(" %d", frees);
    } else if (!strcmp(what, "slots")) {   /* a thread's slot comes back as it ends */
        on_a_thread(H), printf("%d", slots_taken());
        on_a_thread(H), printf(" %d", slots_taken());
        called(H), printf(" %d", slots_taken());
    } else if (!strcmp(what, "none")) {   /* no slot, no entry: nothing goes while they read */
        fill(1), fill_submits(1);
        at_copy = let_go_passed;
        v = on_a_thread(H);
        printf("%d %llx", frees, (unsigned long long)v), walk(), printf(" %d", frees);
        H = recording(0x1000, 0xC0DE00000003ull);
        at_resolve = let_go;
        submit(&H, 1);
        printf(" %d", frees), replayed = pushed, walk(), printf(" %d", frees);
    } else if (!strcmp(what, "stress")) {
        pthread_t t[6];
        for (int k = 0; k < SHARED; k++) shared[k] = recording(0x100000ull * (uint64_t)(k + 1), 0xC0DE00000000ull + (uint64_t)k);
        for (uintptr_t k = 0; k < 6; k++) pthread_create(&t[k], NULL, reader, (void *)(k + 1));
        /* (on a busy machine the threads start late: go on until they have read enough to count) */
        for (int round = 0; round < 60000 || (reads < 20000 && round < 100000000); round++) {
            const int k = round % SHARED;
            const uint64_t ctl = 0x100000ull * (uint64_t)(k + 1);
            release(ctl, ctl + 64);
            __atomic_store_n(&shared[k], recording(ctl, 0xC0DE00000000ull + (uint64_t)k), __ATOMIC_RELEASE);
        }
        stop = 1;
        for (int k = 0; k < 6; k++) pthread_join(t[k], NULL);
        printf("%s %s %s", bad ? "bad reads" : "good", reads ? "read" : "no reads", frees > 1000 ? "freed" : "kept");
    } else if (!strcmp(what, "ranges")) {   /* what a release takes, against every copy looked at: small and large ranges, many threads' worth */
        enum { N = 4000 };
        static uint64_t at[N], h[N];
        unsigned s = 1;
        long wrong = 0, gone = 0;
        for (int k = 0; k < N; k++) s = s * 1103515245u + 12345u, at[k] = ((uint64_t)(s >> 4) % 0x40000) * 64 + ((uint64_t)(k & 3) << 32), h[k] = recording(at[k], 1);
        for (int round = 0; round < 400; round++) {
            s = s * 1103515245u + 12345u;
            const uint64_t lo = ((uint64_t)(s >> 4) % 0x40000) * 64 + ((uint64_t)(round & 3) << 32);
            const uint64_t hi = round == 399 ? ~0ull : lo + (round % 7 ? 0x1000ull << (round % 5) : round % 2 ? 64 : 0x100000);
            release(round == 399 ? 0 : lo, hi);
            for (int k = 0; k < N; k++) {
                if (!h[k]) continue;
                const int taken = ((copy_prefix *)(uintptr_t)h[k] - 1)->magic != COPY_MAGIC, inside = at[k] < hi && (round == 399 || at[k] >= lo);
                wrong += taken != inside;
                if (taken) h[k] = 0, gone++;
            }
        }
        for (int k = 0; k < 100; k++) walk();   /* (a hundred at a time) */
        printf("%ld wrong, %ld of %d taken, %d freed", wrong, gone, N, frees - 1);   /* (H too) */
    }
    return 0;
}
"""


class CopyReaders(unittest.TestCase):
    locks = "1"   # (HOS_NVN_REC_LOCKS: the lists by page, each with a lock of 64)

    @classmethod
    def setUpClass(cls):
        cc = shutil.which("clang") or shutil.which("gcc")
        if not cc or os.name == "nt":
            raise unittest.SkipTest("no C compiler with POSIX threads")
        text = SOURCE.read_text(encoding="utf-8")
        named = "static void copy_read_begin(uint64_t h) {" in text
        parts = [HEAD, between(text, "typedef struct rec_node {", "NV(nvnCommandBufferAddControlMemory) {"),
                 block(text, "static uint8_t *flatten(const uint8_t *p, size_t n) {"),
                 block(text, "static void check_handle(uint64_t h) {"),
                 block(text, "static void inline_recording(nvn_cmd *o, uint64_t h) {"),
                 block(text, "NV(nvnQueueSubmitCommands) {"),
                 "#define copy_read_begin_test(h) %s" % ("copy_read_begin(h)" if named else "((void)0)"),
                 "#define copy_read_end_test() %s" % ("copy_read_end()" if named else "((void)0)")]
        cls.tmp = tempfile.TemporaryDirectory(prefix="hyrule-readers-")
        src, cls.binary = Path(cls.tmp.name) / "readers.c", Path(cls.tmp.name) / "readers.exe"
        src.write_text("\n".join(parts) + MAIN, encoding="utf-8")
        build = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-O2", "-pthread", "-I",
                                str(ROOT / "host"), str(src), "-o", str(cls.binary)], text=True, capture_output=True)
        if build.returncode:
            raise AssertionError(build.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def case(self, name, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
        full.update({"HOS_NVN_REC_LOCKS": self.locks, **env})
        run = subprocess.run([str(self.binary), name], text=True, capture_output=True, timeout=120, env=full)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    # (each line: the blocks let go after each step)
    def test_a_call(self):
        self.assertEqual(self.case("call"), "0 c0de00000001 1")

    def test_a_submission(self):
        self.assertEqual(self.case("submit"), "0 c0de00000001 0 1")

    def test_a_release_before_the_push(self):
        self.assertEqual(self.case("push"), "0 0 1")

    def test_every_handle_of_a_submission(self):
        self.assertEqual(self.case("second"), "0 0 1")

    def test_a_held_submission(self):
        self.assertEqual(self.case("held"), "0 0 1")

    def test_a_threads_slot_comes_back(self):
        self.assertEqual(self.case("slots"), "0 0 1")

    def test_no_slot_left(self):
        self.assertEqual(self.case("none"), "0 c0de00000001 1 1 2")

    def test_threads(self):
        self.assertEqual(self.case("stress"), "good read freed")

    def test_what_a_release_takes(self):
        self.assertEqual(self.case("ranges"), "0 wrong, 4000 of 4000 taken, 4000 freed")

    def test_switched_off(self):
        self.assertEqual(self.case("call", HOS_NVN_COPY_READERS="0"), "1 eeeeeeeeeeeeeeee 1", "as before: let go, and written over")


class OneLock(CopyReaders):
    locks = "0"


if __name__ == "__main__":
    unittest.main()
