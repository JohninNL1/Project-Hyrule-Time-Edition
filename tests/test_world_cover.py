"""When the logo and spinner cover the picture (gpu/vk/world_cover.h): over the game's own black loading screen (LoadingFade_00, seen as
the game draws it: host/loading_fade.h), and on as a world appears while its new shaders load, never longer than ten seconds. Never over the
title, a menu, a door's short fade, or a place that came with neither.

python -I -B tests/test_world_cover.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

RULES = r"""
#include "world_cover.h"
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace mkwvk::world_cover;

struct Game {
    Rules rules;
    Cover cover;
    uint64_t frame = 0;
    int64_t now = 1'000'000'000, covered = 0;
    bool menu = false, ahead = false, fade = false;   // (fade: the game draws its loading screen)
    int64_t fade_at = -1;
    // presents of `ms` each with so many draws and new pipelines; how many of them were covered
    int run(int presents, double ms, int64_t draws, int64_t made) {
        int on = 0;
        for (int i = 0; i < presents; i++) {
            now += int64_t(ms * 1e6);
            if (fade) fade_at = now;
            if (cover.present(rules, ++frame, now, draws, made, menu, ahead, fade_at < 0 ? INT64_MAX : now - fade_at)) on++, covered += int64_t(ms * 1e6);
        }
        return on;
    }
    void title() { CHECK(!run(960, 8.3, 2, 0)); CHECK(!run(1, 8.3, 39, 30)); CHECK(!run(1200, 8.3, 81, 0)); }
    void load() { CHECK(!run(240, 25, 5, 0)); }
};

int main() {
    CHECK(least(nullptr) == 5'000'000'000 && least("1") == 1'000'000'000 && least("7.5") == 7'500'000'000);
    CHECK(least("60") == 10'000'000'000 && least("-3") == 0 && least("yes") == 5'000'000'000);
    {   // the first session measured on the console: 779 new pipelines in 8.6 s at 14 fps, then few
        Game g; g.title(); g.load();
        CHECK(g.run(1, 90, 3621, 60) == 1);          // from the world's first picture on
        CHECK(g.run(119, 72, 3621, 6) == 119);
        g.run(400, 25, 3300, 0);
        CHECK(!g.cover.on && g.covered > 8'600'000'000 && g.covered < 9'400'000'000);   // (gone half a second after the last)
        CHECK(!g.run(400, 25, 3300, 40));            // new ones in play cover nothing: a burst there is not a load's
    }
    {   // new ones without an end: ten seconds, no longer, and not again before another load
        Game g; g.title(); g.load();
        g.run(4000, 25, 3000, 12);
        CHECK(!g.cover.on && g.covered > 9'900'000'000 && g.covered <= 10'050'000'000);
        g.load();
        CHECK(g.run(1, 25, 3000, 12) == 1);
    }
    {   // a place whose shaders are there: no logo at all
        Game g; g.title(); g.load();
        CHECK(!g.run(800, 25, 1800, 0));
        g.load();
        CHECK(!g.run(800, 25, 1800, 2));
    }
    {   // the first picture has few, one soon after has many
        Game g; g.title(); g.load();
        CHECK(!g.run(4, 25, 900, 1));
        CHECK(g.run(1, 60, 1800, 50) == 1);
    }
    {   // the list of earlier sessions still loading: covered until it is done, ten seconds at most
        Game g; g.title(); g.load();
        g.ahead = true;
        CHECK(g.run(80, 25, 1800, 0) == 80);
        g.ahead = false;
        CHECK(g.run(200, 25, 1800, 0) <= 21 && !g.cover.on);
        g.load();
        g.ahead = true;
        g.run(1000, 25, 1800, 0);
        CHECK(!g.cover.on);
    }
    {   // a door's fade, and the pause menu
        Game g; g.title(); g.load(); g.run(400, 25, 1800, 0);
        CHECK(!g.run(12, 25, 20, 0)); CHECK(!g.run(200, 25, 1800, 30));
        g.menu = true; CHECK(!g.run(400, 25, 100, 5));
        g.menu = false; CHECK(!g.run(200, 25, 1800, 30));
    }
    {   // the game's loading screen: the logo a quarter of a second into it, however few shaders are new, and five seconds more over the
        // world: a busy place asks for its shaders bit by bit
        Game g; g.title();
        g.fade = true;
        CHECK(!g.run(9, 25, 5, 0));
        CHECK(g.run(150, 25, 5, 0) >= 148 && g.cover.on && !g.cover.world);   // (the controller is the game's: nothing to press by mistake)
        CHECK(g.run(1, 25, 1152, 0) == 1 && g.cover.world);
        g.fade = false; g.covered = 0;
        g.run(400, 25, 1152, 0);
        CHECK(!g.cover.on && !g.cover.world && g.covered >= 4'900'000'000 && g.covered <= 5'000'000'000);
    }
    {   // new ones up to the fifth second: half a second more; and the five seconds set to none: gone soon after the world is there
        Game g; g.title(); g.fade = true; g.run(60, 25, 5, 0); g.fade = false; g.covered = 0;
        g.run(196, 25, 1152, 0); g.run(1, 25, 1152, 9); g.run(200, 25, 1152, 0);
        CHECK(!g.cover.on && g.covered > 5'300'000'000 && g.covered < 5'500'000'000);
        Game n; n.rules.least_ns = 0; n.title(); n.fade = true; n.run(60, 25, 5, 0); CHECK(n.cover.on);
        n.fade = false;
        CHECK(n.run(100, 25, 1152, 0) <= 11 && !n.cover.on);
    }
    {   // the same into a place with many new shaders: no gap between the loading screen and the world's cover
        Game g; g.title();
        g.fade = true; g.run(150, 25, 5, 0); CHECK(g.cover.on);
        g.fade = false;
        CHECK(g.run(119, 72, 3621, 6) == 119);
        CHECK(g.run(200, 25, 3300, 0) <= 21 && !g.cover.on);
        g.fade = true; g.run(20, 25, 5, 0); CHECK(g.cover.on);
        g.fade = false; g.covered = 0;
        g.run(4000, 25, 3000, 12);
        CHECK(!g.cover.on && g.covered > 9'900'000'000 && g.covered <= 10'050'000'000);   // (ten seconds from the world on)
    }
    {   // from the map (its page still counts as open), and a slow present in the middle of the load
        Game g; g.title(); g.menu = true; g.fade = true;
        g.run(20, 25, 5, 0); CHECK(g.cover.on);
        CHECK(g.run(1, 450, 5, 0) == 1); g.fade = false; CHECK(g.run(8, 25, 5, 0) == 8);
    }
    {   // a movie after it: the logo goes; a short fade: none; the fade over a world still drawn: none
        Game g; g.title(); g.fade = true; g.run(60, 25, 5, 0); CHECK(g.cover.on);
        g.fade = false; g.run(30, 25, 5, 0); CHECK(!g.cover.on); CHECK(!g.run(400, 25, 5, 0));
        Game d; d.title(); d.load(); d.run(400, 25, 1800, 0);
        d.fade = true; CHECK(!d.run(9, 25, 20, 0)); CHECK(!d.run(200, 25, 1800, 0));
    }
    {   // a loading screen that never ends is not one: thirty seconds, then not again until it was gone
        Game g; g.title(); g.fade = true; g.run(3000, 25, 5, 0);
        CHECK(!g.cover.on && g.covered > 29'000'000'000 && g.covered < 31'000'000'000);
        g.fade = false; g.run(400, 25, 1800, 0); CHECK(!g.cover.on);
        g.fade = true; g.run(20, 25, 5, 0); CHECK(g.cover.on);
    }
    return 0;
}
"""

# The game's side: which drawn piece of a 2D screen is the loading screen's (guest memory made here)
FADE = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct Ctx Ctx;
static unsigned char mem[4096];
static uint64_t recomp_load64(Ctx *c, uint64_t a) { (void)c; uint64_t v; if (a + 8 > sizeof mem) abort(); memcpy(&v, mem + a, 8); return v; }
static uint64_t recomp_load32(Ctx *c, uint64_t a) { (void)c; uint32_t v; if (a + 4 > sizeof mem) abort(); memcpy(&v, mem + a, 4); return v; }
#include "loading_fade.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static void put64(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }
static void put32(uint64_t a, uint32_t v) { memcpy(mem + a, &v, 4); }
static void putf(uint64_t a, float v) { memcpy(mem + a, &v, 4); }
int main(void) {
    const uint64_t pane = 0x100, layout = 0x400, res = 0x800, name = 0xa00;
    put64(pane + 0x18, layout); put64(layout + 0xf8, res); put64(res + 0x18, name);
    strcpy((char *)mem + name, "LoadingFade_00"); putf(pane + 116, 0.8f); putf(pane + 120, 1.0f);
    float o = loading_fade_opacity(NULL, pane);
    CHECK(o > 0.79f && o < 0.81f);
    putf(pane + 120, 0.5f); o = loading_fade_opacity(NULL, pane); CHECK(o > 0.39f && o < 0.41f);
    put32(pane + 168, 8); o = loading_fade_opacity(NULL, pane); CHECK(o > 0.49f && o < 0.51f);   /* (its own opacity is not used) */
    putf(pane + 120, 0.0f); CHECK(loading_fade_opacity(NULL, pane) == 0.0f);                     /* (drawn, not seen) */
    strcpy((char *)mem + name, "LoadingFade_01"); CHECK(loading_fade_opacity(NULL, pane) < 0.0f);
    strcpy((char *)mem + name, "EventFade_00"); CHECK(loading_fade_opacity(NULL, pane) < 0.0f);
    put64(res + 0x18, 0); CHECK(loading_fade_opacity(NULL, pane) < 0.0f);
    put64(layout + 0xf8, 0); CHECK(loading_fade_opacity(NULL, pane) < 0.0f);
    put64(pane + 0x18, 0); CHECK(loading_fade_opacity(NULL, pane) < 0.0f);
    return 0;
}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cxx', default='clang++')
    args, _ = ap.parse_known_args()
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / 'cover.cpp', Path(tmp) / 'cover'
        src.write_text(RULES)
        subprocess.run([args.cxx, '-std=c++20', '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'gpu/vk'), str(src), '-o', str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True)
        src, exe = Path(tmp) / 'fade.c', Path(tmp) / 'fade'
        src.write_text(FADE)
        cc = args.cxx.replace('clang++', 'clang').replace('g++', 'gcc')
        subprocess.run([cc, '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'host'), str(src), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    wide = (ROOT / 'host/hos_wide_ui.c').read_text(encoding='utf-8')
    size = wide[wide.index('void hos_wide_ui_size(Ctx *c, uint64_t pane) {'):]
    assert size.index('loading_fade_drawn(') < size.index('if (!ui_on) return;'), 'seen on a 16:9 screen as well'
    replay = (ROOT / 'gpu/vk/vk_replay.cpp').read_text(encoding='utf-8')
    menu = (ROOT / 'gpu/vk/vk_menu.cpp').read_text(encoding='utf-8')
    present = replay[replay.index('void do_present(const nvn_tex* t'):]
    assert present.index('world_cover_present(') < present.index('framegen_record('), 'decided before the picture is handed over'
    assert 'id == 1 ? menu_is_open() || world_cover_holds()' in replay, 'the controller is held back over a world, as with an open menu'
    assert 'hos_loading_fade_age()' in replay
    assert 'world_cover::least(e)' in replay, 'RX_VK_WORLD_COVER=<seconds> sets how long it stays over a world'
    assert 'world_cover_on()' in menu[menu.index('void menu_record(VkCommandBuffer'):], 'drawn over every picture shown'
    print("PASS: the logo covers the game's loading screen and a new world while its shaders load, ten seconds at most")


if __name__ == '__main__':
    main()
