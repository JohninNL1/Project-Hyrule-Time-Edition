// Learned texture admission and persistence, independent of Vulkan.
#pragma once

#include <algorithm>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iterator>
#include <list>
#include <memory>
#include <mutex>
#include <span>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#if defined(_WIN32) && !defined(__PROSPERO__)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace mkwvk::texture_ahead {

constexpr int64_t kSettleMs = 1000;
constexpr int64_t kStaleMs = 120000;
constexpr int64_t kLearnMs = 90000;
constexpr uint64_t kReserveBytes = 64ull << 20;
constexpr uint64_t kFrameBytes = 4ull << 20;
constexpr int64_t kFrameNs = 2000000;
constexpr uint64_t kLearnFrameBytes = 1ull << 20;
constexpr int64_t kLearnFrameNs = 250000;
constexpr size_t kQueueMax = 1024;
constexpr size_t kDrawnMax = 16384;

struct Shape {
    uint32_t format, width, height, depth, levels, target, tile_h, tile_d, stride, flags;
    uint64_t size, layer_size;
};

// Hash the whole storage. A change outside the old sampled runs can still change a texel.
inline uint64_t identity(const Shape& shape, uint64_t gpu, const uint8_t* source) {
    if (!source || !shape.size) return 0;
    uint64_t hash = 1469598103934665603ull, nonzero = 0;
    const auto mix = [&hash](uint64_t word) { hash = (hash ^ word) * 1099511628211ull; };
    for (uint64_t v : {uint64_t(shape.format), uint64_t(shape.width), uint64_t(shape.height), uint64_t(shape.depth),
                       uint64_t(shape.levels), uint64_t(shape.target), uint64_t(shape.tile_h), uint64_t(shape.tile_d),
                       uint64_t(shape.stride), uint64_t(shape.flags), shape.size, shape.layer_size, gpu})
        mix(v);
    uint64_t i = 0;
    for (; shape.size - i >= sizeof(uint64_t); i += sizeof(uint64_t)) {
        uint64_t word;
        std::memcpy(&word, source + i, sizeof word);
        nonzero |= word;
        mix(word);
    }
    for (; i < shape.size; ++i) {
        nonzero |= source[i];
        mix(source[i]);
    }
    return nonzero ? (hash ? hash : 1) : 0;
}

inline int64_t allowance_ns(int64_t draws, int64_t budget_ns) {
    return draws >= 0 && draws < 200 ? budget_ns : 0;
}

inline bool room(uint64_t used, uint64_t budget, uint64_t reserve, uint64_t next) {
    return budget && used <= budget && reserve <= budget - used && next <= budget - used - reserve;
}

class Frame {
public:
    void reset(int64_t draws, int64_t ns, uint64_t bytes) {
        allowed_ns_ = allowance_ns(draws, ns);
        spent_ns_ = 0;
        bytes_left_ = bytes;
        read_left_ = bytes;
        learn_left_ = std::min(bytes, kLearnFrameBytes);
        learn_ns_ = 0;
    }
    bool can_run(int64_t elapsed, bool pressured) const {
        return read_left_ && can_upload(elapsed, pressured);
    }
    bool can_upload(int64_t elapsed, bool pressured) const {
        return !pressured && bytes_left_ && elapsed < allowed_ns_ - spent_ns_;
    }
    bool charge_upload(uint64_t bytes) {
        if (!bytes || bytes > bytes_left_) return false;
        bytes_left_ -= bytes;
        return true;
    }
    bool charge_read(uint64_t bytes, bool pressured) {
        if (pressured || !bytes || bytes > read_left_) return false;
        read_left_ -= bytes;
        return true;
    }
    bool charge_learning(uint64_t bytes, bool pressured) {
        if (learn_ns_ >= kLearnFrameNs || bytes > learn_left_ || !charge_read(bytes, pressured)) return false;
        learn_left_ -= bytes;
        return true;
    }
    uint64_t scan_bytes() const { return std::min(bytes_left_, read_left_); }
    void spent_learning(int64_t ns) { learn_ns_ += ns; }
    void spend(int64_t ns) { spent_ns_ += ns; }

private:
    int64_t allowed_ns_ = 0, spent_ns_ = 0;
    uint64_t bytes_left_ = 0, read_left_ = 0, learn_left_ = 0;
    int64_t learn_ns_ = 0;
};

template<class Item>
class Queue {
public:
    struct Entry {
        uint64_t gpu, size, serial;
        int64_t made_ms;
        Item item;
    };

    bool made(uint64_t gpu, uint64_t size, uint64_t serial, int64_t now, const Item& item) {
        erase_pending(gpu);
        if (made_at_.size() >= kDrawnMax && !made_at_.count(gpu)) drop_oldest();
        made_at_.insert_or_assign(gpu, Stamp{size, serial, now});
        if (pending_.size() >= kQueueMax) return false;
        order_.push_back({gpu, size, serial, now, item});
        pending_.emplace(gpu, std::prev(order_.end()));
        return true;
    }
    void gone(uint64_t gpu, uint64_t serial) {
        const auto p = pending_.find(gpu);
        if (p != pending_.end() && p->second->serial == serial) erase_pending(gpu);
        const auto m = made_at_.find(gpu);
        if (m != made_at_.end() && m->second.serial == serial) made_at_.erase(m);
    }
    void gone_range(uint64_t gpu, uint64_t size) {
        const auto overlaps = [=](uint64_t at, uint64_t n) {
            return at <= gpu ? gpu - at < n : at - gpu < size;
        };
        for (auto it = order_.begin(); it != order_.end();) {
            if (overlaps(it->gpu, it->size)) {
                pending_.erase(it->gpu);
                it = order_.erase(it);
            } else {
                ++it;
            }
        }
        std::erase_if(made_at_, [&](const auto& entry) { return overlaps(entry.first, entry.second.size); });
    }
    // Learn at most once for this live serial. Cancel its pending work when demand reaches it first.
    bool learn(uint64_t gpu, uint64_t serial, int64_t now) {
        auto m = made_at_.find(gpu);
        if (m == made_at_.end() || m->second.serial != serial) return false;
        const int64_t age = now - m->second.made_ms;
        made_at_.erase(m);
        erase_pending(gpu);
        return age >= 0 && age <= kLearnMs;
    }
    bool take(int64_t now, Entry* entry, uint64_t max_bytes = UINT64_MAX) {
        if (order_.empty() || now - order_.front().made_ms < kSettleMs || order_.front().size > max_bytes) return false;
        *entry = order_.front();
        erase_pending(entry->gpu);
        return now - entry->made_ms <= kStaleMs;
    }
    size_t trim(int64_t now) {
        size_t stale = 0;
        while (!order_.empty() && now - order_.front().made_ms > kStaleMs) {
            erase_pending(order_.front().gpu);
            ++stale;
        }
        return stale;
    }
    size_t waiting() const { return pending_.size(); }

private:
    struct Stamp { uint64_t size, serial; int64_t made_ms; };
    using Iter = typename std::list<Entry>::iterator;
    std::list<Entry> order_;
    std::unordered_map<uint64_t, Iter> pending_;
    std::unordered_map<uint64_t, Stamp> made_at_;

    void drop_oldest() {   // (full: an eighth, not all of them: Longshot #4441)
        std::vector<int64_t> times;
        times.reserve(made_at_.size());
        for (const auto& [gpu, stamp] : made_at_) times.push_back(stamp.made_ms);
        std::nth_element(times.begin(), times.begin() + kDrawnMax / 8, times.end());
        const int64_t before = times[kDrawnMax / 8];
        size_t left = kDrawnMax / 8;   // (of one time, no more than that either)
        std::erase_if(made_at_, [&](const auto& entry) { return left && entry.second.made_ms <= before && left--; });
    }
    void erase_pending(uint64_t gpu) {
        const auto p = pending_.find(gpu);
        if (p == pending_.end()) return;
        order_.erase(p->second);
        pending_.erase(p);
    }
};

constexpr uint32_t kDrawnMagic = 0x4454534c, kDrawnVersion = 4;

class Learned {
public:
    bool knows(uint64_t key) const { return key && keys_.count(key); }
    size_t size() const { return keys_.size(); }
    bool remember(uint64_t key) {
        if (!key || knows(key)) return false;
        if (keys_.size() == kDrawnMax) {   // (full: the eighth learned first goes, not all of it: Longshot #4441)
            for (size_t i = 0; i < kDrawnMax / 8; ++i) keys_.erase(ordered_[i]);
            ordered_.erase(ordered_.begin(), ordered_.begin() + kDrawnMax / 8);
        }
        keys_.insert(key);
        ordered_.push_back(key);
        return true;
    }
    std::span<const uint64_t> snapshot() const { return ordered_; }
    void reserve() {
        keys_.reserve(kDrawnMax);
        ordered_.reserve(kDrawnMax);
    }
    bool load(const char* path) {
        const auto close = [](std::FILE* file) { std::fclose(file); };
        const std::unique_ptr<std::FILE, decltype(close)> opened(std::fopen(path, "rb"), close);
        std::FILE* file = opened.get();
        if (!file) return false;
        uint32_t head[2]{};
        uint64_t count = 0;
        Learned checked;
        bool ok = std::fread(head, sizeof head, 1, file) == 1 && head[0] == kDrawnMagic && head[1] == kDrawnVersion &&
                  std::fread(&count, sizeof count, 1, file) == 1 && count <= kDrawnMax;
        for (uint64_t i = 0; ok && i < count; ++i) {
            uint64_t key = 0;
            ok = std::fread(&key, sizeof key, 1, file) == 1 && checked.remember(key);
        }
        ok = ok && std::fgetc(file) == EOF && !std::ferror(file);
        if (ok) *this = std::move(checked);
        return ok;
    }
    bool save(const char* path) const { return save_snapshot(path, snapshot()); }
    static bool save_snapshot(const char* path, std::span<const uint64_t> keys) {
        if (keys.size() > kDrawnMax) return false;
        const std::string tmp = std::string(path) + ".tmp";
        std::FILE* file = std::fopen(tmp.c_str(), "wb");
        if (!file) return false;
        const uint32_t head[2] = {kDrawnMagic, kDrawnVersion};
        const uint64_t count = keys.size();
        bool ok = std::fwrite(head, sizeof head, 1, file) == 1 && std::fwrite(&count, sizeof count, 1, file) == 1;
        if (ok && count) ok = std::fwrite(keys.data(), sizeof(uint64_t), keys.size(), file) == keys.size();
        ok = std::fclose(file) == 0 && ok;
        if (ok) {
#if defined(_WIN32) && !defined(__PROSPERO__)
            ok = MoveFileExA(tmp.c_str(), path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != 0;
#else
            ok = std::rename(tmp.c_str(), path) == 0;
#endif
        }
        if (!ok) std::remove(tmp.c_str());
        return ok;
    }

private:
    std::unordered_set<uint64_t> keys_;
    std::vector<uint64_t> ordered_;
};

// One owned worker and at most one accepted save. Its mutex never covers filesystem work.
class CacheIo {
public:
    using Read = bool (*)(Learned&);
    using Write = bool (*)(std::span<const uint64_t>);
    using Cleanup = void (*)();
    enum class SaveResult { None, Saved, Failed };

    ~CacheIo() { close(); }
    bool start(Read read, Write write, Cleanup cleanup = nullptr) {
        std::unique_lock lock(mu_, std::try_to_lock);
        if (!lock || stopping_) return false;
        if (thread_.joinable()) return true;
        try {
            thread_ = std::thread([=, this] { run(read, write, cleanup); });
        } catch (const std::exception&) {
            return false;
        }
        return true;
    }
    bool poll_load(Learned& loaded, bool& from_disk) {
        std::unique_lock lock(mu_, std::try_to_lock);
        if (!lock || !has_loaded_ || stopping_) return false;
        loaded = std::move(loaded_);
        from_disk = from_disk_;
        has_loaded_ = false;
        return true;
    }
    bool publish(std::span<const uint64_t> keys) {
        std::unique_lock lock(mu_, std::try_to_lock);
        if (!lock || stopping_ || !write_ready_ || writing_ || result_ != SaveResult::None ||
            keys.size() > kDrawnMax)
            return false;
        write_buffer_.assign(keys.begin(), keys.end());
        writing_ = true;
        lock.unlock();
        work_.notify_one();
        return true;
    }
    SaveResult poll_save() {
        std::unique_lock lock(mu_, std::try_to_lock);
        if (!lock) return SaveResult::None;
        const SaveResult got = result_;
        result_ = SaveResult::None;
        return got;
    }
    void close() {
        std::thread thread;
        {
            std::lock_guard lock(mu_);
            stopping_ = true;
            thread = std::move(thread_);
        }
        work_.notify_one();
        if (thread.joinable()) thread.join();
    }

private:
    void run(Read read, Write write, Cleanup cleanup) {
        Learned loaded;
        std::vector<uint64_t> buffer;
        bool read_ok = false;
        try {
            read_ok = read(loaded);
            loaded.reserve();
            buffer.reserve(kDrawnMax);
        } catch (const std::exception&) {
            // Resident status is still published. An unavailable write buffer declines saves.
        }
        std::unique_lock lock(mu_);
        loaded_ = std::move(loaded);
        from_disk_ = read_ok;
        has_loaded_ = true;
        write_ready_ = buffer.capacity() >= kDrawnMax;
        write_buffer_ = std::move(buffer);
        while (true) {
            work_.wait(lock, [&] { return stopping_ || writing_; });
            if (!writing_) break;
            lock.unlock();
            bool ok = false;
            try {
                ok = write(write_buffer_);
            } catch (const std::exception&) {
                // Leave the previous file in place, and allow the replay owner to retry.
            }
            lock.lock();
            result_ = ok ? SaveResult::Saved : SaveResult::Failed;
            writing_ = false;
        }
        lock.unlock();
        if (cleanup) cleanup();
    }

    std::mutex mu_;
    std::condition_variable work_;
    std::thread thread_;
    Learned loaded_;
    std::vector<uint64_t> write_buffer_;
    bool has_loaded_ = false, from_disk_ = false, write_ready_ = false, writing_ = false, stopping_ = false;
    SaveResult result_ = SaveResult::None;
};

}  // namespace mkwvk::texture_ahead
