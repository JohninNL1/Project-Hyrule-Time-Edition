// When an import that no pool of the game covers any more goes back to the driver (vk_memory.cpp imports_dead_give_back;
// Longshot #3438, by way of Longshot Oberon).
//
// A pool is imported at its first binding, and the import stays for as long as anything binds it. When the game drops the pool
// (a change of area lets the old one's go) nothing binds there until a new pool is made over it, and the import stayed, its
// memory held for the GPU. One goes back once it has been outside every pool and unbound for kDeadSubmits submissions, the GPU
// is past its last binding, and the replay has replayed whole every submission the game had queued when it was first seen
// outside: work queued before the pool was dropped may still bind it, and a queue stopped at a wait holds such work back while
// the others go on. While memory is short the wait is kDeadSubmitsPressed. Pure: tests/guest_pool_table_test.cpp.
#pragma once
#include <cstdint>

namespace import_dead {

constexpr uint64_t kDeadSubmits = 600, kDeadSubmitsPressed = 60;

/// Whether it goes back now. since: the recording being made when it was first seen outside (0: inside a pool at the last look);
/// handed: the newest value the game had been given then; rec: the recording being made now; replayed: the newest value up to
/// which every submission is replayed whole; last: the newest submission that bound it; completed: the GPU's progress
constexpr bool due(uint64_t since, uint64_t handed, uint64_t rec, uint64_t replayed, uint64_t last, uint64_t completed, bool pressed) {
    if (!since || last > completed || replayed < handed) return false;
    const uint64_t wait = pressed ? kDeadSubmitsPressed : kDeadSubmits;
    return rec >= since + wait && rec > last + wait;
}

}  // namespace import_dead
