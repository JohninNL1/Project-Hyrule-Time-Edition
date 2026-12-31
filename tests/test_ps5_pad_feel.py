"""The DualSense's light bar and triggers (host/ps5/pad_feel.c): the real code against a stand-in for the controller and a hero in a made-up memory. The light
goes with the hearts and beats on the last one; R2 answers to the bow, the hookshot and the rod and lets go when the game is paused; a row that is off sends
nothing and gives back what it had. No console or game needed."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r'''
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../gpu/vk/vk_api.h"
#include "ps5/pad_feel.h"
static int light, triggers, has_pad = 1, life = 12, most = 12, resets, colours, effects, refuse;
static int32_t handle = 9;
static uint8_t rgb[3], effect[120];
static int64_t now = 1000000000;
static _Alignas(16) uint8_t memory[0x2000];
#define BASE 0x200000ULL
void hos_log(const char *f, ...) { (void)f; }
int64_t hos_now_ns(void) { return now; }
int rx_option(int id, int otherwise) { return id == HOS_OPT_PAD_LIGHT ? light : id == HOS_OPT_PAD_TRIGGERS ? triggers : otherwise; }
bool pad_player_ids(int p, int32_t *u, int32_t *h) { if (p) return false; *u = 1, *h = handle; return true; }   /* (one that is gone keeps its handle) */
uint32_t pad_players(void) { return has_pad ? 1 : 0; }
void pad_player_light_bar(int p, uint8_t r, uint8_t g, uint8_t b) { if (p) abort(); rgb[0] = r, rgb[1] = g, rgb[2] = b, colours++; }
int scePadResetLightBar(int32_t h) { if (h != handle) abort(); resets++; return 0; }
int scePadSetTriggerEffect(int32_t h, const void *p) { if (h != handle) abort(); effects++; if (refuse) return (int)0x80920001; memcpy(effect, p, 120); return 0; }
int hos_oot_life(int *have, int *max) { *have = life, *max = most; return most > 0; }
const void *hos_guest_range(uint64_t a, uint64_t n) { return a >= BASE && a + n <= BASE + sizeof memory ? memory + (a - BASE) : NULL; }
static void put64(uint64_t a, uint64_t v) { memcpy(memory + (a - BASE), &v, 8); }
static void does(int layer, int32_t what, int32_t inner) {   /* (the hero's action in one of his five layers) */
    memset(memory, 0, sizeof memory);
    put64(BASE + 0x270, BASE + 0x400), put64(BASE + 0x400 + 0x188, BASE + 0x800);
    put64(BASE + 0x800 + 0x1c0 + 8 * (uint64_t)layer, BASE + 0xc00);
    memcpy(memory + 0xc00 + 0x28, &what, 4), memcpy(memory + 0xc00 + 0x4c, &inner, 4);
}
static void run(int ms, int hero) { for (int i = 0; i < ms; i += 4) { now += 4000000; if (hero && i % 16 == 0) pad_feel_tap(BASE); pad_feel_poll(); } }
static uint32_t mode(void) { uint32_t m; memcpy(&m, effect + 8 + 56, 4); return m; }   /* (R2's; L2's is before it) */
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(void) {
    does(0, 0, 0), run(500, 1);
    CHECK(!colours && !resets && !effects);   /* (both rows off) */
    light = 1, run(500, 1);
    CHECK(colours == 1 && rgb[0] < 10 && rgb[1] > 180);   /* all the hearts: green, and sent once */
    life = 6, run(300, 1);
    CHECK(colours == 2 && rgb[0] > 240 && rgb[1] > 180);   /* half of them: yellow */
    life = 3;
    int low = 255, high = 0;
    for (int i = 0; i < 100; i++) { run(16, 1); if (i > 20) low = rgb[0] < low ? rgb[0] : low, high = rgb[0] > high ? rgb[0] : high; }
    CHECK(low < 60 && high > 240 && rgb[1] < 110);   /* the last heart: it beats */
    run(600, 0);
    const int still = colours;
    run(600, 0);
    CHECK(colours == still);   /* paused: it stands still */
    most = 0, run(300, 1);
    CHECK(colours == still || rgb[0]);
    handle = 10, most = 12, life = 12, run(300, 1);
    CHECK(rgb[1] > 180);
    has_pad = 0, run(300, 1), has_pad = 1;   /* (gone and back: told again) */
    const int before = colours;
    run(300, 1);
    CHECK(colours == before + 1);
    light = 0, run(300, 1);
    CHECK(resets == 1);
    run(300, 1);
    CHECK(resets == 1 && !effects);

    triggers = 1, does(0, 0, 0), run(300, 1);
    CHECK(!effects);   /* (nothing to feel yet, nothing sent) */
    does(2, 59, 0), run(300, 1);
    CHECK(effects == 1 && effect[0] == 2 && mode() == 1);   /* the bow */
    does(4, 282, 181), run(300, 1);
    CHECK(effects == 1 && mode() == 1);   /* the slingshot, told by the inner number: the same */
    does(0, 5, 0), run(300, 1);
    CHECK(effects == 2 && mode() == 2);   /* the hookshot */
    does(0, 0, 0), run(100, 1);
    CHECK(effects == 2);   /* (an empty layer for a moment is no letting go) */
    does(0, 52, 0), run(300, 1);
    CHECK(effects == 3 && mode() == 1);   /* the rod */
    run(500, 0);
    CHECK(effects == 4 && mode() == 0);   /* paused: let go */
    run(300, 1);
    CHECK(effects == 5 && mode() == 1);
    memset(memory, 0xff, sizeof memory), run(300, 1);   /* (pointers to nowhere) */
    CHECK(effects == 6 && mode() == 0);
    does(0, 59, 0), run(300, 1), triggers = 0, run(300, 1);
    CHECK(effects == 8 && mode() == 0);   /* the row off: let go, once */
    run(300, 1);
    CHECK(effects == 8);
    triggers = 1, refuse = 1, run(400, 1);   /* (refused: not asked at every poll) */
    CHECK(effects == 9);
    return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory() as td:
        source, exe = Path(td) / "t.c", Path(td) / "t"
        source.write_text(FIXTURE)
        subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-value", "-fsanitize=address,undefined", "-DHOS_PAD_FEEL_TEST", "-I", str(ROOT / "host"),
                        str(source), str(ROOT / "host/ps5/pad_feel.c"), "-o", str(exe), "-lm"], check=True)
        subprocess.run([str(exe)], check=True, timeout=60)
    main_c = (ROOT / "host/hos_main.c").read_text()
    tap = main_c[main_c.index("    hos_oot_state_tap(actor);"):]
    assert "pad_feel_tap(actor);" in tap[:tap.index("ReleaseSRWLockExclusive(&cheats_lock);")], "the hero's update tells pad_feel.c"
    assert "pad_feel_poll();" in (ROOT / "host/ps5/hos_sdl_ps5.c").read_text(), "the controllers' poll drives it"
    print("PASS: the light bar with the hearts, R2 with the bow, the hookshot and the rod, and nothing sent with the rows off")


if __name__ == "__main__":
    main()
