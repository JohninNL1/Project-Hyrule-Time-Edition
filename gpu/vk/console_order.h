// RX_VK_OVERLAP2=4 (with RX_VK_TURBO=1): the frame loop in the console's order. The rules alone, no Vulkan (after Longshot Oberon's CO1, D2 and
// D4; tests/console_order_test.cpp).
//
// The game's frame, as Oberon read it from its code (procFrame 0x8348c680, its end 0x8042cd20). While the game simulates and draws frame N, frame
// N-2 is finished on the GPU and N-1 is in flight there. At the end of N-1's work on the CPU its main thread
//   1. waits for N-2's fence (nvnSyncWait, lr 0x8042cde0),
//   2. runs RenderDisplay::calcGPU (0x80441630, six jobs): what may change only while the GPU is idle, ~20 pages a frame,
//   3. sets the event N-1's command buffers wait for (nvnEventSignal, lr 0x8348c78c), and goes on to N.
// Every read of GPU results in N is written for that: N-2's are there, N-1's may be or not, and what has to know carries its frame's number.
//
// Here the replay is the GPU's front end and it needs step 3 before it can start N-1. The plain wait at step 1 leaves it idle until the GPU's last
// pass of N-2 is done, so a frame takes the replay and the game one after the other. In the console's order:
//   1. returns once N-2 is recorded, when step 3 is still to come; the rest of that wait is owed,
//   3. pays it right after the signal: the replay goes on with N-1 meanwhile, and N starts with N-2 finished, as on the console;
//   a read of GPU results never waits for a submission newer than what the game has waited for (read_rule).
// What is left to guard is step 2, which now runs while the GPU finishes N-2: WindowPages.
//
// What differs from Oberon's: Guard. The game is let on early only while nothing speaks against it: a learned page that could not be bound as a copy
// (held), a page learned just now (the frames after it wait as before while more are looked for), little free memory, or a search variant
// the prepared package does not have (off for the session). In all of these the wait is the plain one.
#pragma once

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <iterator>
#include <memory>
#include <unordered_map>
#include <utility>
#include <vector>

namespace console_order {

/// What a read of GPU results waits for before the CPU goes on
enum class Read {
    Nothing,   // what wrote the range last is done
    Newer,     // the frame in flight writes it: the console's CPU reads what is there, and so does this one
    Writer,    // written by the frame the game was let on ahead of: that writer's part of it
    Owed,      // the same, with a newer writer over it: that whole frame
};
/// writer: the newest submission that wrote any of the range (its timeline value; 0: none), done: how far the GPU is, owed: the
/// fence the game was let on with before the GPU had reached it (0: none, all it has waited for is done)
inline Read read_rule(uint64_t writer, uint64_t done, uint64_t owed) {
    if (!writer || writer <= done) return Read::Nothing;
    if (!owed || owed <= done) return Read::Newer;
    return writer <= owed ? Read::Writer : Read::Owed;
}
/// What the read does by that rule: the owed frame waited for (frame), then its newest writer's part (writer). meter: the exposure's sums, which
/// the CPU reads and sets back to zero: one that lands after that is counted twice, so its newest writer is waited for whatever frame it is of,
/// as without this order (RX_VK_METER_WAIT). late: a size RX_VK_READBACK_LATE reads as it is. (Oberon's MT1 has copies of the sums instead)
struct ReadPlan { bool frame = false, writer = false; };
inline ReadPlan read_plan(Read rule, bool meter, bool late) {
    if (rule == Read::Nothing || (!meter && (rule == Read::Newer || late))) return {};
    return {rule == Read::Owed, meter || rule == Read::Writer};
}

/// The pages step 2 writes that the frame before had bound, learned as the game runs. The GPU may still read them for that
/// frame when the CPU changes them, so from then on a bind that touches one is made as a copy (vk_draw.cpp co_copy).
/// Nearly all step 2 writes is N-1's own half of double-buffered blocks, which N-2 never bound, so this stays small or empty.
/// One thread (the replay's). A page is learned after it was written under a frame once: that one time it was not guarded
class WindowPages {
public:
    static constexpr unsigned kPageShift = 12;
    static constexpr uint64_t kPages = 1ull << 27;               // (the guest window: 512 GB)
    static constexpr unsigned kChunkShift = 18;                  // (1 GB of guest memory a chunk: 32 KB of bits)
    static constexpr size_t kChunks = (size_t)(kPages >> kChunkShift);
    static constexpr size_t kMostRanges = 1u << 15;              // (a frame's distinct ranges kept: the log is 256 KB at most)
    static constexpr size_t kMostLearned = 1u << 14;
    static constexpr uint64_t kForget = 3600;                    // (frames a learned page may go unwritten before it is let go)
    static constexpr uint64_t kWarm = 240, kEvery = 7;           // (every frame noted this long after a find; one in this many else:
                                                                 // an odd count, so both halves of double-buffered blocks are looked at)

    /// The frame recorded now is over (value: its present's); the next one's binds follow
    void frame_end(uint64_t value = 0) {
        frame_++;
        prev2_.swap(prev_), prev_.swap(cur_), cur_.clear();
        prev2_noted_ = prev_noted_, prev_noted_ = noting_;
        value3_ = value2_, value2_ = value1_, value1_ = value;
        noting_ = frame_ < warm_until_ || frame_ % kEvery == 0;
        if (noting_) std::fill(std::begin(filter_), std::end(filter_), ~0ull);
        if (frame_ % 512 == 0) forget();
    }
    bool noting() const { return noting_; }
    bool any() const { return any_; }
    size_t learned() const { return learned_.size(); }
    /// How often the learned pages have changed, and each of them
    uint64_t changes() const { return changes_; }
    template <class F>
    void each_learned(F f) const {
        for (const auto& [p, at] : learned_) f(p);
    }
    uint64_t frame() const { return frame_; }

    /// (while noting()) a range bound where the game keeps it
    void note(uint64_t guest, uint64_t size) {
        if (!noting_ || !size || guest >> kPageShift >= kPages) return;
        const uint64_t a = guest >> kPageShift, b = std::min((guest + size - 1) >> kPageShift, kPages - 1);
        const uint64_t key = a << 32 | b;
        uint64_t& f = filter_[(a ^ a >> 7 ^ b << 3) & (kFilter - 1)];
        if (f == key) return;
        f = key;
        if (cur_.size() < kMostRanges) cur_.push_back(key);
        else overflowed_ = true;
    }
    /// A frame bound more ranges than are kept: some of its pages are not looked at (once: asked and cleared)
    bool overflowed() { return std::exchange(overflowed_, false); }
    /// Whether a learned page is in the range
    bool hit(uint64_t guest, uint64_t size) const {
        if (!any_ || !size) return false;
        uint64_t p = guest >> kPageShift;
        const uint64_t e = std::min((guest + size - 1) >> kPageShift, kPages - 1);
        while (p <= e) {
            const uint64_t* c = chunks_[p >> kChunkShift].get();
            if (!c) {
                p = ((p >> kChunkShift) + 1) << kChunkShift;
                continue;
            }
            const uint64_t in = p & ((1ull << kChunkShift) - 1), bit = in & 63, left = e - p;
            uint64_t w = c[in >> 6] >> bit;
            if (left < 63 - bit) w &= (2ull << left) - 1;
            if (w) return true;
            p += 64 - bit;
        }
        return false;
    }
    /// Step 2's pages (ascending or not) as the signal brings them: those the frame before bound are learned. How many are new
    size_t window(const uint32_t* pages, size_t n) {
        // (the frame before's binds: its present was recorded before this signal's job, so they are prev_)
        return find(prev_, prev_noted_, pages, n);
    }
    /// (D2) The same for the pages written between the signal and the game's wait for fence f: that frame's binds, which are
    /// one frame further back once the one after it is recorded. f: its present's value, or its last submission's before that
    size_t window_at(uint64_t f, const uint32_t* pages, size_t n) {
        const int at = place(f);
        return at == 1 ? find(prev_, prev_noted_, pages, n) : at == 2 ? find(prev2_, prev2_noted_, pages, n) : 0;
    }
    /// Which of the recorded frames fence f belongs to, when its binds were noted: 1 the last, 2 the one before it, 0 none
    int place(uint64_t f) const {
        if (f && f <= value1_ && f > value2_) return prev_noted_ ? 1 : 0;
        if (f && f <= value2_ && f > value3_) return prev2_noted_ ? 2 : 0;
        return 0;
    }
    void clear() {
        learned_.clear();
        changes_++;
        for (auto& c : chunks_) c.reset();
        any_ = false;
        warm_until_ = frame_ + kWarm;
    }

private:
    static constexpr size_t kFilter = 256;

    size_t find(const std::vector<uint64_t>& binds, bool noted, const uint32_t* pages, size_t n) {
        if (!n) return 0;
        if (any_)
            for (size_t i = 0; i < n; i++)
                if (auto it = learned_.find(pages[i]); it != learned_.end()) it->second = frame_;
        if (!noted || binds.empty()) return 0;
        sorted_.assign(pages, pages + n);
        std::sort(sorted_.begin(), sorted_.end());
        size_t added = 0;
        for (const uint64_t key : binds) {
            const uint32_t a = (uint32_t)(key >> 32), b = (uint32_t)key;
            if (b < sorted_.front() || a > sorted_.back()) continue;
            for (auto it = std::lower_bound(sorted_.begin(), sorted_.end(), a); it != sorted_.end() && *it <= b; ++it) added += learn(*it);
        }
        if (added) warm_until_ = frame_ + kWarm;
        return added;
    }
    bool learn(uint32_t page) {
        if (page >= kPages) return false;
        const auto [it, fresh] = learned_.try_emplace(page, frame_);
        if (!fresh) return false;
        changes_++;
        if (learned_.size() > kMostLearned) {   // (a pool being filled, not a frame's update: start over)
            clear();
            learned_.try_emplace(page, frame_);
        }
        auto& c = chunks_[page >> kChunkShift];
        if (!c) c = std::make_unique<uint64_t[]>((1ull << kChunkShift) / 64);
        const uint32_t in = page & ((1u << kChunkShift) - 1);
        c[in >> 6] |= 1ull << (in & 63);
        any_ = true;
        return true;
    }
    void forget() {
        for (auto it = learned_.begin(); it != learned_.end();) {
            if (frame_ - it->second < kForget) { ++it; continue; }
            const uint32_t in = it->first & ((1u << kChunkShift) - 1);
            if (auto& c = chunks_[it->first >> kChunkShift]) c[in >> 6] &= ~(1ull << (in & 63));
            it = learned_.erase(it);
            changes_++;
        }
        any_ = !learned_.empty();
    }

    std::unique_ptr<uint64_t[]> chunks_[kChunks];
    std::unordered_map<uint32_t, uint64_t> learned_;   // page -> the frame it was last written in step 2
    std::vector<uint64_t> cur_, prev_, prev2_;         // first page << 32 | last page: this frame's binds, the two before's
    uint64_t value1_ = 0, value2_ = 0, value3_ = 0;    // (the last three recorded frames' presents' values, the newest first)
    std::vector<uint32_t> sorted_;
    uint64_t filter_[kFilter]{};
    uint64_t frame_ = 0, warm_until_ = kWarm, changes_ = 0;
    bool noting_ = false, prev_noted_ = false, prev2_noted_ = false, any_ = false, overflowed_ = false;
};

/// The frames handed over, by the values the game can have a fence of: a present's, or the last submission's before it. (Its user's lock)
class Frames {
public:
    void submit(uint64_t v) { submit_ = v; }
    void present(uint64_t v) { ring_[head_++ % kRing] = {v, submit_}; }
    /// Whether fence f is a whole frame's
    bool ends(uint64_t f) const {
        if (!f) return false;
        for (const Frame& e : ring_)
            if (e.present == f || (e.present && e.submit == f)) return true;
        return false;
    }

private:
    static constexpr size_t kRing = 16;
    struct Frame { uint64_t present = 0, submit = 0; };
    Frame ring_[kRing]{};
    uint64_t submit_ = 0;
    size_t head_ = 0;
};

/// Whether the game may be let on early. What speaks against it is told by the replay's thread (hold, learned, off) before it says a frame is
/// recorded; asked by the game's main thread once that is said (frame), a frame at a time
class Guard {
public:
    enum Keep { Early, Off, Room, Learning, Held, kKeeps };
    static constexpr int kFirst = 60, kQuiet = 30;   // (frames that wait as before: at the start, and after a page is learned)

    /// (the replay's thread) a bind of submission `value` left a learned page where the CPU will write it
    void hold(uint64_t value) {
        if (value > held_.load(std::memory_order_relaxed)) held_.store(value, std::memory_order_release);
    }
    /// (the replay's thread) pages were learned: there may be more of their kind
    void learned() { finds_.fetch_add(1, std::memory_order_release); }
    /// Off until the process ends; true: it was on
    bool off() { return !off_.exchange(true, std::memory_order_acq_rel); }
    bool is_off() const { return off_.load(std::memory_order_acquire); }

    /// (the main thread) the free memory: short of the reserve it is off, on again a band over it (half the textures' one: vk_replay.cpp). The memory
    /// guard's own emergency comes at half the reserve, so the frames wait as before well ahead of it
    bool room(bool emergency, uint64_t free, uint64_t reserve, uint64_t band) {
        if (emergency || free < reserve) short_ = true;
        else if (free >= reserve + band) short_ = false;
        return !short_;
    }
    /// (the main thread) the frame that ends with fence f is recorded: is its wait the plain one, and why
    Keep frame(uint64_t f, bool room) {
        const uint64_t before = last_;
        last_ = f;
        if (const uint32_t n = finds_.load(std::memory_order_acquire); n != seen_) seen_ = n, quiet_ = std::max(quiet_, kQuiet);
        if (is_off()) return Off;
        if (quiet_ > 0) return quiet_--, Learning;
        if (!room) return Room;
        // (a submission past f may be recorded already: held for this frame then, and for its own)
        if (held_.load(std::memory_order_acquire) > before) return Held;
        return Early;
    }

private:
    std::atomic<uint64_t> held_{0};
    std::atomic<uint32_t> finds_{0};
    std::atomic<bool> off_{false};
    uint64_t last_ = 0;
    uint32_t seen_ = 0;
    int quiet_ = kFirst;
    bool short_ = false;
};

/// The wait at a frame's end and what it leaves owed. Env (vk_replay.cpp's, the test's):
///   uint64_t done()                       how far the GPU is
///   int64_t now()                         ns
///   const void* self()                    this thread
///   bool main_thread()                    the game's
///   bool frame_fence(f)                   Frames::ends
///   bool wait_recorded(f, ns)             until the replay is past f
///   void flush()                          what is recorded goes to the GPU now
///   bool signal_due()                     work handed over waits for a signal the CPU has not made yet
///   int wait_plain(f, ns)                 the wait as it is without this
///   Guard::Keep keep(f)                   Guard::frame
///   void lost(why)                        off for the session
///   void paused(n, most)                  the n-th pause of `most` begins
///   void paid_late(f)                     (D2) f was waited for after its signal: what was written since is looked at
template <class Env>
class Loop {
public:
    static constexpr uint64_t kFrameWait = 500000000ull;      // (a frame's wait has at least this long to wait; a poll does not)
    static constexpr uint64_t kRecordWait = 250000000ull;     // (recorded within that, or the plain wait: a load)
    // (so many frames in a row not recorded in that time, as in a slow load: the next kPause frames wait as before, then it is on again. kPauses
    // times; the time after that it is off for the session)
    static constexpr int kMisses = 3, kPause = 600, kPauses = 5;
    struct Counts {
        std::atomic<int64_t> early{0}, done{0}, full{0}, paused{0}, kept[Guard::kKeeps]{};
        std::atomic<int64_t> rec_ns{0}, window_ns{0}, pays{0}, pays_early{0}, pay_waits{0}, pay_ns{0}, light{0};
        std::atomic<int64_t> late_n[8]{}, late_ns{0};
    } n;

    explicit Loop(Env& env) : env_(env) {}
    /// (D2, D4) late: the wait after the signal is left to the place the game first writes what the GPU may read (pay with a place), but for a
    /// frame of fewer than `light` draws and dispatches
    void late(bool on, int64_t light) { late_ = on, light_ = light; }
    void work(int64_t w) { work_.store(w, std::memory_order_relaxed); }
    /// (any thread) How many frames of a pause are left
    int paused() const { return paused_.load(std::memory_order_relaxed); }

    uint64_t owed() const { return owed_.load(std::memory_order_acquire); }
    bool mine() { return owed() && owner_.load(std::memory_order_relaxed) == env_.self(); }
    /// (D2) the signal is made, the wait is not
    bool open() { return mine() && signal_at_.load(std::memory_order_acquire); }

    int wait(uint64_t f, uint64_t timeout_ns) {
        if (env_.done() >= f) return 1;
        if (timeout_ns && mine()) pay(true);   // (any other wait of that thread pays first)
        if (timeout_ns >= kFrameWait && frame_wait(f)) return 1;
        return env_.wait_plain(f, timeout_ns);
    }
    /// The CPU's signal the next frame waits for is made (the lock it is ordered under let go): the thread that owes waits now
    void settle() {
        if (!mine() || signal_at_.load(std::memory_order_relaxed)) return;
        const int64_t now = env_.now();
        n.window_ns += now - let_on_at_;
        frame_++;
        if (!late_) return pay(false);
        // (a frame of few draws has the time to wait here. Where that takes long after all, three times in a row, not tried for a while)
        if (work_.load(std::memory_order_relaxed) < light_ && frame_ >= late_until_) {
            pay(false);
            n.light++;
            slow_ = env_.now() - now > 5000000 ? slow_ + 1 : 0;
            if (slow_ >= 3) slow_ = 0, late_until_ = frame_ + 600;
            return;
        }
        signal_at_.store(now, std::memory_order_release);
    }
    /// The owed fence waited for on the GPU, on whichever thread needs it done. early: before the signal, or (late) before the place
    void pay(bool early, int place = 0) {
        uint64_t f = owed();
        if (!f) return;
        const int64_t since = signal_at_.load(std::memory_order_relaxed), at = env_.now();
        if (env_.done() < f) {
            for (int tries = 0; tries < 10 && !env_.wait_plain(f, 1000000000ull); tries++) {}
            n.pay_waits++, n.pay_ns += env_.now() - at;
        }
        if (!owed_.compare_exchange_strong(f, 0, std::memory_order_acq_rel)) return;   // (another thread's came first)
        n.pays++, n.pays_early += early;
        if (since) n.late_n[place & 7]++, n.late_ns += at - since, env_.paid_late(f);
    }

private:
    /// The wait at a frame's end: true when the game may go on (f done, or recorded and owed), false: the plain wait
    bool frame_wait(uint64_t f) {
        if (!env_.main_thread() || !env_.frame_fence(f)) return false;
        if (const int left = paused()) return paused_.store(left - 1, std::memory_order_relaxed), n.paused++, false;
        const int64_t t0 = env_.now();
        if (!env_.wait_recorded(f, kRecordWait)) {
            n.full++;
            if (++missed_ < kMisses) return false;
            missed_ = 0;
            if (pauses_ == kPauses) return env_.lost("three frames in a row were not recorded within 250 ms, after five pauses for that"), false;
            paused_.store(kPause, std::memory_order_relaxed);
            env_.paused(++pauses_, kPauses);
            return false;
        }
        missed_ = 0;
        n.rec_ns += env_.now() - t0;
        env_.flush();
        const Guard::Keep keep = env_.keep(f);   // (after the recording: what it left in place is known)
        if (env_.done() >= f) return n.done++, true;
        if (keep != Guard::Early) return n.kept[keep]++, false;
        if (!env_.signal_due()) return n.full++, false;
        owner_.store(env_.self(), std::memory_order_relaxed);
        signal_at_.store(0, std::memory_order_relaxed);
        let_on_at_ = env_.now();
        owed_.store(f, std::memory_order_release);
        n.early++;
        return true;
    }

    Env& env_;
    std::atomic<uint64_t> owed_{0};            // (0: nothing)
    std::atomic<const void*> owner_{nullptr};  // (the thread that owes it)
    std::atomic<int64_t> signal_at_{0};        // (late: when the signal was made with the fence still owed; 0: before it)
    std::atomic<int64_t> work_{1ll << 40};     // (the draws and dispatches of the last frame recorded)
    int64_t let_on_at_ = 0, frame_ = 0, late_until_ = 0, light_ = 0;   // (the main thread's)
    int slow_ = 0, missed_ = 0, pauses_ = 0;
    std::atomic<int> paused_{0};
    bool late_ = false;
};

} // namespace console_order
