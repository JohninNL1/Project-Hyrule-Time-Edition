"""A cutscene's count follows its movie's pictures (host/nn_vi.c movie_catch_up, host/nn_video.c movie_picture_out), and the caps of
30 and 60 are the screen's refreshes (nn_vi.c period_of). The functions as they are in the sources, with a movie and a clock around them.

python -I -B tests/test_movie_sync.py [--cc clang]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from srccut import between, block

HEAD = r"""
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
typedef int LONG;
typedef pthread_rwlock_t SRWLOCK;
#define SRWLOCK_INIT PTHREAD_RWLOCK_INITIALIZER
#define AcquireSRWLockExclusive(l) pthread_rwlock_wrlock(l)
#define ReleaseSRWLockExclusive(l) pthread_rwlock_unlock(l)
#define AcquireSRWLockShared(l) pthread_rwlock_rdlock(l)
#define ReleaseSRWLockShared(l) pthread_rwlock_unlock(l)
#define InterlockedIncrement(p) __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST)
#define InterlockedExchange(p, v) __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST)
#define G32(a) (*(uint32_t *)(uintptr_t)(a))
static int64_t clock_ns = 1000000000;
static int64_t hos_now_ns(void) { return clock_ns; }
static int logged;
static void hos_log(const char *f, ...) { (void)f; logged++; }
static int env_value_off(const char *e) { return !strcmp(e, "0") || !strcasecmp(e, "off"); }
typedef struct { uint32_t movie_no; int64_t first_pts; } Dec;
static int mhz = 59940;
int hos_sdl_refresh_mhz(void *w) { (void)w; return mhz; }
"""

MAIN = r"""
enum { FRAME = 16683350 };
static uint8_t player[1024];
static uint32_t count(void) { return G32((uintptr_t)player + 760); }
static void update(uint32_t n) { G32((uintptr_t)player + 760) += movie_catch_up((uintptr_t)player, n); }
int main(int argc, char **argv) {
    const int off = argc > 1 && !strcmp(argv[1], "off");
    if (off) setenv("HOS_MOVIE_SYNC", "0", 1), setenv("HOS_VI_SCREEN_RATE", "0", 1);
    /* the ending: 7343 pictures, 102 of them skipped in three places */
    Dec d = {0, 5000000000};
    int64_t shown = 0;
    uint32_t before = 0;
    for (int p = 0; p < 7343; p++) {
        if (p == 700) p += 40;
        if (p == 3000) p += 61;
        if (p == 7000) p += 1;
        movie_picture_out(&d, d.first_pts + (int64_t)p * 1000000000 / 60, p == 7342);
        update(1);
        assert(count() > before);
        if (!off) assert(count() >= (uint32_t)p);
        before = count(), shown++, clock_ns += FRAME;
    }
    assert(shown == 7343 - 102);
    assert(off ? count() == 7343 - 102 : count() == 7343);
    if (off) {
        assert(period_of(60) == 16666666 && period_of(30) == 33333333);
        puts("PASS: HOS_MOVIE_SYNC=0, HOS_VI_SCREEN_RATE=0");
        return 0;
    }
    assert(logged == 1);
    /* the movie is over: the count goes on by itself */
    clock_ns += 300000000;
    update(2);
    assert(count() == 7345);
    /* another player's count, far from this movie: left alone; one ahead of its picture too */
    d.movie_no = 0, d.first_pts = 0;
    G32((uintptr_t)player + 760) = 10;
    movie_picture_out(&d, 40000000000, 0);
    update(1);
    assert(count() == 11);
    movie_picture_out(&d, 1000000000, 0);
    G32((uintptr_t)player + 760) = 500;
    update(1);
    assert(count() == 501);
    /* two movies at once: neither */
    Dec e = {0, 0};
    G32((uintptr_t)player + 760) = 10;
    movie_picture_out(&e, 1000000000, 0);
    update(1);
    assert(count() == 11);
    clock_ns += 260000000;
    movie_picture_out(&e, 1000000000, 0);
    update(1);
    assert(count() == 60);
    /* the refreshes: a second of 60 and of 30 frames is a second of the screen */
    assert(period_of(60) == 16683350 && period_of(30) == 33366700 && period_of(120) == 8333333);
    assert(period_of(40) == 25025025);   /* (two frames of the game in three refreshes: the frames made between them stay on the screen's beat) */
    assert(fps_of(30) == 30 && fps_of(40) == 40 && fps_of(50) == 60 && fps_of(60) == 60 && fps_of(0) == 60 && fps_of(75) == 75 && fps_of(5000) == 1000);
    mhz = 120000;
    assert(period_of(60) == 16666666);
    puts("PASS: the cutscene's count and the frame period");
    return 0;
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="cc")
    a = p.parse_args()
    vi, video = (ROOT / "host/nn_vi.c").read_text(), (ROOT / "host/nn_video.c").read_text()
    code = (HEAD + between(video, "typedef struct { uint64_t dec; uint32_t movie, index;", "/* (hyrule) the host objects")
            + block(vi, "static int64_t period_of(int fps) {")
            + "\nenum { FPS_UNCAPPED = 1000 };\n" + next(l for l in vi.splitlines() if l.startswith("static int fps_of(int want)")) + "\n"
            + "\n" + block(vi, "static uint32_t movie_step(") + "\n" + block(vi, "static uint32_t movie_catch_up(") + MAIN)
    with tempfile.TemporaryDirectory() as t:
        src, exe = Path(t) / "t.c", Path(t) / "t"
        src.write_text(code)
        subprocess.run([a.cc, "-std=gnu11", "-O1", "-w", "-D__PROSPERO__", str(src), "-o", str(exe), "-lpthread"], check=True)
        subprocess.run([str(exe)], check=True, timeout=60)
        subprocess.run([str(exe), "off"], check=True, timeout=60)


if __name__ == "__main__":
    main()
