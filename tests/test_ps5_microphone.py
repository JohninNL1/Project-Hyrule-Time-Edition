"""The DualSense's microphone for the ocarina (host/ps5/ps5_mic.h): the real code against a stand-in for sceAudioIn. The game hears the note at its pitch in the
format it asks; nothing said before the mute button or before it listened reaches it; the port is made early, kept and parked; a refused or lost one is made
again when the game next listens. No console or game needed."""
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
thread_check = runpy.run_path(str(ROOT / "tests/thread_check.py"))["flags"]
FIXTURE = r'''
#include <math.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <unistd.h>
#include "ps5/ps5_mic.h"
static atomic_int slow, silent_state, refuse, lose, inputs, opens, closes, parked, threads, lines;
static atomic_int user = 5;
static float hz = 440, level = 0.5f;
static int n_init(void) { return (int)0x8026000e; }
static int n_open(int32_t u, int32_t type, int32_t i, uint32_t grain, uint32_t rate, uint32_t p) {
    if (u != 5 || i || grain != 256 || p) abort();
    if (slow) usleep(200000);
    if (refuse == 1 || (refuse == 2 && (type || rate != 16000))) return (int)0x8026010b;
    opens++;
    return rate == 48000 && type == 1 ? 7 : 8;
}
static int n_input(int32_t port, void *pcm) {
    static double t;
    if (lose) return (int)0x80260107;
    for (int i = 0; i < 256; i++) ((int16_t *)pcm)[i] = (int16_t)(32767 * level * sin(t)), t += 6.283185307 * hz / (port == 7 ? 48000 : 16000);
    inputs++;
    if (parked > 0) parked--;   /* (what it held while parked comes at once) */
    else usleep(2000);
    return 256;
}
static int n_silent(int32_t port) { (void)port; return silent_state; }
static int n_close(int32_t port) { (void)port; closes++; return 0; }
static int32_t n_user(void) { return user; }
static int n_player(void) { return 1; }
static int n_thread(void *(*run)(void *)) { pthread_t t; threads++; if (pthread_create(&t, NULL, run, NULL)) return -1; pthread_detach(t); return 0; }
static int64_t n_now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000LL + t.tv_nsec; }
static void n_log(const char *f, ...) { char s[1024]; va_list a; va_start(a, f), vsnprintf(s, sizeof s, f, a), va_end(a); lines += strstr(s, "the last second") != NULL; }
static HosPs5MicOps ops = {n_init, n_open, n_input, n_silent, n_close, n_user, n_player, n_thread, n_now, n_log, 1, 1, 0};
static void *opened(int rate, int channels, uint16_t format) {   /* (as host/nn_audio_in.c: asked again until it is there) */
    void *m = NULL;
    for (int i = 0; i < 500 && !(m = hos_ps5_mic_open(&ops, 0, rate, channels, format)); i++) usleep(1000);
    return m;
}
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static int16_t heard[48000]; static int nheard;
static void listen(void *mic, int frames) { nheard = 0; for (int k = 0; k < 4000 && nheard < frames; k++) { const int got = hos_ps5_mic_read(mic, heard + nheard, (frames - nheard) * 2); nheard += got / 2; if (!got) usleep(500); } }
static float pitch(int from, int to, int rate) { int n = 0; for (int i = from + 1; i < to; i++) n += heard[i - 1] < 0 && heard[i] >= 0; return (float)n * (float)rate / (float)(to - from); }
static int top(int from, int to) { int t = 0; for (int i = from; i < to; i++) t = abs(heard[i]) > t ? abs(heard[i]) : t; return t; }
int main(void) {
    hos_ps5_mic_prepare(&ops);
    CHECK(opens == 1 && threads == 1);
    usleep(50000);
    CHECK(inputs == 0);   /* (parked: not a sample is read while no one listens) */
    parked = 5, level = 0.9f;
    void *m = hos_ps5_mic_open(&ops, 0, 48000, 1, HOS_PS5_MIC_S16);
    CHECK(m && opens == 1);
    listen(m, 256);
    CHECK(top(0, 256) == 0);   /* (its first grain is silent: whether the microphone may be heard is not known yet) */
    listen(m, 24000);
    CHECK(nheard == 24000 && fabsf(pitch(0, 24000, 48000) - 440) < 5 && top(0, 24000) > 29000);
    void *other = hos_ps5_mic_open(&ops, 0, 32000, 2, HOS_PS5_MIC_F32);   /* (another rate, two channels, float) */
    CHECK(other && opens == 1 && threads == 1);
    static float f[16000]; int got = 0;
    for (int k = 0; k < 4000 && got < (int)sizeof f; k++) { const int n = hos_ps5_mic_read(other, (char *)f + got, (int)sizeof f - got); got += n; if (!n) usleep(500); }
    int up = 0;
    for (int i = 1; i < 8000; i++) { CHECK(f[2 * i] == f[2 * i + 1]); up += f[2 * i - 2] < 0 && f[2 * i] >= 0; }
    CHECK(fabsf((float)up * 4 - 440) < 8);
    hos_ps5_mic_close(other);
    usleep(20000);
    silent_state = 4;   /* the mute button: what was queued goes, silence comes */
    usleep(30000);
    CHECK(hos_ps5_mic_available(m) > 0);
    listen(m, 4800);
    CHECK(nheard == 4800 && top(0, 4800) == 0);
    silent_state = 0, usleep(30000), hos_ps5_mic_clear(m), listen(m, 9600);
    CHECK(top(4800, 9600) > 29000);
    hos_ps5_mic_close(m), usleep(20000);
    const int then = inputs;
    usleep(50000);
    CHECK(inputs == then && !closes);   /* (parked again, the port kept) */
    lose = 1;   /* the port is lost: made again at the next listen */
    CHECK((m = hos_ps5_mic_open(&ops, 0, 48000, 1, HOS_PS5_MIC_S16)) != NULL);
    for (int i = 0; i < 2000 && !closes; i++) usleep(1000);
    CHECK(closes == 1);
    hos_ps5_mic_close(m), lose = 0, refuse = 1;
    CHECK(!hos_ps5_mic_open(&ops, 0, 48000, 1, HOS_PS5_MIC_S16));
    for (int i = 0; i < 500 && !strstr(hos_ps5_mic_error(), "refused"); i++) usleep(1000);
    CHECK(strstr(hos_ps5_mic_error(), "refused") && opens == 1);
    refuse = 0, slow = 1;   /* the game's thread does not wait for the console's calls */
    const int64_t asked = n_now();
    CHECK(!hos_ps5_mic_open(&ops, 0, 48000, 1, HOS_PS5_MIC_S16) && !hos_ps5_mic_available(NULL) && n_now() - asked < 50000000);
    CHECK((m = opened(48000, 1, HOS_PS5_MIC_S16)) != NULL && opens == 2);
    hos_ps5_mic_close(m), slow = 0, lose = 1;
    CHECK((m = opened(48000, 1, HOS_PS5_MIC_S16)) != NULL);
    for (int i = 0; i < 2000 && closes < 2; i++) usleep(1000);
    hos_ps5_mic_close(m), lose = 0;
    refuse = 2;   /* (only voice chat's type at 16 kHz) */
    CHECK((m = opened(48000, 1, HOS_PS5_MIC_S16)) != NULL && threads == 1);
    listen(m, 24000);
    CHECK(fabsf(pitch(2400, 24000, 48000) - 440) < 6);
    hos_ps5_mic_close(m);
    CHECK(!hos_ps5_mic_open(&ops, 3, 48000, 1, HOS_PS5_MIC_S16) && !hos_ps5_mic_open(&ops, 0, 48000, 1, 1) && !hos_ps5_mic_read(NULL, heard, 4));
    CHECK(!lines);   /* (no line a second unless asked) */
    uint32_t id; char name[1][128];
    CHECK(hos_ps5_mic_list(&ops, &id, name, 1) == 1);
    ops.enabled = 0;
    CHECK(!hos_ps5_mic_open(&ops, 0, 48000, 1, HOS_PS5_MIC_S16) && !hos_ps5_mic_list(&ops, &id, name, 1));
    return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory() as td:
        source, exe = Path(td) / "t.c", Path(td) / "t"
        source.write_text(FIXTURE)
        subprocess.run(["cc", "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-unused-value", *thread_check(td), "-I", str(ROOT / "host"), str(source), "-o", str(exe),
                        "-lm", "-lpthread"], check=True)
        subprocess.run([str(exe)], check=True, timeout=60)
    glue = (ROOT / "host/ps5/hos_sdl_ps5.c").read_text()
    assert 'strncmp(line, "controller_microphone=", 22)' in glue and "if (on) hos_ps5_mic_prepare(mic_ops());" in glue, "with the row off no port is made at the start"
    for tool in ("link.sh", "link.py"):
        assert "libSceAudioIn_link_stub.c" in (ROOT / "ps5/tools" / tool).read_text(), tool + ": the link names the console's libSceAudioIn"
    assert "\ncontroller_microphone=0\n" in (ROOT / "PREMADE-PROFILES/PS5.ini").read_text(), "off until the player turns it on"
    menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text()   # (an older version saved microphone=1 without having the row: that is not the player's choice)
    assert 'if (r.value == &opts.mic) return "controller_microphone";' in menu
    print("PASS: the controller's microphone: pitch, formats, mute, parking, and a refused or lost port")


if __name__ == "__main__":
    main()
