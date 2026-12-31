// gpu/vk/console_order.h: the rules of RX_VK_OVERLAP2=4, and the game's frame loop run with them on threads (tests/test_console_order.py).
//
//   console_order_test rules        what a read waits for, the learned pages, the frames' fences, the guard
//   console_order_test loop [n] [submit|nosubmit] [slots] [presents ahead]   a game of n frames: its main thread, its presenting thread, the render thread, the recorder thread with the
//                                   slots' begins, the submit thread (submit_queue.h; nosubmit: without it) and the GPU, with pools remapped (the
//                                   render thread caught up with, vk_replay.cpp wait_queue_empty: its own text, WAIT_QUEUE_EMPTY) while a wait is owed
//
// The loop's checks do not depend on how fast a thread wakes up: what must hold holds in whatever order the machine runs them, and a hang is a deadlock
// only when nothing at all has moved for HANG_S seconds.
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <mutex>
#include <random>
#include <thread>
#include <utility>
#include <vector>

#include "console_order.h"
#include "submit_queue.h"

using namespace console_order;

namespace {
int failed = 0;
#define CHECK(x) ((x) ? (void)0 : (void)(failed++, std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #x)))

// ---- what a read of GPU results waits for ----
void reads() {
    CHECK(read_rule(0, 5, 0) == Read::Nothing);     // never written
    CHECK(read_rule(5, 5, 0) == Read::Nothing);     // its writer is done
    CHECK(read_rule(4, 5, 9) == Read::Nothing);     // the same with a frame owed
    CHECK(read_rule(7, 5, 0) == Read::Newer);       // the frame in flight: as it is
    CHECK(read_rule(7, 5, 5) == Read::Newer);       // what was owed is done by now
    CHECK(read_rule(6, 5, 6) == Read::Writer);      // the frame the game was let on ahead of
    CHECK(read_rule(6, 5, 7) == Read::Writer);
    CHECK(read_rule(8, 5, 7) == Read::Owed);        // that frame's results are under a newer writer's
    const auto plan = [](Read r, bool meter, bool late) {
        const ReadPlan p = read_plan(r, meter, late);
        return p.frame * 2 + p.writer;
    };
    for (bool late : {false, true}) {
        CHECK(plan(Read::Nothing, false, late) == 0 && plan(Read::Nothing, true, late) == 0);
        CHECK(plan(Read::Newer, false, late) == 0);
        CHECK(plan(Read::Writer, false, late) == (late ? 0 : 1) && plan(Read::Owed, false, late) == (late ? 0 : 2));
        // (the exposure's sums: whatever writes them last is waited for, late sizes or not)
        CHECK(plan(Read::Newer, true, late) == 1 && plan(Read::Writer, true, late) == 1 && plan(Read::Owed, true, late) == 3);
    }
}

// ---- the learned pages ----
constexpr uint64_t P = 4096;
void one_frame(WindowPages& w, std::vector<std::pair<uint64_t, uint64_t>> binds, uint64_t value) {
    for (auto [at, n] : binds) w.note(at, n);
    w.frame_end(value);
}
void pages() {
    {   // learned: written at a frame's end and bound by the frame recorded last
        WindowPages w;
        w.frame_end(1);
        CHECK(w.noting() && !w.any());
        one_frame(w, {{100 * P, 3 * P}, {200 * P + 100, 8}}, 2);
        const uint32_t pg[] = {200, 101, 300};
        CHECK(w.window(pg, 3) == 2 && w.learned() == 2 && w.any());
        CHECK(w.hit(101 * P, 1) && w.hit(100 * P, 2 * P) && !w.hit(100 * P, P) && !w.hit(102 * P, P));
        CHECK(w.hit(200 * P + 4095, 1) && w.hit(199 * P + 4095, 2) && !w.hit(201 * P, P) && !w.hit(300 * P, P));
        CHECK(w.window(pg, 3) == 0);   // (known already)
    }
    {   // not learned: bound by the frame before that one (its own half of a double-buffered block), or by the one being recorded
        WindowPages w;
        w.frame_end(1);
        one_frame(w, {{50 * P, P}}, 2);
        one_frame(w, {{51 * P, P}}, 3);
        w.note(52 * P, P);
        const uint32_t pg[] = {50, 52};
        CHECK(w.window(pg, 2) == 0 && !w.any());
        // (D2: the frame before that one is found by its fence)
        CHECK(w.place(3) == 1 && w.place(2) == 2 && w.place(1) == 0 && w.place(4) == 0 && w.place(0) == 0);
        CHECK(w.window_at(2, pg, 2) == 1 && w.hit(50 * P, P) && !w.hit(52 * P, P));
    }
    {   // a range over a chunk's end, chunks with nothing learned between, the last page there is
        WindowPages w;
        const uint64_t edge = 1ull << WindowPages::kChunkShift, last = WindowPages::kPages - 1;
        w.frame_end(1);
        one_frame(w, {{(edge - 1) * P, 2 * P}, {(5 * edge + 63) * P, P}, {last * P, 4 * P}}, 2);
        const uint32_t pg[] = {(uint32_t)edge, (uint32_t)(5 * edge + 63), (uint32_t)last};
        CHECK(w.window(pg, 3) == 3);
        CHECK(w.hit((edge - 1) * P, 2 * P) && !w.hit((edge - 1) * P, P) && w.hit(0, 6 * edge * P) && !w.hit((edge + 1) * P, (4 * edge - 2) * P));
        CHECK(w.hit((5 * edge) * P, 64 * P) && !w.hit((5 * edge) * P, 63 * P) && w.hit(last * P, P));
        w.note((last + 1) * P, P);   // (past the end: left out, not wrapped)
        CHECK(!w.hit((last + 1) * P, P));
    }
    {   // a learned page far into a long range: every word of the chunk is looked at, from a start inside a word as well
        WindowPages w;
        const uint64_t at = 7ull << WindowPages::kChunkShift;
        w.frame_end(1);
        one_frame(w, {{(at + 130) * P, P}}, 2);
        const uint32_t pg[] = {(uint32_t)at + 130};
        CHECK(w.window(pg, 1) == 1);
        CHECK(w.hit(at * P, 131 * P) && !w.hit(at * P, 130 * P) && w.hit((at + 5) * P, 126 * P) && !w.hit((at + 5) * P, 125 * P) && !w.hit((at + 131) * P, 900 * P));
    }
    {   // every frame is looked at after the start and after a find, one in seven else, halves of double-buffered blocks in turn
        WindowPages w;
        uint64_t v = 0;
        for (uint64_t i = 0; i < WindowPages::kWarm; i++) CHECK(i == 0 || w.noting()), w.frame_end(++v);
        int noted = 0, odd = 0;
        for (int i = 0; i < 700; i++) {
            if (w.noting()) noted++, odd += w.frame() & 1;
            w.frame_end(++v);
        }
        CHECK(noted == 100 && odd == 50);
        // (a frame not noted learns nothing, whatever is bound)
        while (w.noting()) w.frame_end(++v);
        w.note(70 * P, P);
        w.frame_end(++v);
        const uint32_t pg[] = {70};
        CHECK(w.window(pg, 1) == 0);
        while (!w.noting()) w.frame_end(++v);
        one_frame(w, {{70 * P, P}}, ++v);
        CHECK(w.window(pg, 1) == 1);
        for (int i = 0; i < 30; i++) w.frame_end(++v), CHECK(w.noting());
    }
    {   // let go once it has gone unwritten long enough, kept while it is written
        WindowPages w;
        uint64_t v = 1;
        w.frame_end(v);
        one_frame(w, {{80 * P, P}, {90 * P, P}}, ++v);
        const uint32_t both[] = {80, 90}, one[] = {90};
        CHECK(w.window(both, 2) == 2);
        const uint64_t was = w.changes();
        for (uint64_t i = 0; i < WindowPages::kForget + 600; i++) w.window(one, 1), w.frame_end(++v);
        CHECK(!w.hit(80 * P, P) && w.hit(90 * P, P) && w.learned() == 1 && w.changes() > was);
    }
    {   // a pool being filled is not a frame's update: over the limit it starts over, and stays right
        WindowPages w;
        w.frame_end(1);
        const uint32_t n = (uint32_t)WindowPages::kMostLearned + 10;
        one_frame(w, {{1000 * P, (uint64_t)n * P}}, 2);
        std::vector<uint32_t> pg(n);
        for (uint32_t i = 0; i < n; i++) pg[i] = 1000 + i;
        w.window(pg.data(), n);
        CHECK(w.learned() == 10 && !w.hit(1000 * P, P) && w.hit((1000ull + n - 1) * P, P));
        CHECK(w.hit((1000ull + n - 10) * P, P) && !w.hit((1000ull + n - 11) * P, P));
    }
    {   // more ranges in a frame than are kept: said once
        WindowPages w;
        w.frame_end(1);
        for (uint64_t i = 0; i <= WindowPages::kMostRanges; i++) w.note((i * 2 + 1) * P, P);
        CHECK(w.overflowed() && !w.overflowed());
    }
}

void frames_and_guard() {
    Frames f;
    CHECK(!f.ends(0) && !f.ends(1));
    f.submit(1), f.submit(2);
    CHECK(!f.ends(2));   // (its present is not handed over: no whole frame yet)
    f.present(3);
    CHECK(f.ends(3) && f.ends(2) && !f.ends(1));
    f.submit(4), f.present(5);
    CHECK(f.ends(5) && f.ends(4) && f.ends(3) && f.ends(2) && !f.ends(6) && !f.ends(0));
    for (uint64_t v = 6; v < 60; v++) f.present(v);
    CHECK(!f.ends(3) && f.ends(59) && f.ends(44));

    Guard g;
    uint64_t v = 0;
    for (int i = 0; i < Guard::kFirst; i++) CHECK(g.frame(++v, true) == Guard::Learning);
    CHECK(g.frame(++v, true) == Guard::Early);
    // (a page left in place holds the frame it is in, and one recorded ahead holds its own)
    g.hold(v + 1);
    CHECK(g.frame(++v, true) == Guard::Held && g.frame(++v, true) == Guard::Early);
    g.hold(v + 2);
    CHECK(g.frame(++v, true) == Guard::Held && g.frame(++v, true) == Guard::Held && g.frame(++v, true) == Guard::Early);
    g.hold(v - 1);   // (an older one than the last asked about)
    CHECK(g.frame(++v, true) == Guard::Early);
    // (a find: the frames after it wait as before; another in that time does not add up)
    g.learned();
    for (int i = 0; i < Guard::kQuiet; i++) CHECK(g.frame(++v, true) == Guard::Learning);
    CHECK(g.frame(++v, true) == Guard::Early);
    // (the memory: off at the reserve, on again a band over it; the guard's emergency at once)
    constexpr uint64_t mb = 1ull << 20;
    CHECK(g.room(false, 1100 * mb, 1024 * mb, 256 * mb));
    CHECK(!g.room(false, 1023 * mb, 1024 * mb, 256 * mb) && !g.room(false, 1200 * mb, 1024 * mb, 256 * mb));
    CHECK(g.frame(++v, false) == Guard::Room);
    CHECK(g.room(false, 1280 * mb, 1024 * mb, 256 * mb) && !g.room(true, 4000 * mb, 1024 * mb, 256 * mb));
    // (as the title has it: 768 kept free, and half the textures' band of 256)
    CHECK(g.room(false, 900 * mb, 768 * mb, 128 * mb) && g.room(false, 768 * mb, 768 * mb, 128 * mb) && !g.room(false, 767 * mb, 768 * mb, 128 * mb));
    CHECK(!g.room(false, 895 * mb, 768 * mb, 128 * mb) && g.room(false, 896 * mb, 768 * mb, 128 * mb));
    CHECK(g.off() && !g.off() && g.is_off() && g.frame(++v, true) == Guard::Off);
}

// ---- (D2, D4) the wait left to the place the frame first writes what the GPU reads; one thread, told what happens ----
struct Told {
    uint64_t gpu = 0;
    int64_t clock = 0, wait_takes = 1000;
    int waits = 0, looks = 0, losses = 0, pauses = 0, most = 0;
    uint64_t looked = 0;
    std::function<void()> meanwhile;   // (run once, inside the next wait for the GPU, before the GPU is done)
    const void* me = &gpu;
    bool main = true, due = true, records = true;
    uint64_t done() { return gpu; }
    int64_t now() { return clock += 10; }
    const void* self() { return me; }
    bool main_thread() { return main; }
    bool frame_fence(uint64_t) { return true; }
    bool wait_recorded(uint64_t, uint64_t) { return records; }
    void flush() {}
    bool signal_due() { return due; }
    int wait_plain(uint64_t f, uint64_t ns) {
        if (ns && meanwhile) std::exchange(meanwhile, nullptr)();
        if (ns) waits++, clock += wait_takes, gpu = std::max(gpu, f);
        return gpu >= f;
    }
    Guard::Keep keep(uint64_t) { return Guard::Early; }
    void lost(const char*) { losses++; }
    void paused(int n, int m) { CHECK(n == ++pauses), most = m; }
    void paid_late(uint64_t f) { looks++, looked = f; }
};
void late() {
    constexpr uint64_t long_wait = 1000000000ull;
    {   // not late: paid at the signal, nothing looked at
        Told e;
        Loop<Told> l{e};
        CHECK(l.wait(5, 0) == 0 && l.owed() == 0 && e.waits == 0);   // (a poll lets nothing on)
        CHECK(l.wait(5, long_wait) == 1 && l.owed() == 5 && e.waits == 0 && !l.open());
        l.settle();
        CHECK(l.owed() == 0 && e.waits == 1 && e.looks == 0 && l.n.pays == 1 && l.n.pays_early == 0);
        // (no signal to come, or another thread's wait: in full)
        e.due = false;
        CHECK(l.wait(6, long_wait) == 1 && l.owed() == 0 && e.waits == 2 && l.n.full == 1);
        e.due = true, e.main = false;
        CHECK(l.wait(7, long_wait) == 1 && l.owed() == 0 && e.waits == 3);
    }
    {   // not recorded in time, three frames in a row, as in a slow load: a pause of 600 frames, on again after it; off only the sixth time
        Told e;
        Loop<Told> l{e};
        uint64_t f = 4;
        const auto frame = [&](bool early) {
            CHECK(l.wait(++f, long_wait) == 1 && (l.owed() == f) == early);
            l.settle();
            CHECK(l.owed() == 0 && e.gpu >= f);
        };
        // (misses that are not in a row do not add up)
        for (int i = 0; i < 9; i++) e.records = i % 3 == 2, frame(e.records);
        CHECK(!e.pauses && !e.losses && !l.paused() && l.n.full == 6);
        for (int p = 1; p <= 5; p++) {
            e.records = false;
            for (int i = 0; i < 3; i++) CHECK(e.pauses == p - 1), frame(false);
            CHECK(e.pauses == p && e.most == 5 && l.paused() == 600 && !e.losses);
            e.records = true;
            // (a poll, another thread's wait and a fence that ends no frame are not frames of it)
            CHECK(l.wait(f + 1, 0) == 0 && l.paused() == 600);
            e.main = false, frame(false), e.main = true;
            CHECK(l.paused() == 600);
            for (int i = 0; i < 600; i++) CHECK(l.paused() == 600 - i), frame(false);
            CHECK(!l.paused() && l.n.paused == 600 * p);
            for (int i = 0; i < 5; i++) frame(true);
        }
        e.records = false;
        for (int i = 0; i < 3; i++) CHECK(!e.losses), frame(false);
        CHECK(e.losses == 1 && e.pauses == 5 && !l.paused());
    }
    for (const bool late_too : {false, true}) {   // two threads pay at once: neither goes on before the GPU is done, and it is one payment
        Told e;
        Loop<Told> l{e};
        l.late(late_too, 1000), l.work(3000);
        CHECK(l.wait(5, long_wait) == 1);
        if (late_too) l.settle();
        CHECK(l.owed() == 5 && l.open() == late_too);
        bool second = false;
        e.meanwhile = [&] {   // (the first is in its wait, the GPU not done: another thread comes to pay)
            std::thread([&] {
                CHECK(l.owed() == 5 && e.gpu < 5);
                l.pay(true);
                CHECK(e.gpu >= 5 && l.owed() == 0);
                second = true;
            }).join();
        };
        l.pay(!late_too, 2);
        CHECK(second && l.owed() == 0 && e.waits == 2 && l.n.pay_waits == 2 && l.n.pays == 1 && e.looks == late_too);
        l.settle();
        CHECK(e.waits == 2 && l.n.pays == 1 && !l.open());
        // (and the frame after is owed as ever: the slower of the two took nothing of it)
        CHECK(l.wait(6, long_wait) == 1 && l.owed() == 6);
    }
    {   // late: past the signal, until the place; what was written since is looked at once
        Told e;
        Loop<Told> l{e};
        l.late(true, 1000), l.work(3000);
        CHECK(l.wait(5, long_wait) == 1 && !l.open());
        l.settle();
        CHECK(l.owed() == 5 && l.open() && e.waits == 0);
        l.settle();   // (a second signal of the frame changes nothing)
        CHECK(l.owed() == 5 && e.waits == 0);
        l.pay(false, 3);
        CHECK(l.owed() == 0 && !l.open() && e.waits == 1 && e.looks == 1 && e.looked == 5 && l.n.late_n[3] == 1);
        l.pay(false, 4);   // (another thread's place, later: nothing left)
        CHECK(e.waits == 1 && e.looks == 1 && l.n.late_n[4] == 0);
        // (paid before the signal, by a read: at the signal nothing is owed, and no window to look at)
        CHECK(l.wait(6, long_wait) == 1);
        l.pay(true);
        CHECK(e.looks == 1 && l.n.pays_early == 1);
        l.settle();
        CHECK(!l.open() && l.owed() == 0);
        // (never past the game's next wait)
        CHECK(l.wait(7, long_wait) == 1);
        l.settle();
        CHECK(l.open());
        CHECK(l.wait(8, long_wait) == 1 && l.owed() == 8 && e.gpu >= 7 && !l.open());
        l.settle(), l.pay(false, 1);
        // (another thread is not the one that owes: it does not settle, but may pay)
        CHECK(l.wait(9, long_wait) == 1);
        const void* const mine = e.me;
        e.me = &l;
        l.settle();
        CHECK(!l.open() && l.owed() == 9);
        l.pay(true);
        CHECK(l.owed() == 0 && e.gpu >= 9);
        e.me = mine;
    }
    {   // D4: a frame of few draws waits at the signal, but where that takes long three times in a row not for 600 frames
        Told e;
        Loop<Told> l{e};
        l.late(true, 1000), l.work(200);
        uint64_t f = 5;
        CHECK(l.wait(f, long_wait) == 1);
        l.settle();
        CHECK(l.owed() == 0 && l.n.light == 1 && e.waits == 1);
        e.wait_takes = 6000000;
        for (int i = 0; i < 3; i++) CHECK(l.wait(++f, long_wait) == 1), l.settle(), CHECK(l.owed() == 0);
        CHECK(l.wait(++f, long_wait) == 1);
        l.settle();
        CHECK(l.open() && l.n.light == 4);
        l.pay(false, 1);
        for (int i = 0; i < 598; i++) CHECK(l.wait(++f, long_wait) == 1), l.settle(), CHECK(l.open()), l.pay(false, 1);
        CHECK(l.wait(++f, long_wait) == 1);
        l.settle();
        CHECK(l.owed() == 0 && l.n.light == 5);
    }
}

// ---- the end of a signal (vk_replay.cpp event_signal_queued, its own text from the job's hand-over on) ----
namespace signal_end {
struct Mutex {
    bool held = false;
    void lock() { CHECK(!held), held = true; }
    void unlock() { CHECK(held), held = false; }
} submit_order_mu;
struct Job { int id; };
bool open_before = false, open_after = false, now_open = false, on = false;
int settles = 0, gates = 0, wakes = 0;
void enqueue(Job&&) { CHECK(submit_order_mu.held), now_open = open_after; }   // (the signal takes the wait it meets off the list)
bool bh_cpu_wait_open() { return CHECK(submit_order_mu.held), now_open; }
void gate_let_on() { gates++; }
struct { void notify_all() { wakes++; } } bh_signal_cv;
bool co_on() { return on; }
struct { void settle() { CHECK(!submit_order_mu.held), settles++; } } co_loop;
void signal(Job j) {
    std::unique_lock lk(submit_order_mu);
#include "signal_end.inc"
}
void run() {
    for (int c = 0; c < 16; c++) {
        const bool meets = c & 1;
        open_before = c & 2, open_after = c & 4, on = c & 8;
        if (open_after && !open_before) continue;   // (a signal opens no wait)
        now_open = open_before, settles = gates = wakes = 0;
        signal({meets});
        // (the wait for the GPU: only with the console's order, and only once no work handed over waits for a signal the CPU has still to make: that
        // work is before the frame's end, and the GPU would never get there)
        CHECK(settles == (on && !open_after));
        CHECK(wakes == 1 && gates == (meets && !open_after) && !submit_order_mu.held);
    }
}
} // namespace signal_end

// ---- the frame loop on threads ----
using Clock = std::chrono::steady_clock;
#ifdef HANG_S_SHORT   // (the control that hangs)
constexpr int HANG_S = 3;
#else
constexpr int HANG_S = 20;
#endif
std::atomic<uint64_t> moved{0};   // (anything at all happened: the watchdog's)

struct Job { int kind; uint64_t value; };   // (0 a submission that waits for the frame's signal, 1 a present, 2 the signal)
std::mutex q_mu;
std::condition_variable q_cv, q_idle;
std::deque<Job> q_jobs;
uint64_t q_handed = 0, q_done = 0;
std::atomic<uint64_t> recorded{0}, gpu_done{0};
std::mutex rec_mu, gpu_mu;
std::condition_variable rec_cv, gpu_cv;
std::mutex order_mu;
std::condition_variable waits_cv;
int waits_open = 0;     // (submissions handed over whose signal the CPU has not made)
std::atomic<uint64_t> q_values{0};
std::mutex frames_mu;
Frames frames;
Guard guard;
std::atomic<bool> stop{false};
thread_local bool i_am_main = false;
std::atomic<int64_t> plain_waits{0}, maps{0}, maps_owed{0}, reads_checked{0};

int q_presents = 0, presents_ahead = 1;   // (RX_VK_PRESENTS_AHEAD: at 1 the room for a present waits for the frame before it to be recorded, too)
std::condition_variable q_space;
void enqueue(int kind, uint64_t value) {
    std::unique_lock lk(q_mu);
    if (kind == 1) q_space.wait(lk, [] { return q_presents < presents_ahead || stop; }), q_presents++;   // (the presenting thread)
    q_jobs.push_back({kind, value}), q_handed++;
    q_cv.notify_one();
}
// (vk_replay.cpp's own, between its comment and the wait: what it waits for)
bool gate_on() { return false; }
uint64_t gate_upto = 0;
struct { std::atomic<int64_t> demands{0}; } gate_st;
struct { std::atomic<int64_t> catchup_ns{0}, catchup_n{0}; } bh_st;
void q_wake_all() { q_cv.notify_all(); }
int64_t bh_now() { return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now().time_since_epoch()).count(); }
#include "wait_queue_empty.inc"

// ---- from a recording to the GPU: the recorder thread with the slots' begins and the parts' ends (vk_recorder.h post_slot_begin, post_part), the
// submissions held (vk_replay.cpp pend), the submit thread (submit_queue.h itself) and the present, with the locks and the waits they have there ----
struct Op { bool begin; uint64_t seq, value; };   // (begin: seq is the slot's last recording. An end: its number, and the value it signals or 0)
std::mutex ring_mu;
std::condition_variable ring_cv, parts_cv;
std::deque<Op> ring;
uint64_t parts_posted = 0, parts_made = 0;
std::mutex present_mu;               // (dev.present_mu)
mkwvk::SubmitQueue submits;
std::thread submit_thread;
bool submits_on = true;              // (RX_VK_SUBMIT_THREAD)
mkwvk::SubmitJob pend;               // (present_mu)
std::atomic<bool> pend_held{false};
constexpr unsigned FRAMES = 3;
unsigned slot_count = 12;           // (6: a slot comes round while the GPU is at it, and the wait for it hides one that is missing elsewhere. 12: it does not)
struct Work { uint64_t rec, value; std::atomic<bool>* fence; int parts; };
std::deque<Work> gpu_work;           // (gpu_mu)
std::atomic<uint64_t> rec_done{0};   // (the recordings' timeline)
std::atomic<int64_t> slot_waits{0}, copies{0}, meter_reads{0}, meter_waits{0};

template <class P>
void gpu_wait(P done) {
    std::unique_lock lk(gpu_mu);
    gpu_cv.wait(lk, [&] { return done() || stop; });
}
/// vkQueueSubmit2: the console keeps the call while the GPU is at what was sent before
VkResult driver(mkwvk::SubmitJob& j, bool&) {
    std::unique_lock lk(gpu_mu);
    gpu_cv.wait(lk, [] { return gpu_work.size() <= 1 || stop; });
    gpu_work.push_back({j.rec, j.any_signal ? j.signal : 0, (std::atomic<bool>*)j.fence, (int)j.cbs.size()});
    gpu_cv.notify_all();
    return VK_SUCCESS;
}
void submits_start();
void send_locked() {   // (queue_send_locked; present_mu held)
    if (pend.cbs.empty()) return;
    mkwvk::SubmitJob j = std::move(pend);
    pend = {}, pend_held = false;
    bool left = false;
    if (submits_on) submits.post(std::move(j), submits_start);
    else driver(j, left);
}
bool send_held() {     // (submits_send_held)
    {
        std::lock_guard lk(gpu_mu);
        if (gpu_work.size() > 1) return false;
    }
    std::unique_lock qk(present_mu, std::try_to_lock);
    if (!qk || pend.cbs.empty()) return false;
    send_locked();
    return true;
}
void submits_start() {
    submit_thread = std::thread([] { submits.run(driver, [] { return pend_held.load(); }, send_held, [] {}, [](const mkwvk::SubmitJob&, VkResult, bool) {}); });
}
void settle_parts() {
    std::unique_lock lk(ring_mu);
    const uint64_t upto = parts_posted;
    parts_cv.wait(lk, [upto] { return parts_made >= upto || stop; });
}
void queue_flush_for(bool wait = true) {
#ifdef BREAK_LOCK_FIRST   // (a control: the queue's lock taken before the wait for the recorder, which needs it to hold a part)
    std::lock_guard bad(present_mu);
    settle_parts();
    return send_locked();
#endif
    if (wait) settle_parts();
    if (!pend_held) return;
    std::unique_lock lk(present_mu, std::defer_lock);
    if (wait) lk.lock();
    else if (!lk.try_lock()) return;
    send_locked();
}
void recorder_thread() {
    for (;;) {
        Op op;
        {
            std::unique_lock lk(ring_mu);
            ring_cv.wait(lk, [] { return !ring.empty() || stop; });
            if (stop) return;
            op = ring.front(), ring.pop_front();
        }
        moved++;
        if (op.begin) {   // (the pools reset: the GPU done with them)
            CHECK(rec_done.load() >= op.seq);
            continue;
        }
        {
            std::lock_guard lk(present_mu);
            pend.cbs.emplace_back();
            pend.rec = op.seq;
            if (op.value) pend.signal = op.value, pend.any_signal = true;
            pend_held = true;
            if (pend.cbs.size() >= 4) send_locked();
            else if (submits_on) submits.poke(submits_start);
        }
        std::lock_guard lk(ring_mu);
        parts_made++;
        parts_cv.notify_all();
    }
}
/// (the render thread) One recording: its slot, begun by the recorder once the GPU is done with it, and its end. value: what it signals, or 0
uint64_t record_part(uint64_t value) {
    static uint64_t slots[64], n = 0;
    uint64_t& slot = slots[n % slot_count];
    const uint64_t last = slot, seq = ++n;
#ifndef BREAK_SLOT
    if (rec_done.load() < last) slot_waits++, queue_flush_for(), gpu_wait([&] { return rec_done.load() >= last; });
#endif
    slot = seq;
    std::lock_guard lk(ring_mu);
    ring.push_back({true, last, 0}), ring.push_back({false, seq, value}), parts_posted++;
    ring_cv.notify_all();
    return seq;
}
/// (the render thread) present_image: the last copy's fence, then the copy behind the frame's parts, then the present with the queue's lock held
void present_copy() {
    static std::atomic<bool> fences[FRAMES]{true, true, true};   // (the frames in flight)
    static unsigned frame = 0;
    std::atomic<bool>& fence = fences[frame++ % FRAMES];
    gpu_wait([&] { return fence.load(); });
    if (stop) return;
    fence = false;
    settle_parts();
    mkwvk::SubmitTicket ticket;
    mkwvk::SubmitJob j;
    j.cbs.emplace_back();
    j.copy = j.joins = j.window = true, j.fence = (VkFence)&fence, j.ticket = &ticket;
    bool left = false;
    {
        std::lock_guard lk(present_mu);
        send_locked();
        if (submits_on) submits.post(std::move(j), submits_start);
        else driver(j, left);
    }
    if (submits_on) submits.wait(ticket);
    {
        std::lock_guard lk(present_mu);
        std::this_thread::sleep_for(std::chrono::microseconds(50));
    }
    if (submits_on) submits.window_done();
    copies++;
}
struct { uint64_t value = 0, seq = 0; } meter;   // (rec_mu) the newest part that adds to the exposure's sums

struct Env {
    uint64_t done() { return gpu_done.load(); }
    int64_t now() { return bh_now(); }
    const void* self() {
        static thread_local const char me = 0;
        return &me;
    }
    bool main_thread() { return i_am_main; }
    bool frame_fence(uint64_t f) {
        std::lock_guard lk(frames_mu);
        return frames.ends(f);
    }
    bool wait_recorded(uint64_t f, uint64_t) {   // (however long it takes on a busy machine: the 250 ms are the console's, not what is looked at here)
        std::unique_lock lk(rec_mu);
        rec_cv.wait(lk, [f] { return recorded.load() >= f || stop; });
        return recorded.load() >= f;
    }
    void flush() { queue_flush_for(false); }
    bool signal_due() {
        std::unique_lock lk(order_mu);
        return waits_open > 0 || waits_cv.wait_for(lk, std::chrono::milliseconds(2), [] { return waits_open > 0; });
    }
    int wait_plain(uint64_t f, uint64_t) {
        plain_waits++;
        queue_flush_for();
        gpu_wait([f] { return gpu_done.load() >= f; });
        return gpu_done.load() >= f;
    }
    Guard::Keep keep(uint64_t f) { return guard.frame(f, true); }
    void lost(const char*) { guard.off(); }
    void paused(int, int) {}
    void paid_late(uint64_t) {}
} env;
Loop<Env> loop{env};

void render_thread() {
    std::deque<uint64_t> stopped;   // (submissions stopped at the CPU's signal)
    uint64_t held_present = 0;
    int signals = 0;
    std::mt19937 rnd(5);
    const auto record = [&](uint64_t v) {
        if (rnd() % 8 == 0) std::this_thread::sleep_for(std::chrono::milliseconds(3));   // (recording takes its time: the game may be ahead of it)
        record_part(0);
        const uint64_t seq = record_part(v);
        {
            std::lock_guard lk(rec_mu);
            if (v > recorded) recorded = v;
            if (seq % 3 == 0) meter.value = v, meter.seq = seq;
        }
        rec_cv.notify_all();
    };
    // (a submission's work before its wait for the signal is recorded and sent, its value is not reached: burst_end closes the recording)
    const auto record_open = [&](uint64_t v) {
        const uint64_t seq = record_part(0);
        std::lock_guard lk(rec_mu);
        if (seq % 2) meter.value = v, meter.seq = seq;
    };
    for (;;) {
        Job j;
        {
            std::unique_lock lk(q_mu);
            q_cv.wait(lk, [] { return !q_jobs.empty() || stop; });
            if (stop) return;
            j = q_jobs.front(), q_jobs.pop_front();
        }
        moved++;
        if (j.kind == 0) stopped.push_back(j.value), record_open(j.value);
        else if (j.kind == 1) held_present = j.value;
        else signals++;
        // (one signal lets one frame's submission on; its present after it)
        while (signals && !stopped.empty()) signals--, record(stopped.front()), stopped.pop_front();
        if (held_present && stopped.empty()) {
            record(held_present), held_present = 0;
            present_copy();
            std::lock_guard lk(q_mu);
            q_presents--, q_space.notify_all();
        }
#ifdef BREAK_JOB_DONE   // (a control: a job counted as done only once its work has gone on. A catch-up before the signal then never comes back)
        if (!stopped.empty()) {
            std::unique_lock lk(q_mu);
            q_cv.wait(lk, [] { return !q_jobs.empty() || stop; });
            continue;
        }
        std::lock_guard lk(q_mu);
        q_done = q_handed - q_jobs.size();
#else
        std::lock_guard lk(q_mu);
        q_done++;
#endif
        q_idle.notify_all();
    }
}
void gpu_thread(unsigned seed) {
    std::mt19937 rnd(seed);
    for (;;) {
        Work w;
        {
            std::unique_lock lk(gpu_mu);
            gpu_cv.wait(lk, [] { return !gpu_work.empty() || stop; });
            if (stop) return;
            w = gpu_work.front();
        }
        std::this_thread::sleep_for(std::chrono::microseconds(w.parts * (300 + rnd() % 700)));   // (the slowest of them, or nothing would ever be owed)
        {
            std::lock_guard lk(gpu_mu);
            gpu_work.pop_front();
            if (w.rec > rec_done) rec_done = w.rec;
            if (w.value > gpu_done) gpu_done = w.value;
            if (w.fence) *w.fence = true;
        }
        moved++;
        gpu_cv.notify_all();
    }
}
/// vk_replay.cpp mkwvk_table_before_map_change: what is owed is waited for, then the render thread is caught up with
void map_change() {
    maps++, maps_owed += loop.owed() != 0;
#ifndef BREAK_MAP_PAY
    loop.pay(true);
#endif
    wait_queue_empty();
    CHECK(!i_am_main || loop.owed() == 0);   // (the game's thread owes nothing when the map changes, whatever the GPU has got to by itself)
}
/// vk_replay.cpp co_read of the exposure's sums: the CPU sets them back to zero next, so none of a part recorded by now may land after it
void read_meter() {
    uint64_t value, seq;
    {
        std::lock_guard lk(rec_mu);
        value = meter.value, seq = meter.seq;
    }
    const ReadPlan plan = read_plan(read_rule(value, gpu_done.load(), loop.owed()), true, false);
    if (plan.frame) loop.pay(true);
    if (plan.writer) {
        meter_waits++;
#ifndef BREAK_FLUSH   // (a control: what is held is not sent before the wait for it. The part is the stopped frame's: no present sends it)
        queue_flush_for();
#endif
#ifdef BREAK_WRITER_WHOLE   // (a control: its whole submission waited for, which may be the one stopped at the signal still to come)
        gpu_wait([value] { return gpu_done.load() >= value; });
#else
        gpu_wait([seq] { return rec_done.load() >= seq; });
#endif
    }
    meter_reads++;
    CHECK(rec_done.load() >= seq);
}
int run_loop(int count) {
    std::thread render(render_thread), recorder(recorder_thread), gpu(gpu_thread, 1);
    std::atomic<bool> over{false};
    std::thread dog([&] {
        uint64_t seen = moved;
        auto at = Clock::now();
        while (!over) {
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
            if (moved != seen) seen = moved, at = Clock::now();
            if (Clock::now() - at > std::chrono::seconds(HANG_S)) {
                std::printf("DEADLOCK: nothing has moved for %d s: owed %llu, recorded %llu, the GPU at %llu, handed %llu, done %llu\n", HANG_S,
                            (unsigned long long)loop.owed(), (unsigned long long)recorded.load(), (unsigned long long)gpu_done.load(),
                            (unsigned long long)q_handed, (unsigned long long)q_done);
                std::fflush(stdout);
                std::_Exit(3);
            }
        }
    });
    // (another of the game's threads, which remaps pools as it likes: a loader's)
    std::thread loader([&] {
        std::mt19937 rnd(7);
        while (!over) std::this_thread::sleep_for(std::chrono::microseconds(rnd() % 40000)), map_change();
    });
    i_am_main = true;
    std::mt19937 rnd(3);
    uint64_t before = 0, last = 0;   // (the fences of the frames N-2 and N-1)
    for (int n = 0; n < count; n++) {
        // the CPU's work of the frame, then its submission and present: on the presenting thread in the game, late now and then
        const uint64_t sub = ++q_values, pres = ++q_values;
        std::thread presenter([&, late = rnd() % 5 == 0] {
            if (late) std::this_thread::sleep_for(std::chrono::microseconds(500));
            {
                std::lock_guard lk(frames_mu);
                frames.submit(sub), frames.present(pres);
            }
            {
                std::lock_guard lk(order_mu);
                waits_open++;
                enqueue(0, sub);
            }
            waits_cv.notify_all();
            enqueue(1, pres);
        });
        if (n % 97 == 5) guard.hold(sub);   // (a learned page left in place)
        if (n % 211 == 100) guard.learned();
        // 1. the wait for the frame before the last
        if (before) {
            CHECK(loop.wait(before, 1000000000ull) == 1);
            CHECK(recorded.load() >= before);
            CHECK(gpu_done.load() >= before || (loop.owed() == before && loop.mine()));
        }
        // 2. what may change only while the GPU is idle: pools are remapped now and then, results read
        if (rnd() % 5 == 0) map_change(), CHECK(gpu_done.load() >= before);
        if (rnd() % 3 == 0) read_meter();
        if (rnd() % 4 == 0) switch (read_rule(before, gpu_done.load(), loop.owed())) {   // (not in every frame: the wait after the signal is to be seen too)
        case Read::Nothing: break;
        case Read::Writer: loop.pay(true), CHECK(gpu_done.load() >= before), reads_checked++; break;
        default: CHECK(!"the frame before the last is what is owed");
        }
        presenter.join();   // (the signal is for the frame handed over)
        // 3. the signal
        bool due;
        {
            std::lock_guard lk(order_mu);
            waits_open--;
            enqueue(2, 0);
            due = waits_open > 0;
        }
#ifndef BREAK_SETTLE
        if (!due) loop.settle();
#endif
        CHECK(gpu_done.load() >= before);   // (the next frame starts with the one before the last finished, as on the console)
        before = last, last = pres;
        moved++;
        if (failed) break;
    }
    const auto& c = loop.n;
    over = true;
    loader.join();
    {
        std::lock_guard a(q_mu);
        std::lock_guard b(gpu_mu);
        std::lock_guard d(rec_mu);
        stop = true;
    }
    q_cv.notify_all(), gpu_cv.notify_all(), rec_cv.notify_all(), q_space.notify_all();
    {
        std::lock_guard lk(ring_mu);
        ring_cv.notify_all(), parts_cv.notify_all();
    }
    render.join(), recorder.join();
    submits.stop();
    if (submit_thread.joinable()) submit_thread.join();
    gpu.join(), dog.join();
    std::printf("%d frames: let on early %lld times, the GPU done by then %lld, in full %lld, learning %lld, held %lld; %lld pays (%lld before the signal); %lld pools "
                "remapped, %lld of them with a wait owed\n", count, (long long)c.early, (long long)c.done, (long long)c.full, (long long)c.kept[Guard::Learning],
                (long long)c.kept[Guard::Held], (long long)c.pays, (long long)c.pays_early, (long long)maps, (long long)maps_owed);
    std::printf("  %lld slots waited for, %lld copies presented, %lld submissions joined (submit thread %s), %lld reads of the exposure's sums, %lld waited for their writer\n",
                (long long)slot_waits, (long long)copies, (long long)submits.joined, submits_on ? "on" : "off", (long long)meter_reads, (long long)meter_waits);
    // (the cases this is for have come up. Looked at in the long runs, on a machine that is not kept busy: how many there are is the machine's)
    if (count >= 600) CHECK(copies > 0 && meter_waits > 0 && (slot_count > 6 || slot_waits > 0) && c.early > 0 && maps_owed > 0 && c.pays > c.pays_early && c.kept[Guard::Learning] > 0);
    return failed;
}
} // namespace

int main(int argc, char** argv) {
    const char* what = argc > 1 ? argv[1] : "rules";
    if (!std::strcmp(what, "rules")) reads(), pages(), frames_and_guard(), late(), signal_end::run();
    else submits_on = argc < 4 || std::strcmp(argv[3], "nosubmit"), slot_count = argc > 4 ? std::atoi(argv[4]) : 12, presents_ahead = argc > 5 ? std::atoi(argv[5]) : 1, run_loop(argc > 2 ? std::atoi(argv[2]) : 2000);
    if (failed) return std::printf("%d checks failed\n", failed), 1;
    std::printf("PASS %s\n", what);
    return 0;
}
