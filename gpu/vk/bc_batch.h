// SPDX-License-Identifier: GPL-3.0-or-later
// Where the levels of an ASTC texture go in the scratch image they are decoded into and re-encoded from (vk_texture.cpp, after Project Hyrule
// Oberon's TP7): as many at once as it holds, side by side, so that a texture takes one or two rounds of decode, encode and copy, not one a
// level. The rules only, no Vulkan (tests/test_texture_rules.py).
#pragma once
#include <algorithm>
#include <cstdint>

namespace mkwvk::bc_batch {

/// A level's side in the scratch: its whole ASTC blocks (the decoder writes them whole) and whole 4x4 blocks, on a grid of 8. At most the
/// scratch's own, where the decoder leaves out what reaches past it (then it stands alone there: no other is beside it)
inline uint32_t side(uint32_t texels, uint32_t blocks, uint32_t block, uint32_t scratch) {
    return std::min((std::max(blocks * block, (texels + 3) & ~3u) + 7) & ~7u, scratch);
}

/// Rows of levels from the top: each beside the last, or on a new row below the highest of the row before
struct Shelf {
    uint32_t scratch;
    uint32_t x = 0, y = 0, row = 0;   // (the next place; the height of the row it is on)
    /// true: its place in at_x, at_y. false: no room, nothing changed
    bool take(uint32_t w, uint32_t h, uint32_t* at_x, uint32_t* at_y) {
        uint32_t nx = x, ny = y, high = row;
        if (nx + w > scratch) nx = 0, ny += high, high = 0;
        if (nx + w > scratch || ny + h > scratch) return false;
        *at_x = nx, *at_y = ny;
        x = nx + w, y = ny, row = std::max(high, h);
        return true;
    }
    void clear() { x = y = row = 0; }
};

} // namespace mkwvk::bc_batch
