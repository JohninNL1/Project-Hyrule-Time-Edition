#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <utility>
#include <vector>

#include "turbo.h"

namespace mkwvk::capture_policy {

// Keep the PS5 submit-time capture default independent of the shader matcher's
// explicit diagnostic override. On there with the render thread only (RX_VK_TURBO, turbo.h).
inline bool enabled(const char* override_value) {
    if (override_value) return std::atoi(override_value) != 0;
#ifdef __PROSPERO__
    return turbo::on();
#else
    return true;
#endif
}

/// (after Longshot Oberon's CG1; vk_memory.cpp cap_kept_max) How many bytes of captures are kept with `room` bytes free, `reserve` of them the game's and
/// `band` more held for the textures: a step down is taken at its line, a step up only 128 MB over it, so that a level does not swing
inline uint64_t kept_level(uint64_t room, uint64_t reserve, uint64_t band, uint64_t was) {
    constexpr uint64_t mb = 1ull << 20;
    const auto at = [&](uint64_t r) {
        return r >= reserve + band + 512 * mb ? 768 * mb : r >= reserve + band ? 256 * mb : r >= reserve ? 128 * mb : 32 * mb;
    };
    const uint64_t now = at(room);
    if (now <= was) return now;
    return std::max(was, at(room > 128 * mb ? room - 128 * mb : 0));
}
/// (vk_memory.cpp cap_buf_fits) Whether `low` bytes are still free once `size` of the `room` free ones are taken
inline bool leaves(uint64_t room, uint64_t size, uint64_t low) { return room >= size && room - size >= low; }
/// (after Longshot Oberon's CW1; vk_memory.cpp memory_collect_ahead) all less what taken covers by whole 4 KB pages. Both sorted, neither overlapping itself
inline void ranges_less(const std::vector<std::array<uint64_t, 2>>& all, const std::vector<std::pair<uint64_t, uint64_t>>& taken,
                        std::vector<std::array<uint64_t, 2>>& out) {
    out.clear();
    size_t k = 0;
    for (const auto& [from, hi] : all) {
        uint64_t lo = from;
        while (k < taken.size() && ((taken[k].second + 4095) & ~4095ull) <= lo) k++;
        for (size_t i = k; i < taken.size() && lo < hi; i++) {
            const uint64_t a = taken[i].first & ~4095ull, b = (taken[i].second + 4095) & ~4095ull;
            if (a >= hi) break;
            if (a > lo) out.push_back({lo, a});
            lo = std::max(lo, b);
        }
        if (lo < hi) out.push_back({lo, hi});
    }
}

} // namespace mkwvk::capture_policy
