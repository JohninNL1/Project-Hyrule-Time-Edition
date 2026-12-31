// SPDX-License-Identifier: GPL-3.0-or-later
// When the game loads another area (after Longshot Oberon's ZP1-ZP4 and ZONE_FULL_LOAD), seen from the presents alone: a run of them that
// draw next to nothing, none of the game's menus up. The rules only (vk_texture.cpp uses them; tests/test_area_load.py).
#pragma once
#include <cstdint>

namespace mkwvk::area_load {

struct Rules {
    int64_t draws = 250;                 // a present with fewer is dark
    uint64_t presents = 15;              // this many dark ones in a row,
    int64_t ns = 500'000'000;            // and this long: a load (a door's short fade is none, at 60 a second either)
    int64_t full_ns = 30'000'000'000;    // longer than this it is a place that draws little, and its textures are made as anywhere
};

struct Load {
    uint64_t run = 0, first = 0;         // the dark presents in a row so far, and the first of them
    int64_t since = 0;
    uint64_t dark = 0;                   // the same once they are a load, else 0
    bool full = false;                   // (a load under way, not longer than full_ns)
    uint64_t ended = 0, began = 0;       // the last load over: the present that drew a scene again, and the load's first dark one

    /// A present of this many draws. true: a load ended with it
    bool present(const Rules& r, uint64_t frame, int64_t now, int64_t draws, bool menu) {
        bool over = false;
        if (!menu && draws >= 0 && draws < r.draws) {
            if (!run++) first = frame, since = now;
        } else if (menu || draws >= r.draws) {
            if (!menu && dark) ended = frame, began = first, over = true;
            run = 0;
        }
        dark = run >= r.presents && now - since >= r.ns ? run : 0;
        full = dark && now - since < r.full_ns;
        return over;
    }

    /// The area left behind: textures last used before this present may go now; 0: none. During a load the ones used in its last `keep`
    /// presents stay (the next area may share them); from `after` presents past its end, for 300, all it did not use since it began
    uint64_t left_behind(uint64_t frame, uint64_t keep, uint64_t after) const {
        if (dark) return first > keep ? first - keep : 0;
        return ended && frame >= ended + after && frame < ended + after + 300 ? began : 0;
    }
};

} // namespace mkwvk::area_load
