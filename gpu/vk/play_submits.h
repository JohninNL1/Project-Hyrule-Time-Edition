// How many submissions were made since one, not counting those made while the game's menu was up (vk_memory.cpp imports_give_back).
//
// An import counts as idle by the submissions made since it was last bound. The pause menu draws no world, so a few minutes in it
// made every import of the area idle, they were given back, and the first frames after the menu imported them all again.
// Header-only, no Vulkan: tests/test_play_submits.py checks it without a GPU.
#pragma once
#include <algorithm>
#include <cstdint>
#include <deque>

class PlaySubmits {
public:
    /// A recording of this value begins, with the menu up or not (values rise; one resumed late with an older value is left out)
    void note(uint64_t value, bool menu) {
        if (value <= newest) return;
        if (menu) {
            if (!spans.empty() && spans.back().second == newest) spans.back().second = value;
            else spans.push_back({value, value});
            if (spans.size() > kSpans) spans.pop_front();   // (its submissions count as play again: idle a little sooner)
        }
        newest = value;
    }
    /// The submissions after `last` up to the newest that were not made in a menu
    uint64_t since(uint64_t last) const {
        if (last >= newest) return 0;
        uint64_t n = newest - last;
        for (auto it = spans.rbegin(); it != spans.rend() && it->second > last; ++it)
            n -= it->second - std::max(it->first - 1, last);
        return n;
    }

private:
    static constexpr size_t kSpans = 256;
    std::deque<std::pair<uint64_t, uint64_t>> spans;   // (first and last value made in one visit to the menu, oldest first)
    uint64_t newest = 0;
};
