/* RX_VK_CO_BYTES=1 (a test's, off unless set; with RX_VK_OVERLAP2=4): which bytes of a learned page the game changes at a frame's end.
   console_order.h knows pages only. A bind the GPU writes itself cannot be a copy, so one on a learned page holds its frame; but a page
   is 4 KB, and what the GPU writes there may lie beside what the game changes. This looks at the pages where the frame's wait was the
   plain one: the GPU is idle until the signal, so what differs between the two is the game's. */
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <mutex>
#include <utility>
#include <vector>

namespace console_order {

class ChangedBytes {
public:
    static constexpr uint32_t kPage = 4096, kBlock = 64;
    static constexpr size_t kMostRanges = 4096, kShown = 24;

    /// The learned pages; those known before keep what was found
    void pages(std::vector<uint32_t> now) {
        std::lock_guard lock(mu_);
        std::map<uint32_t, uint64_t> kept;
        for (const uint32_t p : now) {
            const auto it = blocks_.find(p);
            kept[p] = it == blocks_.end() ? 0 : it->second;
        }
        blocks_.swap(kept);
    }
    /// read(page): its bytes, null when it is not there
    template <class Read>
    void begin(Read read) {
        std::lock_guard lock(mu_);
        was_.clear();
        for (const auto& [p, b] : blocks_)
            if (const uint8_t* q = read(p)) was_.emplace_back(p, std::vector<uint8_t>(q, q + kPage));
        looking_ = true;
    }
    template <class Read>
    void end(Read read) {
        std::lock_guard lock(mu_);
        if (!std::exchange(looking_, false)) return;
        looks_++;
        for (const auto& [p, was] : was_) {
            const auto it = blocks_.find(p);
            const uint8_t* q = it == blocks_.end() ? nullptr : read(p);
            if (!q) continue;
            for (uint32_t i = 0; i < kPage / kBlock; i++)
                if (std::memcmp(q + i * kBlock, was.data() + i * kBlock, kBlock)) it->second |= 1ull << i;
        }
    }
    /// Whether the range has a block the game was seen to change
    bool touches(uint64_t guest, uint64_t size) const {
        std::lock_guard lock(mu_);
        return on_changed(guest, size);
    }
    /// A range on a learned page that was bound where it lies
    void left(uint64_t guest, uint64_t size) {
        std::lock_guard lock(mu_);
        if (ranges_.size() < kMostRanges || ranges_.count({guest, size})) ranges_[{guest, size}]++;
    }
    void report(double frames, void (*say)(const char*)) {
        std::lock_guard lock(mu_);
        if (!looks_ && ranges_.empty()) return;
        std::vector<std::pair<int64_t, std::pair<uint64_t, uint64_t>>> top;
        int64_t on = 0, beside = 0;
        for (const auto& [r, n] : ranges_) top.push_back({n, r}), (on_changed(r.first, r.second) ? on : beside) += n;
        size_t blocks = 0;
        for (const auto& [p, b] : blocks_) blocks += (size_t)__builtin_popcountll(b);
        char line[256];
        snprintf(line, sizeof line, "vk: console order, the game's own bytes: %lld looks at %zu pages, %zu blocks of %u bytes changed; binds left in place: %.1f a "
                 "frame on bytes the game changes, %.1f beside them", (long long)looks_, blocks_.size(), blocks, kBlock, on / frames, beside / frames);
        say(line);
        std::stable_sort(top.begin(), top.end(), [](const auto& a, const auto& b) { return a.first > b.first; });
        for (size_t i = 0; i < std::min(top.size(), kShown); i++) {
            const auto [guest, size] = top[i].second;
            snprintf(line, sizeof line, "vk: console order, left in place: %#llx +%#llx: %.1f a frame, %s them", (unsigned long long)guest, (unsigned long long)size,
                     top[i].first / frames, on_changed(guest, size) ? "on" : "beside");
            say(line);
        }
        ranges_.clear(), looks_ = 0;
    }

private:
    bool on_changed(uint64_t guest, uint64_t size) const {
        if (!size) return false;
        const uint64_t end = guest + size;
        for (auto it = blocks_.lower_bound((uint32_t)(guest / kPage)); it != blocks_.end() && (uint64_t)it->first * kPage < end; ++it) {
            const uint64_t at = (uint64_t)it->first * kPage;
            const uint64_t a = guest > at ? (guest - at) / kBlock : 0, b = std::min<uint64_t>((end - 1 - at) / kBlock, 63);
            if (it->second >> a & (b - a == 63 ? ~0ull : (1ull << (b - a + 1)) - 1)) return true;
        }
        return false;
    }

    mutable std::mutex mu_;
    std::map<uint32_t, uint64_t> blocks_;   // (a learned page: a bit for each of its blocks the game changed)
    std::vector<std::pair<uint32_t, std::vector<uint8_t>>> was_;
    std::map<std::pair<uint64_t, uint64_t>, int64_t> ranges_;
    int64_t looks_ = 0;
    bool looking_ = false;
};

}  // namespace console_order
