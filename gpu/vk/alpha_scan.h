// (after Longshot Oberon's MT_ALPHA) Whether any of a big ASTC texture's blocks may hold alpha, read by the asking thread and the
// renderer's own workers (vk_jobs.h) together: a texture with none is read to its last block, tens of megabytes on the render thread as
// an area loads. No thread is made, and none is waited for that has not begun: the asking thread takes parts until there are none left,
// so with every worker busy it reads all of them itself, as before. The answer is the one a single read from the first block to the
// last gives (vk_texture.cpp astc_storage_alpha); nothing is kept of it, neither in a file nor in memory.
#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <memory>
#include <thread>

namespace mkwvk::alpha_scan {

inline constexpr uint64_t kFrom = 2ull << 20;   // (bytes: what is smaller is read before a worker would have come)
inline constexpr uint64_t kPart = 4096;         // (blocks a thread takes at a time, 64 KB)

struct Work {
    const uint8_t* blocks = nullptr;
    uint64_t count = 0, parts = 0;
    std::atomic<uint64_t> next{0}, finished{0};
    std::atomic<bool> alpha{false}, valid{false};
};

/// Parts taken until there are none left. One that comes too late takes none, and reads nothing
template <class Kind>
void help(Work& w, const Kind& kind) {
    for (uint64_t i; (i = w.next.fetch_add(1, std::memory_order_relaxed)) < w.parts;) {
        bool valid = false;
        const uint64_t end = std::min(w.count, (i + 1) * kPart);
        for (uint64_t b = i * kPart; b < end && !w.alpha.load(std::memory_order_relaxed); b++) {
            const int a = kind(w.blocks + b * 16);
            if (a > 0) w.alpha.store(true, std::memory_order_relaxed);
            valid |= a >= 0;
        }
        if (valid) w.valid.store(true, std::memory_order_relaxed);
        w.finished.fetch_add(1, std::memory_order_release);
    }
}

/// size bytes of 16-byte blocks, all of them readable: 1 when kind says 1 of any, else 0 when it says 0 of any, else -1.
/// push(fn): fn run by a worker, some time or other
template <class Kind, class Push>
int scan(const uint8_t* blocks, uint64_t size, const Kind& kind, int helpers, const Push& push) {
    const auto w = std::make_shared<Work>();   // (the workers' too: one may come to it after the answer was given)
    w->blocks = blocks, w->count = size / 16, w->parts = (w->count + kPart - 1) / kPart;
    for (int i = 0; i < helpers; i++) push([w, kind] { help(*w, kind); });
    help(*w, kind);
    for (int i = 0; w->finished.load(std::memory_order_acquire) < w->parts; i++) {   // (a worker's last part, 64 KB at most)
        if (i < 64) std::this_thread::yield();
        else std::this_thread::sleep_for(std::chrono::microseconds(50));   // (one put off its core gets it, whatever its priority)
    }
    return w->alpha.load(std::memory_order_relaxed) ? 1 : w->valid.load(std::memory_order_relaxed) ? 0 : -1;
}

} // namespace mkwvk::alpha_scan
