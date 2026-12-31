// (hyrule) What play drew for the first time, kept for the next start: tests/test_play_ahead.py.
//
// On the PS5 everything is prepared on the PC, and a first draw only reads: its shader from the package (2 ms) and its pipeline (0.5 ms),
// on the thread that draws. In open country's first minute that was 1,694 shaders and 3.4 seconds (a console, 2026-12-31), 20 and more of
// them in some frames: the picture stood still for 80 ms. The renderer can read them on other cores (vk_programs.cpp LoadJob), but the
// game makes all of its 6,692 programs at the start, so its create calls do not say which ones the player's places need. These lists do.
//
// Notes: the rows play met, each key once, in memory only on the thread that draws. append: out to the file on another thread.
// Feed: how many of the last sessions' rows may be asked for now, and after them of the start list's (nx2/start_list.py): the programs that
// recorded tours of the whole game met first, for the places this player has not been to yet.
#pragma once

#include <cstdint>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <string>
#include <unordered_set>
#include <vector>

namespace play_ahead {

class Notes {
public:
    /// row: a row's bytes; most: no more rows than this, the file's among them
    Notes(size_t row, size_t most) : row_(row), most_(most) {}
    /// A row play met. False: known, or there are enough
    bool add(uint64_t key, const void* row) {
        std::lock_guard lk(mu_);
        if (known_.size() >= most_ || !known_.insert(key).second) return false;
        const auto* p = (const uint8_t*)row;
        held_.insert(held_.end(), p, p + row_);
        return true;
    }
    /// A row the file has
    void known(uint64_t key) {
        std::lock_guard lk(mu_);
        known_.insert(key);
    }
    /// What was added since the last time
    std::vector<uint8_t> take() {
        std::lock_guard lk(mu_);
        return std::move(held_);
    }

private:
    std::mutex mu_;
    std::unordered_set<uint64_t> known_;
    std::vector<uint8_t> held_;
    const size_t row_, most_;
};

/// The rows to the end of path's whole ones: a row cut short (the console switched off) is written over. A file whose head is not
/// this one (another build's) begins again. Nothing to write: nothing done
inline bool append(const std::string& path, const void* head, size_t head_size, size_t row, const std::vector<uint8_t>& rows) {
    if (rows.empty()) return true;
    FILE* f = fopen(path.c_str(), "r+b");
    long at = 0;
    if (f) {
        std::vector<uint8_t> had(head_size);
        if (fread(had.data(), 1, head_size, f) == head_size && !std::char_traits<char>::compare((const char*)had.data(), (const char*)head, head_size) &&
            !fseek(f, 0, SEEK_END)) {
            const long end = ftell(f);
            if (end >= (long)head_size) at = end - (end - (long)head_size) % (long)row;
        }
        if (!at) fclose(f), f = nullptr;
    }
    if (!f) {
        f = fopen(path.c_str(), "wb");
        if (!f) return false;
        if (fwrite(head, 1, head_size, f) != head_size) return fclose(f), false;
    } else if (fseek(f, at, SEEK_SET)) {
        return fclose(f), false;
    }
    const bool ok = fwrite(rows.data(), 1, rows.size(), f) == rows.size();
    return !fclose(f) && ok;
}

/// The rows of path, whole ones only; none with another head
inline std::vector<uint8_t> read(const std::string& path, const void* head, size_t head_size, size_t row) {
    std::vector<uint8_t> rows, had(head_size);
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) return rows;
    if (fread(had.data(), 1, head_size, f) == head_size && !std::char_traits<char>::compare((const char*)had.data(), (const char*)head, head_size) &&
        !fseek(f, 0, SEEK_END)) {
        const long end = ftell(f);
        if (end > (long)head_size && !fseek(f, (long)head_size, SEEK_SET)) {
            rows.resize((size_t)(end - (long)head_size) / row * row);
            if (fread(rows.data(), 1, rows.size(), f) != rows.size()) rows.clear();
        }
    }
    fclose(f);
    return rows;
}

class Feed {
public:
    static constexpr size_t kTurn = 64;          // (asked for at once: a draw that needs one of them never waits behind the rest)
    static constexpr int64_t kShown = 60;        // (pictures first: the start reads the game's own files meanwhile)
    static constexpr uint64_t kRoomMb = 1536;    // (above what lets pipelines made ahead go again: RX_VK_KEPT_READY_PRESSURE_MB, 1280)
    static constexpr uint64_t kStartRoomMb = 2560;   // (the start list: the places it is for need memory too, a busy one 2 GB more)
    /// start_list: the start list's rows. They wait for a calm picture (a title, a menu, a loading screen) and for memory, and never give up
    explicit Feed(size_t rows, bool start_list = false) : rows_(rows), start_list_(start_list) {}
    /// How many to ask for now. shown: the game's pictures so far; waiting: asked for and not loaded yet; room_mb: free memory
    size_t next(int64_t shown, size_t waiting, uint64_t room_mb, bool calm = true) {
        if (done() || shown < kShown || waiting) return 0;
        if (start_list_ && (!calm || room_mb < kStartRoomMb)) return 0;
        if (room_mb < kRoomMb) return short_ = true, 0;
        const size_t n = rows_ - given_ < kTurn ? rows_ - given_ : kTurn;
        given_ += n;
        return n;
    }
    bool done() const { return short_ || given_ >= rows_; }
    bool short_of_memory() const { return short_; }
    size_t given() const { return given_; }

private:
    size_t rows_, given_ = 0;
    bool short_ = false;
    const bool start_list_;
};

/// RX_VK_START_LIST=<programs>: how many of the start list's rows are looked at (4,000; 0 or off: none)
inline size_t start_most(const char* e) {
    char* end = nullptr;
    const long n = e ? std::strtol(e, &end, 10) : 4000;
    return e && end == e ? 0 : (size_t)std::clamp(n, 0l, 20000l);
}

}  // namespace play_ahead
