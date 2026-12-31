// The game's memory pools as the renderer looks them up (vk_memory.cpp guest_pools).
//
// (Longshot #3435, by way of Longshot Oberon) They may overlap: the game makes a short pool over the memory of a long one. The
// lookups took the last pool starting at or below an address, found the short one, saw that it ended before the address, and
// said no pool held it: the binding was lost though the long pool held it. Now each pool knows the nearest one before it that
// reaches past its start (outer), and a lookup goes down that chain. The page table, the bindings and the pools' ends all ask
// here, so they agree on whose memory an address is. Header-only: tests/test_guest_pool_table.py.
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>

struct GuestPool {
    static constexpr uint32_t kNone = UINT32_MAX;
    uint64_t lo = 0, hi = 0;   // (aligned outwards the same way, so an import covers what the lookup found)
    uint64_t glo = 0, ghi = 0;   // (the game's own pool, as it made it: game_pool_of)
    uint32_t outer = kNone;    // (the last pool before this one in the table that ends past its start)
    uint64_t reach = UINT64_MAX;   // (the furthest end of this pool and of those up its chain: a lookup stops once that is behind it)

    /// The table in its order (by lo, then hi), each pool's outer and reach set
    static void link(std::vector<GuestPool>& pools) {
        std::sort(pools.begin(), pools.end(), [](const GuestPool& a, const GuestPool& b) { return a.lo != b.lo ? a.lo < b.lo : a.hi < b.hi; });
        for (size_t i = 0; i < pools.size(); i++) {
            // (up the chain of the pool before: one that ends by this start ends by every later start too)
            uint32_t o = i ? (uint32_t)(i - 1) : kNone;
            while (o != kNone && pools[o].hi <= pools[i].lo) o = pools[o].outer;
            pools[i].outer = o;
            pools[i].reach = o == kNone ? pools[i].hi : std::max(pools[i].hi, pools[o].reach);
        }
    }
    /// The last pool starting at or below a, kNone when none does
    static uint32_t at_or_below(const std::vector<GuestPool>& pools, uint64_t a) {
        const auto at = std::upper_bound(pools.begin(), pools.end(), a, [](uint64_t v, const GuestPool& p) { return v < p.lo; });
        return at == pools.begin() ? kNone : (uint32_t)(at - pools.begin() - 1);
    }
    /// The pool holding all of [a, a + n): the last one starting at or below a that does, null when none does or n is 0
    static const GuestPool* holding(const std::vector<GuestPool>& pools, uint64_t a, uint64_t n) {
        if (!n) return nullptr;
        for (uint32_t i = at_or_below(pools, a); i != kNone; i = pools[i].outer) {
            if (pools[i].reach <= a || pools[i].reach - a < n) break;
            if (pools[i].hi > a && pools[i].hi - a >= n) return &pools[i];
        }
        return nullptr;
    }
    /// The game's own pool holding a, by the bounds it was made with, else null
    static const GuestPool* made_over(const std::vector<GuestPool>& pools, uint64_t a) {
        for (uint32_t i = at_or_below(pools, a); i != kNone && pools[i].reach > a; i = pools[i].outer)
            if (a >= pools[i].glo && a < pools[i].ghi) return &pools[i];
        return nullptr;
    }
    /// Whether a pool overlaps [a, b)
    static bool overlapping(const std::vector<GuestPool>& pools, uint64_t a, uint64_t b) {
        if (b <= a) return false;
        for (uint32_t i = at_or_below(pools, b - 1); i != kNone && pools[i].reach > a; i = pools[i].outer)
            if (pools[i].hi > a) return true;
        return false;
    }
};
