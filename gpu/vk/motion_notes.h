/* What the upscaler's motion needs of each object drawn, off the renderer's thread (RX_VK_MOTION_THREAD; vk_draw.cpp, motion_later). No Vulkan here:
   tests/test_motion_notes.py runs it.
   Queue (after Longshot Oberon's AN1): work one thread leaves to a helper, in order, and can take back.
   Still: which rigid objects are worth noting at all. */
#pragma once

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <memory>
#include <mutex>
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif

namespace mkwvk::motion_notes {

/// The renderer puts an item in a short ring and goes on. The helper looks at it every so often and does what it finds; finish() is where all of it has to be
/// done: what the helper has not come to is done there and then by the thread that asks. Nobody is ever woken, and a helper that gets no time costs no more
/// than the work done in place did. One item at a time, in the order they were put, whichever thread does them
template <class Item, uint32_t kSize>
class Queue {
    static_assert(kSize && !(kSize & (kSize - 1)));

public:
    using Work = void (*)(const Item& item, bool helper);   // (helper: the thread that looks, not one that finishes)
    explicit Queue(Work work) : work_(work), ring_(new Item[kSize]) {}

    /// (one thread, always the same) A full ring is finished first
    void put(const Item& item) {
        const uint64_t at = put_.load(std::memory_order_relaxed);
        if (at - done_seen_ >= kSize && at - (done_seen_ = done_.load(std::memory_order_acquire)) >= kSize) {
            full_.fetch_add(1, std::memory_order_relaxed);
            finish();
            done_seen_ = at;
        }
        ring_[at & (kSize - 1)] = item;
        put_.store(at + 1, std::memory_order_release);
    }
    /// (any thread) Back once all that was put before is done
    void finish() {
        const uint64_t want = put_.load(std::memory_order_acquire);
        if (done_.load(std::memory_order_acquire) >= want) return;
        wanted_.store(true, std::memory_order_relaxed);   // (the helper lets go after the item it is at)
        for (int spins = 0; !mu_.try_lock(); spins++) {
            if (spins == 2000) {   // (it was taken off its core with one half done)
                mu_.lock();
                break;
            }
#if defined(__x86_64__) || defined(_M_X64)
            _mm_pause();
#endif
        }
        uint64_t at = done_.load(std::memory_order_relaxed), n = 0;
        for (; at < want; n++) {
            work_(ring_[at & (kSize - 1)], false);
            done_.store(++at, std::memory_order_release);
        }
        wanted_.store(false, std::memory_order_relaxed);
        mu_.unlock();
        taken_back_.fetch_add(n, std::memory_order_relaxed);
    }
    /// (the helper) Does what there is, or part of it when another thread wants to finish. How many
    uint32_t look() {
        uint32_t n = 0;
        while (done_.load(std::memory_order_relaxed) != put_.load(std::memory_order_acquire) && !wanted_.load(std::memory_order_relaxed)) {
            std::lock_guard lock(mu_);   // (an item at a time: finish() never waits for more than one)
            const uint64_t at = done_.load(std::memory_order_relaxed);
            if (at == put_.load(std::memory_order_acquire)) break;
            work_(ring_[at & (kSize - 1)], true);
            done_.store(at + 1, std::memory_order_release);
            n++;
        }
        return n;
    }
    struct Counts { uint64_t put, taken_back, full; };   // (since the start)
    Counts counts() const { return {put_.load(std::memory_order_relaxed), taken_back_.load(std::memory_order_relaxed), full_.load(std::memory_order_relaxed)}; }

private:
    const Work work_;
    const std::unique_ptr<Item[]> ring_;
    alignas(64) std::atomic<uint64_t> put_{0};   // (the putting thread's line)
    uint64_t done_seen_ = 0;
    alignas(64) std::atomic<uint64_t> done_{0};  // (written with mu_ held)
    std::atomic<bool> wanted_{false};
    std::mutex mu_;
    std::atomic<uint64_t> taken_back_{0}, full_{0};
};

/// The upscale looks at each rigid object noted, finds nearly all of them where they were a frame before, and gives those no motion of their own
/// (vk_temporal.cpp, actor_motion). This says it before they are noted: an object is, when one of its model's copies is not where one was the frame before,
/// and for kAfter frames more (a thing that moves every other frame). A model is noted with all its copies of a frame or with none, since the upscale's rules
/// for a model drawn once are other ones than for several. It pairs an object with itself a frame before: so the first frame of a movement has the camera's
/// motion alone, and nothing else is another. The first object of a frame is always noted, which empties what a frame without an upscale left
class Still {
public:
    static constexpr uint32_t kTab = 1u << 13, kFull = kTab / 4 * 3, kAfter = 16;
    struct Counts { uint64_t asked = 0, still = 0, noted = 0; } counts;

    Still() : now_(new Set), was_(new Set), models_(new Model[kTab]()) {}
    /// (one thread at a time, frames in order) pose: its 3 x 4 matrix and its origin
    bool note(uint64_t frame, uint64_t model, const float (&pose)[15]) {
        const bool first = frame != frame_;
        if (first) {
            known_ = frame == frame_ + 1 && !now_->full;
            std::swap(now_, was_), now_->clear();
            frame_ = frame;
        }
        const uint64_t h = hash(model, pose);
        now_->add(h);
        Model& m = of(model);
        const bool begun = m.frame == frame;   // (a copy of it was drawn in this frame before)
        m.frame = frame;
        if (first && (m.from > frame || m.until < frame)) m.from = m.until = frame;
        if (known_ && !was_->has(h)) {
            if (m.until < frame) m.from = begun ? frame + 1 : frame;
            m.until = frame + kAfter;
        }
        counts.asked++;
        const bool wanted = !known_ || (m.from <= frame && frame <= m.until);
        return ++(wanted ? counts.noted : counts.still), wanted;
    }

private:
    struct Set {
        uint32_t turn = 1, n = 0, turns[kTab]{};
        uint64_t keys[kTab]{};
        bool full = false;
        void clear() {
            n = 0, full = false;
            if (!++turn) std::memset(turns, 0, sizeof turns), turn = 1;
        }
        void add(uint64_t h) {
            for (uint32_t i = (uint32_t)h & (kTab - 1);; i = (i + 1) & (kTab - 1)) {   // (it ends: a quarter stays free)
                if (turns[i] == turn && keys[i] == h) return;
                if (turns[i] == turn) continue;
                if (n == kFull) return void(full = true);
                turns[i] = turn, keys[i] = h, n++;
                return;
            }
        }
        bool has(uint64_t h) const {
            for (uint32_t i = (uint32_t)h & (kTab - 1); turns[i] == turn; i = (i + 1) & (kTab - 1))
                if (keys[i] == h) return true;
            return false;
        }
    };
    struct Model { uint64_t key, frame, from, until; };
    static uint64_t hash(uint64_t model, const float (&pose)[15]) {
        uint64_t w[8]{}, h = model ^ 0x9E3779B97F4A7C15ull;
        std::memcpy(w, pose, sizeof pose);
        for (const uint64_t v : w) h = (h ^ v) * 0xFF51AFD7ED558CCDull, h ^= h >> 32;
        return h;
    }
    Model& of(uint64_t model) {
        const uint64_t key = model + 1;   // (0: a free place)
        if (models_used_ == kFull) std::fill_n(models_.get(), kTab, Model{}), models_used_ = 0;   // (areas long left: what moves is found again at once)
        for (uint32_t i = (uint32_t)((key * 0x9E3779B97F4A7C15ull) >> 51);; i = (i + 1) & (kTab - 1)) {   // (kTab is 2^13)
            Model& m = models_[i];
            if (m.key == key) return m;
            if (!m.key) return models_used_++, m.key = key, m;
        }
    }
    std::unique_ptr<Set> now_, was_;
    std::unique_ptr<Model[]> models_;
    uint32_t models_used_ = 0;
    uint64_t frame_ = ~0ull - 1;   // (no frame's)
    bool known_ = false;           // (was_ holds all of the frame before)
};

}  // namespace mkwvk::motion_notes
