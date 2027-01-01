"""HD rumble on the DualSense (host/ps5/haptics.c): the real code against a stand-in for the console's vibration port. Each side's two tones come out on that
side at their pitch, without clicks; a rumble nobody renews fades; silence is not sent for long; the menu's row works at once; and every failure gives the
rumble back to the two motors. No console or game needed."""
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
thread_check = runpy.run_path(str(ROOT / "tests/thread_check.py"))["flags"]
FIXTURE = r'''
#include <math.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "ps5/haptics.h"
#include "../gpu/vk/vk_api.h"
static int row = 1, refuse_port, refuse_mode, opens, closes, stops;
static atomic_int has_pad = 1, mode = 2, fail_out, grains, blocked;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
#define TAPE (48000 * 40)
static int16_t tape[2][TAPE]; static int taped;
void say(const char *f, ...) { (void)f; }
int rx_option(int id, int otherwise) { return id == HOS_OPT_PAD_HD_RUMBLE ? row : otherwise; }
static bool known;   /* (a controller that is gone keeps its handle: host/ps5/platform.c) */
bool pad_player_ids(int p, int32_t *u, int32_t *h) { known |= has_pad != 0; if (p || !known) return false; *u = 1234, *h = 9; return true; }
uint32_t pad_players(void) { return has_pad ? 1 : 0; }
int sceAudioOutInit(void) { return (int)0x8026000e; }
int32_t sceAudioOutOpen(int32_t user, int32_t type, int32_t index, uint32_t grain, uint32_t rate, uint32_t param) {
    if (user != 1234 || type != 10 || index || grain != 256 || rate != 48000 || param != 1) abort();
    opens++;
    return refuse_port ? (int32_t)0x80260001 : 7;
}
int sceAudioOutClose(int32_t p) { if (p != 7) abort(); closes++; return 0; }
int sceAudioOutOutput(int32_t p, const void *s) {
    if (p != 7) abort();
    while (blocked) usleep(1000);
    if (fail_out) return (int)0x80260003;
    if (s) {
        pthread_mutex_lock(&lock);
        for (int i = 0; i < 256 && taped < TAPE; i++, taped++) tape[0][taped] = ((const int16_t *)s)[2 * i], tape[1][taped] = ((const int16_t *)s)[2 * i + 1];
        pthread_mutex_unlock(&lock);
        grains++;
    }
    usleep(400);
    return 0;
}
int scePadSetVibrationMode(int32_t h, int32_t m) { if (h != 9) abort(); if (m == 1 && refuse_mode) return -1; mode = m; return 0; }
int scePadSetVibration(int32_t h, const void *v) { if (h != 9 || ((const uint8_t *)v)[0] || ((const uint8_t *)v)[1]) abort(); stops++; return 0; }
int sceKernelUsleep(uint32_t us) { return usleep(us); }
static void rewind_tape(void) { pthread_mutex_lock(&lock); taped = 0; pthread_mutex_unlock(&lock); }
static int top(int side, int from, int to) { int t = 0; for (int i = from; i < to; i++) if (abs(tape[side][i]) > t) t = abs(tape[side][i]); return t; }
static int step(int side, int to) { int t = 0; for (int i = 1; i < to; i++) if (abs(tape[side][i] - tape[side][i - 1]) > t) t = abs(tape[side][i] - tape[side][i - 1]); return t; }
static float pitch(int side, int from, int to) { int n = 0; for (int i = from + 1; i < to; i++) n += tape[side][i - 1] < 0 && tape[side][i] >= 0; return n * 48000.0f / (float)(to - from); }
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static void hold(int polls, float left, float hz, float right) { for (int i = 0; i < polls; i++) { haptics_active(); haptics_set(0, left, hz, 0, 320); haptics_set(1, 0, 160, right, 320); usleep(1000); } }
static int off(int n) { for (int i = 0; i < 2000 && closes != n; i++) { if (haptics_active()) return 0; usleep(1000); } return closes == n && mode == 2; }
int main(int argc, char **argv) {
    const char *what = argc > 1 ? argv[1] : "";
    if (!strcmp(what, "off")) { CHECK(!haptics_active() && !opens && mode == 2); return 0; }   /* (HOS_PS5_HAPTICS=0) */
    if (!strcmp(what, "refused")) {   /* (a console that has no such port is asked once) */
        refuse_port = 1;
        for (int i = 0; i < 500; i++) { CHECK(!haptics_active()); usleep(500); }
        CHECK(opens == 1 && !closes && mode == 2);
        row = 0, haptics_active(), row = 1, refuse_port = 0;   /* (off and on in the menu: asked again) */
        CHECK(haptics_active() && opens == 2);
        return 0;
    }
    if (!strcmp(what, "mode")) { refuse_mode = 1; CHECK(!haptics_active() && opens == 1 && closes == 1 && mode == 2); return 0; }
    has_pad = 0;
    CHECK(!haptics_active() && !opens);   /* (no controller yet: asked again later) */
    has_pad = 1;
    CHECK(haptics_active() && opens == 1 && mode == 1 && stops == 1);
    /* the left side's low tone and the right side's high one, each on its own side */
    rewind_tape(), hold(250, 0.3f, 160, 0.6f);
    pthread_mutex_lock(&lock);
    CHECK(taped > 24000);
    CHECK(fabsf(pitch(0, 4800, 24000) - 160) < 4 && fabsf(pitch(1, 4800, 24000) - 320) < 4);
    CHECK(top(0, 4800, 24000) > 15000 && top(1, 4800, 24000) > top(0, 4800, 24000) && top(1, 4800, 24000) <= 32767);
    CHECK(step(0, 24000) < 1500 && step(1, 24000) < 2500);   /* (no click where it begins) */
    pthread_mutex_unlock(&lock);
    /* nobody renews it: it fades, and a while later nothing is sent */
    usleep(1800000);   /* (the rest is far longer here than the 50 tries of 5 ms before it gives up: on a busy computer it rested first, and never gave up) */
    const int then = grains;
    pthread_mutex_lock(&lock);
    CHECK(taped < TAPE && top(0, taped - 512, taped) == 0 && top(1, taped - 512, taped) == 0);
    pthread_mutex_unlock(&lock);
    usleep(100000);
    CHECK(grains == then && haptics_active());
    /* values that are no numbers, and too large ones */
    rewind_tape();
    for (int i = 0; i < 60; i++) { haptics_set(0, 0.0f / 0.0f, 160, 5, 0.0f / 0.0f); haptics_set(1, 0, 0, 0, 0); haptics_set(2, 1, 1, 1, 1); usleep(1000); }
    pthread_mutex_lock(&lock);
    CHECK(taped > 512 && top(0, 0, taped) <= 32767 && top(1, 0, taped) == 0);
    pthread_mutex_unlock(&lock);
    /* the menu's row, off and on */
    row = 0, blocked = 1;
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    CHECK(!haptics_active());
    clock_gettime(CLOCK_MONOTONIC, &t1);
    CHECK((t1.tv_sec - t0.tv_sec) * 1000 + (t1.tv_nsec - t0.tv_nsec) / 1000000 < 100 && !closes);   /* (a port that hangs does not hold the controllers) */
    blocked = 0;
    CHECK(off(1));
    row = 1;
    CHECK(haptics_active() && opens == 2 && mode == 1);
    hold(20, 0.3f, 160, 0);
    /* it drops out and is back in the motors' mode, the port none the wiser: the fine mode at once */
    has_pad = 0, usleep(20000), mode = 2, has_pad = 1;
    for (int i = 0; i < 200 && mode != 1; i++) usleep(1000);
    CHECK(mode == 1);
    /* the controller drops out: the motors, and the fine rumble again when it is back */
    fail_out = 1, has_pad = 0;
    int n = 0;
    while (haptics_active() && n++ < 2000) { haptics_set(0, 0.5f, 160, 0, 320); usleep(1000); }
    CHECK(!haptics_active() && closes == 2 && mode == 2);
    for (n = 0; n < 500; n++) { CHECK(!haptics_active()); usleep(1000); }
    CHECK(opens == 2);   /* (not while it is gone) */
    fail_out = 0, has_pad = 1;
    for (n = 0; !haptics_active() && n < 2000; n++) usleep(1000);
    CHECK(haptics_active() && opens == 3 && mode == 1);
    hold(20, 0.3f, 160, 0);
    /* a port that opens and takes nothing any more: a few tries, then the motors for good */
    fail_out = 1;
    for (n = 0; n < 4500; n++) { haptics_active(); usleep(1000); }
    CHECK(opens <= 7);
    const int last = opens;
    for (n = 0; n < 700; n++) { CHECK(!haptics_active()); usleep(1000); }
    CHECK(opens == last && closes == last && mode == 2);
    fail_out = 0, row = 0;
    haptics_active(), row = 1;
    CHECK(haptics_active());   /* (off and on in the menu: asked again) */
    row = 0;
    CHECK(off(last + 1));
    return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory() as td:
        source, exe = Path(td) / "t.c", Path(td) / "t"
        source.write_text(FIXTURE)
        subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-value", *thread_check(td), "-I", str(ROOT / "host"), "-DHAPTICS_RETRY_NS=200000000LL",
                        "-DHAPTICS_REST_NS=900000000LL", str(source), str(ROOT / "host/ps5/haptics.c"), "-o", str(exe), "-lm", "-lpthread"], check=True)
        for how, env in (("", {}), ("refused", {}), ("mode", {}), ("off", {"HOS_PS5_HAPTICS": "0"}), ("off", {"HOS_HD_RUMBLE": "0"})):
            subprocess.run([str(exe), how], check=True, timeout=60, env=env)
    print("PASS: HD rumble on the DualSense: sides, pitch, no clicks, rest, the menu's row, and the motors after every failure")


if __name__ == "__main__":
    main()
