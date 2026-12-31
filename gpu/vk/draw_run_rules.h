/* The rules of the short way for draws in a row (vk_draw_runs.h; after Longshot Oberon's RUN1 to RUN4) that need nothing of the renderer: which draws
   are compared with the whole way, when a run is worth beginning, and the measurement of what it saves. tests/test_draw_runs.py runs them. */
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>

namespace mkwvk::draw_runs {

/// Draws that could go the short way go the whole one, and what the short way would have bound is compared with it: all of the first 2,000 of a kind and
/// of the first 16 of a program, then one in 64, in 256 from 20,000 equal ones on, in 1,024 from 200,000. The third difference ends the kind's short way
struct Proof {
    int64_t compared = 0, equal = 0, differed = 0;
    uint32_t turn = 0;
    bool broken = false;
    bool ask(uint32_t of_program) {
        if (compared < 2000 || of_program < 16) return true;
        const uint32_t one_in = equal < 20000 ? 64 : equal < 200000 ? 256 : 1024;
        return ++turn % one_in == 0;
    }
    /// What a comparison found. True: that was the third difference
    bool checked(bool same) {
        compared++;
        if (same) return equal++, false;
        if (++differed == 3) return broken = true;
        return false;
    }
};

/// A 3x4 matrix that turns, scales and moves nothing: scenery that stands where it was made
inline bool in_place(const float (&m)[12]) {
    static constexpr float kOne[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    bool same = true;
    for (int i = 0; i < 12; i++) same &= m[i] == kOne[i];
    return same;
}

/// A program's runs so far: whether one is worth getting ready for
struct Kept {
    uint32_t begun = 0, drawn = 0, checks = 0, tries = 0;
    bool never = false;   // (it has something no short way binds)
    /// second: the draw before this one had the same program, in the same pass
    bool begin(bool second) {
        if (never) return false;
        if (begun >= 4096) begun /= 2, drawn /= 2;
        if (!second && !(begun >= 8 && drawn >= begun * 2)) return false;
        return begun < 64 || drawn >= begun / 2 || ++tries % 16 == 0;
    }
};

/// A program's draws that follow none of its own, and begin a run by themselves: whether one is worth looking at. What was looked up for one that goes the
/// whole way after all was for nothing
struct Starts {
    uint32_t looked = 0, made = 0, checks = 0, tries = 0;
    bool look() {
        if (looked >= 1024) looked /= 2, made /= 2;
        if (looked >= 16 && made < looked / 4 && ++tries % 16) return false;
        return looked++, true;
    }
};

/// (RX_VK_RUNS=6) Which of the buffers a program reads through the page table are read from a copy just now, a bit each. While one is, the whole way takes the
/// program's variant that searches what is bound; with none it takes the program itself, and a run of the variant is over
struct Copied {
    static constexpr uint64_t kBegun = 1ull << 63;   // (as the whole way had it for the draw that began the run)
    uint64_t bits = 0;
    void begun() { bits = kBegun; }
    void look() { bits &= ~kBegun; }
    void set(uint32_t i, bool copied) { bits = copied ? bits | 1ull << i : bits & ~(1ull << i); }
    bool any() const { return bits != 0; }
};

/// RX_VK_RUNS_TIME=1: where the time of a draw the short way goes: one in 16 timed, by section. One that goes the whole way after all is not counted
template <int kSections>
struct Laps {
    bool wanted = false, on = false;
    uint32_t turn = 0;
    uint64_t at = 0, now_ticks[kSections]{}, ticks[kSections]{};
    int64_t n = 0;
    bool begin(uint64_t now) {
        on = wanted && ++turn % 16 == 0;
        if (!on) return false;
        at = now;
        for (uint64_t& t : now_ticks) t = 0;
        return true;
    }
    void lap(int section, uint64_t now) {
        if (on) now_ticks[section] += now - at, at = now;
    }
    /// What the draw being timed took up to its last lap (0: this one is not timed)
    uint64_t took() const {
        uint64_t all = 0;
        if (on) for (const uint64_t t : now_ticks) all += t;
        return all;
    }
    /// of: what it is counted with, when that is known only now
    void end(Laps* of = nullptr) {
        if (!on) return;
        on = false;
        Laps& to = of ? *of : *this;
        to.n++;
        for (int i = 0; i < kSections; i++) to.ticks[i] += now_ticks[i];
    }
};

/// RX_VK_RUNS_TRIAL=1: the short way on and off in turns of kTurn frames, in the same place of the same session: on, off, off, on makes a group, so that
/// what drifts slowly (heat, clocks, the time of day) falls out of its difference. A turn's first frames are not counted, nor a group in which the
/// number of draws changed: the camera moved. In another place (over a tenth more or fewer draws) it starts over
class Trial {
public:
    static constexpr uint32_t kTurn = 60, kSettle = 8;
    struct Result {
        uint32_t groups = 0, left_out = 0;
        double on_ms = 0, off_ms = 0, less_ms = 0, error_ms = 0, on_fps = 0, off_fps = 0, draws = 0, shorts = 0;
        bool sure = false;   // (four groups or more, and the difference over four times its standard error)
    };
    bool on() const { return turn_ == 0 || turn_ == 3; }
    /// A frame is recorded: the renderer's time for it, the time since the one before, its draws, and those of them that went the short way
    void frame(int64_t busy_ns, int64_t interval_ns, int64_t draws, int64_t shorts) {
        if (at_ >= kSettle) {
            Sum& s = sums_[turn_];
            s.busy += (double)busy_ns, s.interval += (double)interval_ns, s.draws += (double)draws, s.shorts += (double)shorts, s.n++;
        }
        if (++at_ < kTurn) return;
        at_ = 0;
        if (++turn_ < 4) return;
        turn_ = 0, ended_++;
        double least = 1e30, most = 0;
        for (const Sum& s : sums_) least = std::min(least, s.draws / s.n), most = std::max(most, s.draws / s.n);
        if (most > least * 1.02) {
            left_out_++;
        } else {
            const auto both = [&](double Sum::* f) { return (sums_[0].*f + sums_[3].*f) / (sums_[0].n + sums_[3].n); };
            const auto none = [&](double Sum::* f) { return (sums_[1].*f + sums_[2].*f) / (sums_[1].n + sums_[2].n); };
            const double less = (none(&Sum::busy) - both(&Sum::busy)) / 1e6, draws = both(&Sum::draws);
            if (groups_ && std::fabs(draws - draws_ / groups_) > draws_ / groups_ * 0.1)   // (another place: what was measured before says nothing of it)
                groups_ = left_out_ = 0, sum_ = squares_ = on_ = off_ = on_interval_ = off_interval_ = draws_ = shorts_ = 0;
            groups_++, sum_ += less, squares_ += less * less;
            on_ += both(&Sum::busy) / 1e6, off_ += none(&Sum::busy) / 1e6;
            on_interval_ += both(&Sum::interval), off_interval_ += none(&Sum::interval);
            draws_ += draws, shorts_ += both(&Sum::shorts);
        }
        for (Sum& s : sums_) s = {};
        news_ = true;
    }
    Result result() const {
        Result r;
        r.groups = groups_, r.left_out = left_out_;
        if (!groups_) return r;
        const double n = groups_;
        r.on_ms = on_ / n, r.off_ms = off_ / n, r.less_ms = sum_ / n;
        r.on_fps = on_interval_ > 0 ? 1e9 * n / on_interval_ : 0, r.off_fps = off_interval_ > 0 ? 1e9 * n / off_interval_ : 0;
        r.draws = draws_ / n, r.shorts = shorts_ / n;
        if (groups_ > 1) r.error_ms = std::sqrt(std::max(0.0, squares_ / n - r.less_ms * r.less_ms) / (n - 1));
        r.sure = groups_ >= 4 && std::fabs(r.less_ms) > 4 * r.error_ms;
        return r;
    }
    /// Groups ended so far, those left out among them
    uint32_t ended() const { return ended_; }
    /// All groups so far, when one ended since the last report
    void report(void (*say)(const char*), const char* what = "the short way", const char* set = "RX_VK_RUNS_TRIAL") {
        if (!news_) return;
        news_ = false;
        const Result r = result();
        char line[400];
        snprintf(line, sizeof line, "vk: %s on and off in turns: %u groups of 4 x %u frames (%u left out, the picture changed): the renderer %.2f ms a frame with it, "
                 "%.2f without: %.2f ms less (standard error %.2f, %s); %.1f fps with it, %.1f without; %.0f of %.0f draws the short way (%s)",
                 what, r.groups, kTurn, r.left_out, r.on_ms, r.off_ms, r.less_ms, r.error_ms, r.sure ? "sure" : "not sure", r.on_fps, r.off_fps, r.shorts, r.draws, set);
        say(line);
    }

private:
    struct Sum { double busy = 0, interval = 0, draws = 0, shorts = 0, n = 0; };
    Sum sums_[4];
    uint32_t turn_ = 0, at_ = 0, groups_ = 0, left_out_ = 0, ended_ = 0;
    double sum_ = 0, squares_ = 0, on_ = 0, off_ = 0, on_interval_ = 0, off_interval_ = 0, draws_ = 0, shorts_ = 0;
    bool news_ = false;
};

/// RX_VK_RUNS_TRIAL=2: several things, each on and off in turns for kGroups groups while the others are on, one after the other, around and around
template <int kParts>
class Trials {
public:
    static constexpr uint32_t kGroups = 4;
    int part() const { return part_; }
    bool on() const { return of_[part_].on(); }
    void frame(int64_t busy_ns, int64_t interval_ns, int64_t draws, int64_t shorts) {
        Trial& t = of_[part_];
        const uint32_t before = t.ended();
        t.frame(busy_ns, interval_ns, draws, shorts);
        if (t.ended() != before && t.ended() % kGroups == 0) part_ = (part_ + 1) % kParts;
    }
    Trial::Result result(int part) const { return of_[part].result(); }
    void report(const char* const (&names)[kParts], void (*say)(const char*)) {
        for (int i = 0; i < kParts; i++) of_[i].report(say, names[i], "RX_VK_RUNS_TRIAL=2");
    }

private:
    Trial of_[kParts];
    int part_ = 0;
};

}  // namespace mkwvk::draw_runs
