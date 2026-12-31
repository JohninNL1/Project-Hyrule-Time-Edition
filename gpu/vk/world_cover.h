// SPDX-License-Identifier: GPL-3.0-or-later
// (hyrule) The start screen's logo and spinner over the picture: over the game's own black loading screen, and on as a world appears
// after a load while its new shaders are read (the world is drawn behind it all the same, which is what asks for them). The loading screen
// is seen as the game draws it (host/loading_fade.h), the rest from the presents. The rules only (vk_replay.cpp uses them;
// tests/test_world_cover.py).
#pragma once
#include "area_load.h"
#include <algorithm>
#include <cstdint>
#include <cstdlib>

namespace mkwvk::world_cover {

struct Rules {
    area_load::Rules load;
    int64_t begin_made = 8;              // this many new pipelines in one present begin it,
    int64_t watch_ns = 500'000'000;      // so long after the load's end; later ones are play's own
    int64_t busy_made = 3;               // a present with fewer is a quiet one,
    int64_t quiet_ns = 500'000'000;      // and this long of them ends it
    int64_t most_ns = 10'000'000'000;    // never longer over a world
    int64_t black_draws = 100;           // the loading screen: a present with fewer draws than this,
    int64_t fade_ns = 200'000'000;       // its layout drawn no longer ago than this,
    int64_t black_ns = 250'000'000;      // for this long (a door's short fade is none)
    int64_t lost_ns = 600'000'000;       // over once its layout was not drawn for this long and no world came (a movie),
    int64_t loading_ns = 30'000'000'000; // or after this long: no loading screen then
    int64_t soon_ns = 250'000'000;       // a world that came after it with nothing new: only this long,
    int64_t least_ns = 5'000'000'000;    // and never shorter than this: a busy place asks for its shaders bit by bit
};

/// RX_VK_WORLD_COVER=<seconds>: least_ns, from none to ten (5 with no number)
inline int64_t least(const char* e) {
    char* end = nullptr;
    const double s = e ? std::strtod(e, &end) : 0.0;
    return !e || end == e ? Rules{}.least_ns : (int64_t)(std::clamp(s, 0.0, 10.0) * 1e9);
}

struct Cover {
    area_load::Load load;
    bool on = false, world = false;                 // (world: it is over a world, not over the loading screen)
    int64_t since = 0, busy_at = 0, world_at = 0;   // (when it began, the last busy present, the load's end)
    int64_t world_from = 0, black_from = 0;         // (when it was first over a world; the loading screen's first present, 0: none)
    bool watch = false, any = false, given_up = false, loaded = false;   // (loaded: the world came after the loading screen)

    /// A present of so many draws, `made` new pipelines among them. ahead: the list of earlier sessions is still being loaded. fade_age: how
    /// long ago the game drew its loading screen. true: the picture is covered
    bool present(const Rules& r, uint64_t frame, int64_t now, int64_t draws, int64_t made, bool menu, bool ahead, int64_t fade_age) {
        if (load.present(r.load, frame, now, draws, menu)) watch = true, world_at = now;
        const bool black = draws < r.black_draws && fade_age < r.fade_ns;
        if (!black) black_from = 0;
        else if (!black_from) black_from = now;
        if (fade_age >= r.fade_ns) given_up = false;
        const bool busy = made >= r.busy_made || ahead;
        if (!on) {
            if (black && !given_up && now - black_from >= r.black_ns) on = loaded = true, world = false, since = now;
            else if (watch && now - world_at >= r.watch_ns) watch = false;
            else if (watch && (made >= r.begin_made || ahead)) on = world = any = true, loaded = false, since = busy_at = world_from = now;
        } else if (!world) {
            if (draws >= r.load.draws) world = true, any = busy, busy_at = world_from = now;
            else if (now - since >= r.loading_ns) on = false, given_up = true;
            else if (fade_age >= r.lost_ns) on = false;
        } else if (black) {
            world = false;   // (the loading screen again: a picture of a world in between)
        } else {
            if (busy) busy_at = now, any = true;
            const bool quiet = now - busy_at >= (any ? r.quiet_ns : r.soon_ns) && (!loaded || now - world_from >= r.least_ns);
            if (load.dark || now - world_from >= r.most_ns || quiet) on = false;   // (dark: a movie)
        }
        if (!on) world = false;
        if (on || load.dark) watch = false;
        return on;
    }
};

} // namespace mkwvk::world_cover
