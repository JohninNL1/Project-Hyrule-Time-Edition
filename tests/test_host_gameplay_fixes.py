"""Fixes of the host's side of the game, each function cut from its source and run with stand-ins: Longshot #2457 (hos_thread_of on
a ThreadType used again), #3447 (the log's two locks), #4387 (a stall kept out of the real-time step's mean), #3959 (nn::crypto's random bytes), #3450 (the
button prompts' font not written again when it is the same). Each with its switch unset and off, where it has one.

python -I -B tests/test_host_gameplay_fixes.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
from srccut import between, block  # noqa: E402


def source(name):
    return (ROOT / name).read_text(encoding="utf-8")


def compiler():
    return shutil.which("clang") or shutil.which("gcc")


HEAD = r"""
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../gpu/vk/compat/hyrule_env.h"
typedef int LONG;
"""


class HostCase(unittest.TestCase):
    def setUp(self):
        if not compiler():
            self.skipTest("no C compiler")

    def run_c(self, program, cwd=None, **env):
        """The program's output with those switches set, the others unset"""
        with tempfile.TemporaryDirectory(prefix="hyrule-host-") as tmp:
            src, binary = Path(tmp) / "fix.c", Path(tmp) / "fix.exe"
            src.write_text(HEAD + program, encoding="utf-8")
            build = subprocess.run([compiler(), "-std=gnu11", "-Wall", "-Wno-unused-function", "-O1", "-I", str(ROOT / "host"),
                                    str(src), "-o", str(binary), "-lm"], text=True, capture_output=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            full = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
            full.update(env)
            run = subprocess.run([str(binary)], text=True, capture_output=True, timeout=30, env=full, cwd=cwd or tmp)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            return run.stdout


class ThreadTests(HostCase):
    def test_the_newest_thread_answers(self):
        out = self.run_c(r"""
typedef struct { uint64_t guest_tt; long long id; } HosThread;
static int threads_lock, nthreads;
static HosThread *threads[8];
#define AcquireSRWLockShared(l) ((void)(l))
#define ReleaseSRWLockShared(l) ((void)(l))
""" + block(source("host/hos_thread.c"), "HosThread *hos_thread_of(uint64_t guest_tt) {") + r"""
int main(void) {
    HosThread a = {0x100, 3}, b = {0x200, 9}, d = {0x100, 7}, e = {0x100, 5};
    threads[0] = &a, threads[1] = &d, threads[2] = &b, threads[3] = &e, nthreads = 4;
    printf("%lld %lld %d", hos_thread_of(0x100)->id, hos_thread_of(0x200)->id, hos_thread_of(0x300) == NULL);
    return 0;
}
""")
        self.assertEqual(out, "7 9 1")


class LogTests(HostCase):
    def test_one_lock_order(self):
        """The writer (Windows' log_main) and a flush take the log's two locks in one order: one that waits for the write lock with
        the queue's held stops the program here, as two threads did that each held the lock the other wanted"""
        host = source("host/hos_thread.c")
        out = self.run_c(r"""
#include <setjmp.h>
typedef unsigned DWORD;
typedef unsigned long long ULONGLONG;
typedef int SRWLOCK;
#define WINAPI
#define INFINITE 0xffffffffu
#define LOG_BATCH_FULL 4
static SRWLOCK log_lock, log_write_lock;
static int log_cv, log_count, log_async = 1, writes, waits, lines;
static volatile DWORD log_writer;
static ULONGLONG clock_ms;
static jmp_buf done;
static void AcquireSRWLockExclusive(SRWLOCK *l) {
    if (*l) abort();
    if (l == &log_write_lock && log_lock) printf("the write lock waited for with the queue's held\n"), exit(1);
    *l = 1;
}
static void ReleaseSRWLockExclusive(SRWLOCK *l) { if (!*l) abort(); *l = 0; }
static int SleepConditionVariableSRW(int *cv, SRWLOCK *l, DWORD ms, int f) {
    (void)cv, (void)f;
    if (l != &log_lock || !*l) abort();
    if (ms == INFINITE && waits++ >= 2) longjmp(done, 1);
    log_count++, clock_ms += 5;
    return 1;
}
static ULONGLONG GetTickCount64(void) { return clock_ms; }
static DWORD GetCurrentThreadId(void) { return 7; }
static DWORD log_batch_ms(void) { return 10; }
static void log_drain_raw(void) {}
static int log_take_locked(char **out) { (void)out; if (!log_lock || !log_write_lock) abort(); const int n = log_count; log_count = 0; return n; }
static void log_write(char **batch, int n) { (void)batch; if (log_lock || !log_write_lock) abort(); writes++, lines += n; }
""" + block(host, "static DWORD WINAPI log_main(void *p) {") + "\n" + block(host, "static void log_flush(void) {", unique=False) + r"""
int main(void) {
    log_count = 2, log_flush();
    if (!setjmp(done)) log_main(NULL);
    printf("%d %d", writes, lines);
    return 0;
}
""")
        self.assertRegex(out, r"^3 \d+$")   # (the flush's write and two of the writer's)


class MutexIndexTests(HostCase):
    def test_a_key_that_is_no_address(self):
        """HOS_MUTEX_IX reads the guest's memory at the mutex: a key outside the game's addresses goes to the hash look-up"""
        host = source("host/nn_os_sync.c")
        out = self.run_c(r"""
typedef struct { int by; } Obj;
enum { K_MUTEX = 1, K_EVENT };
static int obj_cache_due;
static Obj by_index = {1}, by_hash = {2};
static void hos_vcore_checkpoint(void) {}
static void obj_cache_flush(void) {}
static int mx_ix_on(void) { return 1; }
static Obj *obj_mutex_ix(uint64_t key) { if (key < 0x100000 || key + 12 > 1ULL << 39) abort(); return &by_index; }
static Obj *obj_nockpt(uint64_t key, int kind) { (void)key, (void)kind; return &by_hash; }
""" + between(host, "static inline int mx_ix_valid(", "static Obj *obj(uint64_t key, int kind) {") +
                         block(host, "static Obj *obj(uint64_t key, int kind) {") + r"""
int main(void) {
    static const uint64_t keys[] = {0, 0x10, 0xfffff, 0x100000, 0x80000000, (1ULL << 39) - 0x101, (1ULL << 39) - 0x100, 1ULL << 39, ~0ULL};
    for (unsigned i = 0; i < sizeof keys / sizeof *keys; i++) printf("%d", obj(keys[i], K_MUTEX)->by);
    printf(" %d", obj(0x80000000, K_EVENT)->by);
    return 0;
}
""")
        self.assertEqual(out, "222111222 2")
        self.assertIn("if (mx_ix_valid(ARG(0)) && mx_ix_on())", host)   # (FinalizeMutex writes the same word)


class StepTests(HostCase):
    def steps(self, frames, apart):
        """[(the step in ms, whether it is a stall's)] of frames [(ms, cap)]"""
        host = source("host/nn_vi.c")
        out = self.run_c(between(host, "typedef struct { double samples[5];", "static double step_mean(") +
                         block(host, "static double step_mean(") + r"""
int main(void) {
    static const double frames[][2] = {%s};
    StepMean m = {{0}};
    for (unsigned i = 0; i < sizeof frames / sizeof *frames; i++) {
        int stall;
        const double step = step_mean(&m, frames[i][0] / 1000, 5, (int)frames[i][1], %d, &stall);
        printf("%%.6f %%d\n", step * 1000, stall);
    }
    return 0;
}
""" % (", ".join("{%r, %d}" % f for f in frames), apart))
        return [(float(a), int(b)) for a, b in (line.split() for line in out.splitlines())]

    def test_a_stall_is_a_step_of_its_own(self):
        frames = [(8.0, 120)] * 6 + [(240.0, 120)] + [(8.0, 120)] * 5
        steps = self.steps(frames, 1)
        self.assertEqual([s for _, s in steps], [0] * 6 + [1] + [0] * 5)
        for i, (ms, stall) in enumerate(steps):
            self.assertAlmostEqual(ms, 4000 / 60 if stall else 8.0, places=4, msg=i)
        before = self.steps(frames, 0)   # (HOS_REALTIME_STALL=0: the four frames after it catch up)
        self.assertEqual([s for _, s in before], [0] * 12)
        self.assertAlmostEqual(before[7][0], (240 + 4 * 8) / 5, places=4)

    def test_a_cap_change_starts_the_mean_again(self):
        frames = [(16.0, 60)] * 5 + [(4.0, 240)] * 3
        self.assertAlmostEqual(self.steps(frames, 1)[5][0], 4.0, places=4)
        self.assertAlmostEqual(self.steps(frames, 0)[5][0], (4 * 16 + 4) / 5, places=4)

    def test_the_mean_of_play(self):   # (frames up to the longest step: the mean of the last five, the same either way)
        frames = [(ms, 120) for ms in (16.0, 33.0, 16.0, 50.0, 66.0, 20.0, 16.0)]
        self.assertEqual(self.steps(frames, 1), self.steps(frames, 0))
        self.assertAlmostEqual(self.steps(frames, 1)[6][0], (16 + 50 + 66 + 20 + 16) / 5, places=4)

    def test_the_debt_waits_through_a_stall(self):
        host = source("host/nn_vi.c")
        step = block(host, "static void realtime_step(int64_t now) {")
        self.assertIn("double frame_carry = timed || stall ? 0 : carry;", step)
        self.assertIn("if (!stall || timed) carry = timed ? 0 : frame_carry;", step)
        self.assertIn('getenv("HOS_REALTIME_STALL")', step)


class RandomTests(HostCase):
    HOOK = "ENTRY_HOOK_SYM(_ZN2nn6crypto36GenerateCryptographicallyRandomBytesEPvm) {"
    PROGRAM = r"""
#include <sys/types.h>
typedef struct { uint64_t x[32]; } Ctx;
#define WINDOW 0x10000u
static uint8_t window[WINDOW];
#define ARG(n) (c->x[n])
#define GP(a) ((void *)((uintptr_t)window + (uint64_t)(a)))
#define HOS_SPACE_END WINDOW
#define ENTRY_HOOK_SYM(sym) int entry_sym_##sym(Ctx *c)
static uint64_t marks, mark_n;
#define HOS_WRITTEN(p, n) (marks++, mark_n = (n))
static long fail_after = -1;
static int calls;
static int hos_random_bytes(void *out, size_t n) {   /* (a pattern; fails after fail_after bytes) */
    calls++;
    const size_t k = fail_after < 0 ? n : (size_t)fail_after;
    for (size_t i = 0; i < k; i++) ((uint8_t *)out)[i] = (uint8_t)(i & 0x7f);
    return fail_after < 0;
}
%s
%s
static void ask(uint64_t out, uint64_t n) {
    Ctx c = {{0}};
    memset(window, 0xee, sizeof window), marks = mark_n = 0, calls = 0;
    c.x[0] = out, c.x[1] = n;
    const int did = entry_sym__ZN2nn6crypto36GenerateCryptographicallyRandomBytesEPvm(&c);
    int wrote = 0;
    for (uint32_t i = 0; i < WINDOW; i++) wrote += window[i] != 0xee;
    printf("%%d %%d %%d %%d %%d\n", did, calls, (int)marks, (int)mark_n, wrote);
}
int main(void) {
    ask(0x1000, 32), ask(WINDOW - 16, 16), ask(0x1000, 0);
    ask(WINDOW, 16), ask(WINDOW - 8, 16), ask(~0ull, 16), ask(WINDOW - 8, ~0ull);
    fail_after = 5;
    ask(0x2000, 32);
    return 0;
}
"""

    def test_the_hook(self):
        program = self.PROGRAM % (block(source("host/hos.h"), "static inline void *hos_guest_range(uint64_t a, uint64_t n) {"),
                                  block(source("host/nn_applet.c"), self.HOOK))
        self.assertEqual(self.run_c(program).splitlines(), ["1 1 1 32 32", "1 1 1 16 16", "1 0 0 0 0"] + ["0 0 0 0 0"] * 4 +
                         ["0 1 1 32 5"])   # (a part written: the whole range marked, and the SDK's own runs)
        self.assertEqual(set(self.run_c(program, HOS_GUEST_CSRNG="1").splitlines()), {"0 0 0 0 0"})

    @unittest.skipUnless(sys.platform.startswith("linux"), "the generator of the Linux build")
    def test_the_generator(self):
        host = source("host/hos_report_run.c")
        out = self.run_c("#include <sched.h>\n#include <sys/random.h>\n" + block(host, "int hos_random_bytes(void *out, size_t n) {") + "\n" +
                         block(host, "const char *hos_report_run_id(void) {") + r"""
int main(void) {
    unsigned char a[1026], b[1024];
    memset(a, 0, sizeof a);
    printf("%d %d %d ", hos_random_bytes(a, 0), hos_random_bytes(a + 1, 1024), hos_random_bytes(b, 1024));
    printf("%d %d ", !a[0] && !a[1025], memcmp(a + 1, b, 1024) != 0);
    printf("%s %d", hos_report_run_id(), hos_report_run_id() == hos_report_run_id());
    return 0;
}
""")
        self.assertRegex(out, r"^1 1 1 1 1 [0-9a-f]{32} 1$")


class PromptFontTests(HostCase):
    PROGRAM = r"""
#include <sys/stat.h>
#include <unistd.h>
#define MAX_PATH 260
#define MOVEFILE_REPLACE_EXISTING 1
static int fail_move, moves;
static int MoveFileExA(const char *from, const char *to, int flags) { (void)flags; moves++; return !fail_move && !rename(from, to); }
static int DeleteFileA(const char *path) { return !unlink(path); }
static void wr32le(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> 8 * i); }
%s
static uint8_t data[300000];
static long length(const char *path) { struct stat st; return stat(path, &st) ? -1 : (long)st.st_size; }
static void go(size_t n) {
    moves = 0;
    const int ok = write_zstd_raw("font.zs", data, n);
    printf("%%d %%d %%ld %%d %%d\n", ok, moves, length("font.zs"), zstd_raw_same("font.zs", data, n), length("font.zs.tmp") >= 0);
}
static void spoil(long at) {
    FILE *f = fopen("font.zs", "r+b");
    fseek(f, at, SEEK_SET);
    const int was = fgetc(f);
    fseek(f, at, SEEK_SET);
    fputc(was ^ 1, f);
    fclose(f);
}
int main(void) {
    for (size_t i = 0; i < sizeof data; i++) data[i] = (uint8_t)(i * 31 >> 3);
    go(sizeof data);                    /* the first start */
    go(sizeof data);                    /* the same */
    data[200000] ^= 1, go(sizeof data); /* another font */
    spoil(150000), go(sizeof data);     /* a damaged byte, a damaged block's header, a longer file */
    spoil(10), go(sizeof data);
    { FILE *f = fopen("font.zs", "ab"); fputc(0, f); fclose(f); }
    go(sizeof data);
    go(131072), go(0), go(0);           /* one whole block, none */
    fail_move = 1, go(1000);            /* it cannot be moved over: the last good file stays, nothing beside it */
    return 0;
}
"""

    def test_written_only_when_it_differs(self):
        host = source("host/prompts.c")
        program = self.PROGRAM % "\n".join(block(host, m) for m in (
            "static void zstd_head(", "static void zstd_block_head(", "static int zstd_block(FILE", "static int zstd_raw_same(",
            "static int write_zstd_raw("))
        n = 300000 + 10 + 3 * 3
        with tempfile.TemporaryDirectory(prefix="hyrule-prompts-") as tmp:
            rows = [tuple(int(v) for v in line.split()) for line in self.run_c(program, cwd=tmp).splitlines()]
        self.assertEqual(rows, [(1, 1, n, 1, 0), (1, 0, n, 1, 0), (1, 1, n, 1, 0), (1, 1, n, 1, 0), (1, 1, n, 1, 0), (1, 1, n, 1, 0),
                                (1, 1, 131072 + 13, 1, 0), (1, 1, 13, 1, 0), (1, 0, 13, 1, 0), (0, 1, 13, 0, 0)])
        with tempfile.TemporaryDirectory(prefix="hyrule-prompts-") as tmp:
            rows = [line.split() for line in self.run_c(program, cwd=tmp, HOS_PROMPTS_KEEP="0").splitlines()]
        self.assertEqual({r[1] for r in rows}, {"1"})   # (written every time)


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=1))
