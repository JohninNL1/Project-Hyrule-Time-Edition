// Which texture an eviction takes first (vk_texture.cpp; Longshot #2810, the SIEVE of NSDI 2024). Pure: tests/test_sieve_evict.py.
//
// By the last use alone, textures seen once (a cutscene, a fly-by) push out ground and characters that were used all along and are
// out of sight for a moment. So each texture has one bit: set when it is used again in a later frame, cleared when an eviction that
// could have taken it leaves it. Those without the bit go first, the least recently used of them before the others.
#pragma once
#include <atomic>
#include <cstdint>

namespace sieve_evict {

/// A use in frame_no (the recording threads store the same values)
inline void touch(std::atomic<uint8_t>& visited, uint64_t& last_frame, uint64_t frame_no) {
    const uint64_t prev = __atomic_load_n(&last_frame, __ATOMIC_RELAXED);
    if (prev == frame_no) return;
    if (prev && !visited.load(std::memory_order_relaxed)) visited.store(1, std::memory_order_relaxed);
    __atomic_store_n(&last_frame, frame_no, __ATOMIC_RELAXED);
}
inline bool before(uint8_t a_visited, uint64_t a_last, uint8_t b_visited, uint64_t b_last) {
    return a_visited != b_visited ? a_visited < b_visited : a_last < b_last;
}

}  // namespace sieve_evict
