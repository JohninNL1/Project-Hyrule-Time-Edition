"""5.1 on the PS5 (host/ps5/platform.c, hos_sdl_ps5.c): the real sound code against a stand-in for the console's audio ports. The game's six channels go
out in their order on the 8-channel port; a console that refuses that port gets the stereo mix; an output opened again replaces the one that plays, and one
that is refused gives it back. No console or game needed."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r'''
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "ps5/platform.h"
#include "hos_sdl.h"
void say(const char *f, ...) { (void)f; }
void hos_log(const char *f, ...) { (void)f; }
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static int refuse_8, refuse_2, opens, closes, is_open, format;
static int16_t heard[256 * 8];
static atomic_int grains;
int sceAudioOutInit(void) { return (int)0x8026000e; }
int32_t sceAudioOutOpen(int32_t user, int32_t type, int32_t index, uint32_t grain, uint32_t rate, uint32_t param) {
    if (user != 0xff || type || index || grain != 256 || rate != 48000) return -2;
    if (is_open) return (int32_t)0x80260005;   /* (the console has one main output) */
    if (param == 2 ? refuse_8 : refuse_2) return (int32_t)0x80260008;
    opens++, is_open = 1, format = (int)param;
    return 5;
}
int sceAudioOutClose(int32_t port) { if (port != 5 || !is_open) return -1; closes++, is_open = 0; return 0; }
int sceAudioOutOutput(int32_t port, const void *samples) {
    if (port != 5 || !is_open) return -1;
    if (samples) { pthread_mutex_lock(&lock); memcpy(heard, samples, 256 * 2 * (format == 2 ? 8 : 2)); pthread_mutex_unlock(&lock); grains++; }
    usleep(300);
    return 0;
}
int sceKernelUsleep(uint32_t us) { return usleep(us); }
PLATFORM
BRIDGE
static void game6(void *u, uint8_t *out, int len) {   /* (channel c is 1000 * (c + 1)) */
    (void)u; int16_t *s = (int16_t *)out;
    for (int i = 0; i < len / 2; i++) s[i] = (int16_t)(1000 * (i % 6 + 1));
}
static void game2(void *u, uint8_t *out, int len) { int16_t *s = (int16_t *)out; for (int i = 0; i < len / 2; i++) s[i] = (int16_t)(i % 2 ? -7 : *(int *)u); }
static void game6f(void *u, uint8_t *out, int len) { (void)u; float *s = (float *)out; for (int i = 0; i < len / 4; i++) s[i] = i % 6 == 0 ? 2.0f : i % 6 == 1 ? 0.0f / 0.0f : 0.25f; }
static void listen(int16_t *to) { const int from = grains; while (grains < from + 3) usleep(200); pthread_mutex_lock(&lock); memcpy(to, heard, sizeof heard); pthread_mutex_unlock(&lock); }
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(void) {
    int16_t h[256 * 8];
    int mark = 41;
    CHECK(hos_sdl_audio_channels() == 2);   /* (Auto stays stereo: the console does not say what the TV takes) */
    CHECK(hos_sdl_audio_open(48000, 2, 1, game2, &mark) && format == 1);
    listen(h);
    CHECK(h[0] == 41 && h[1] == -7 && h[510] == 41);
    /* 5.1 takes its place: every channel in its order, the last pair silent */
    CHECK(hos_sdl_audio_open(48000, 6, 1, game6, NULL) && format == 2 && opens == 2 && closes == 1);
    listen(h);
    for (int i = 0; i < 256; i++) for (int c = 0; c < 8; c++) CHECK(h[i * 8 + c] == (c < 6 ? 1000 * (c + 1) : 0));
    CHECK(hos_sdl_audio_open(48000, 6, 0, game6f, NULL) && format == 2);
    listen(h);
    CHECK(h[0] == 32767 && h[1] == 0 && h[2] == 8191 && h[6] == 0);   /* (too loud: the top; not a number: silence) */
    /* another layout than 5.1 is mixed down */
    CHECK(hos_sdl_audio_open(48000, 4, 1, game6, NULL) && format == 1);
    /* the console refuses the 8-channel port: the stereo mix, with the centre and the surrounds in it */
    refuse_8 = 1;
    CHECK(hos_sdl_audio_open(48000, 6, 1, game6, NULL) && format == 1);
    listen(h);
    CHECK(h[0] >= 3898 && h[0] <= 3900 && h[1] >= 4898 && h[1] <= 4900);   /* (L + 0.707 C + 0.707 Ls over 1.707, and the right side's) */
    /* nothing opens at all: the one that played comes back when it can */
    refuse_8 = 0;
    CHECK(hos_sdl_audio_open(48000, 6, 1, game6, NULL) && format == 2);
    refuse_2 = 1;
    CHECK(!hos_sdl_audio_open(48000, 2, 1, game2, &mark));
    CHECK(is_open && format == 2);
    listen(h);
    CHECK(h[5] == 6000 && h[7] == 0);
    CHECK(!hos_sdl_audio_open(48000, 9, 1, game2, &mark) && is_open);
    audio_stop();
    CHECK(!is_open && opens == closes && audio_port_channels() == 0);
    return 0;
}
'''


def main():
    platform = (ROOT / "host/ps5/platform.c").read_text()
    bridge = (ROOT / "host/ps5/hos_sdl_ps5.c").read_text()
    sound = platform[platform.index("#define AUDIO_GRAIN 256"):]
    sound = sound[:sound.index("\n}\n", sound.index("\naudio_stop(void)")) + 3]
    sound = re.sub(r"\baudio_(fill|user)\b", r"port_\1", sound)   # (both files have a static of these names)
    part = bridge[bridge.index("static void (*audio_pull)"):bridge.index("/* ---- the microphone:")]
    with tempfile.TemporaryDirectory() as td:
        source, exe = Path(td) / "t.c", Path(td) / "t"
        source.write_text(FIXTURE.replace("PLATFORM", sound, 1).replace("BRIDGE", part, 1))
        subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wno-unused-function", "-Werror", "-I", str(ROOT / "host"), str(source), "-o", str(exe), "-lm", "-lpthread"], check=True)
        subprocess.run([str(exe)], check=True, timeout=60)
    print("PASS: the game's 5.1 channel for channel on the 8-channel port, stereo where that is refused, and an output opened again")


if __name__ == "__main__":
    main()
