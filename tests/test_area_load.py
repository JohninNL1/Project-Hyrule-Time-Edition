"""When the renderer takes the presents for another area's load (gpu/vk/area_load.h) and what it may let go of then, and the menus it must
not take for one (host/oot_menu.c, the source as it is, with a clock and screens around it).

python -I -B tests/test_area_load.py [--cc clang] [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

LOAD = r"""
#include "area_load.h"
#include <initializer_list>
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace mkwvk::area_load;

struct Game {
    Rules rules;
    Load load;
    uint64_t frame = 0;
    int64_t now = 1'000'000'000, step;
    int ends = 0;
    explicit Game(int hz) : step(1'000'000'000 / hz) {}
    void run(int presents, int64_t draws, bool menu = false) {
        for (int i = 0; i < presents; i++) now += step, ends += load.present(rules, ++frame, now, draws, menu);
    }
};

int main() {
    for (int hz : {30, 60}) {
        Game g(hz);
        g.run(600, 1800);
        CHECK(!g.load.dark && !g.load.ended && !g.load.left_behind(g.frame, 30, 30));
        g.run(hz * 2 / 5, 20);                      // a door's fade: 0.4 s
        CHECK(!g.load.dark);
        g.run(300, 1800);
        CHECK(!g.ends && !g.load.left_behind(g.frame, 30, 30));
        g.run(hz * 60, 180, true);                  // a minute in the pause menu
        CHECK(!g.load.dark && !g.load.full);
        g.run(300, 1800);
        CHECK(!g.ends);

        const uint64_t first = g.frame + 1;
        g.run(hz * 4, 12);                          // a load of 4 s
        CHECK(g.load.dark == uint64_t(hz * 4) && g.load.full && g.load.first == first);
        CHECK(g.load.left_behind(g.frame, 30, 30) == first - 30);   // (the last second's stay: the next area may share them)
        g.run(1, 1500);
        CHECK(g.ends == 1 && !g.load.dark && !g.load.full && g.load.began == first && g.load.ended == g.frame);
        const uint64_t end = g.frame;
        while (g.frame < end + 400) {
            const bool due = g.frame >= end + 30 && g.frame < end + 330;
            CHECK(g.load.left_behind(g.frame, 30, 30) == (due ? first : 0));   // (never one the load itself or the new area used)
            g.run(1, 1500);
        }
        CHECK(g.ends == 1);

        g.run(hz * 40, 100);                        // a small room: a load by its draws, but not whole for long
        CHECK(g.load.dark && !g.load.full);
        g.run(5, 100, true);                        // a menu in it: no load's end
        CHECK(g.ends == 1 && !g.load.dark);
        g.run(1, -1);                               // (a count that went backwards says nothing)
        CHECK(!g.load.run);
    }
    Game boot(60);                                  // from the first present on: nothing older than it to let go
    boot.run(200, 3);
    CHECK(boot.load.dark && !boot.load.left_behind(boot.frame, 30, 30));
    std::puts("PASS: loads at 30 and 60, fades, menus, small rooms, what is left behind");
}
"""

HEAD = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static uint64_t g_module_base = 0x8000000;
static int64_t clock_ns = 5000000000LL;
static int64_t hos_now_ns(void) { return clock_ns; }
static void hos_log(const char *f, ...) { (void)f; }
static int hos_mem_region(uint64_t a, uint64_t n) { return a && n; }
#define G64(a) (*(uint64_t *)(uintptr_t)(a))
"""

MENU = r"""
/* the game's kinds of screens */
enum { PAUSE = 0x84c0baa8, OPTIONS = 0x84c0e638, SAVES = 0x84c05550, DIALOG = 0x84c06660, QUICK = 0x84c0d430, HUD = 0x84c0b710, LOADING = 0x84c0ffb0 };
static void ms(int n, uint64_t kind) {   /* n ms in which screens of that kind update every 16; 0: none */
    for (int i = 0; i < n; i += 16) {
        clock_ns += 16000000;
        uint64_t object = g_module_base + kind;
        if (kind) sprint_menu_tick((uint64_t)(uintptr_t)&object);
    }
}
int main(int argc, char **argv) {
    const int chain = !getenv("HOS_MENU_CHAIN"), more = !getenv("HOS_MENU_MORE");
    (void)argc, (void)argv;
    CHECK(!hos_oot_menu_open() && !hos_oot_menu_pages());
    ms(400, SAVES);                                  /* (no HUD ever seen, no menu: an unknown kind is nothing) */
    CHECK(!hos_oot_menu_pages());
    ms(1000, HUD);
    CHECK(!hos_oot_menu_open() && !hos_oot_menu_pages());
    ms(400, PAUSE);
    CHECK(hos_oot_menu_open() && hos_oot_menu_pages() && hos_oot_menu_sprint_active() && !hos_oot_menu_sprint_active());
    ms(2000, OPTIONS);
    CHECK(hos_oot_menu_open() == more && hos_oot_menu_pages() == more && !hos_oot_menu_sprint_active());
    ms(200, PAUSE);
    ms(5000, SAVES);                                 /* the save files' list, opened from the menu */
    CHECK(!hos_oot_menu_open() && hos_oot_menu_pages() == chain);
    ms(3000, DIALOG);                                /* and its dialog */
    CHECK(hos_oot_menu_pages() == chain);
    ms(400, LOADING);                                /* a save loaded: the list is gone */
    CHECK(!hos_oot_menu_pages());
    ms(3000, 0);
    CHECK(!hos_oot_menu_pages());
    ms(100, HUD);
    ms(200, PAUSE);
    ms(80, HUD);                                     /* back in play: over at once, not a quarter second later */
    CHECK(!hos_oot_menu_open() && !hos_oot_menu_pages());
    ms(400, SAVES);                                  /* (what was a page is unknown again) */
    CHECK(!hos_oot_menu_pages());
    ms(100, HUD);
    CHECK(hos_oot_menu_sprint_active());             /* (the pause menu's, above) */
    ms(1000, QUICK);                                 /* the quick item menu: the world is behind it */
    CHECK(!hos_oot_menu_open() && !hos_oot_menu_pages() && !hos_oot_menu_sprint_active());
    puts("PASS: the pause menu, its pages, the quick menu");
    return 0;
}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="clang")
    ap.add_argument("--cxx", default="clang++")
    a = ap.parse_args()
    text = (ROOT / "host/oot_menu.c").read_text(encoding="utf-8")
    start = "static volatile int sprint_menu_seen;"
    menu = text[text.index(start):text.index("#ifndef HYRULE_ENV_H")]
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "load.cpp").write_text(LOAD, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-I", str(ROOT / "gpu/vk"), str(t / "load.cpp"), "-o", str(t / "load")], check=True)
        subprocess.run([str(t / "load")], check=True)
        (t / "menu.c").write_text(HEAD + menu + MENU, encoding="utf-8")
        subprocess.run([a.cc, "-std=c11", "-O1", "-Wall", "-Wno-unused-function", str(t / "menu.c"), "-o", str(t / "menu")], check=True)
        for env in ({}, {"HOS_MENU_CHAIN": "0"}, {"HOS_MENU_MORE": "0"}):
            subprocess.run([str(t / "menu")], check=True, env=env)


if __name__ == "__main__":
    main()
