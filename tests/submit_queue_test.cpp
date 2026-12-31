// gpu/vk/submit_queue.h with its thread, posters and drainers, and no GPU (tests/test_submit_queue.py)
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <random>
#include <thread>

#include "submit_queue.h"

using namespace mkwvk;
#define CHECK(x) ((x) ? void() : (std::printf("%s:%d: %s\n", __FILE__, __LINE__, #x), std::exit(1)))

namespace {
VkCommandBufferSubmitInfo cb(uint64_t n) {
    VkCommandBufferSubmitInfo c{VK_STRUCTURE_TYPE_COMMAND_BUFFER_SUBMIT_INFO};
    c.commandBuffer = (VkCommandBuffer)(uintptr_t)n;
    return c;
}
/// The renderer's side: a lock the posters hold (dev.present_mu), what is held, and a queue that two may not use at once
struct Rig {
    SubmitQueue q;
    std::thread th;
    std::mutex present;                       // (dev.present_mu)
    std::vector<VkCommandBufferSubmitInfo> pend;
    std::atomic<bool> pend_held{false};
    uint64_t next_cb = 0, batch = 0;          // (present)
    std::atomic<int> in_queue{0};
    std::vector<uint64_t> ran;                // (the queue's, in the order it got them)
    uint64_t batch_made = 0, sparse_seen = 0;
    int copies = 0, made = 0, slow_us = 0;
    int64_t late = 0;                         // (the thread's: the windows that ran out, as of its last submit)
    bool ran_out = false;                     // (the thread's: the last window did)
    std::atomic<bool> window_open{false};     // (between a copy's submit and its present)
    bool refuse_copy = false;
    std::vector<uint32_t> shown;              // (the images presented by the thread itself, in order)
    int not_shown = 0;
    std::atomic<bool> own_open{false};        // (from such a copy's submit to its present)

    void use(const char*) { CHECK(in_queue.fetch_add(1) == 0); }
    void leave() { in_queue.fetch_sub(1); }
    VkResult make(SubmitJob& j, bool& left_out) {
        use("submit");
        if (q.windows_late != late) late = q.windows_late, ran_out = true;   // (3 ms at most: past that the queue goes on, and counts it)
        CHECK(!window_open.load() || ran_out);
        CHECK(!own_open.load());
        CHECK(!j.cbs.empty());
        for (const auto& c : j.cbs) ran.push_back((uint64_t)(uintptr_t)c.commandBuffer);
        if (j.batch) CHECK(j.batch > batch_made), batch_made = j.batch;
        if (j.sparse.semaphore) CHECK(j.sparse.value >= sparse_seen), sparse_seen = j.sparse.value;
        made++, copies += j.copy;
        CHECK(!j.copy || ((j.ticket || j.presents) && j.fence && j.rendered.semaphore && j.acquired.semaphore));
        if (slow_us) std::this_thread::sleep_for(std::chrono::microseconds(slow_us));
        if (j.copy && refuse_copy) left_out = true;
        else if (j.window) ran_out = false, window_open = true;
        else if (j.presents) own_open = true;
        leave();
        return VK_SUCCESS;
    }
    void start() {
        th = std::thread([this] {
            q.run([this](SubmitJob& j, bool& l) { return make(j, l); }, [this] { return pend_held.load(); },
                  [this] {
                      std::unique_lock lk(present, std::try_to_lock);
                      if (!lk || pend.empty()) return false;
                      send();
                      return true;
                  },
                  [] {}, [this](const SubmitJob& j, VkResult res, bool left_out) { present_own(j, res, left_out); });
        });
    }
    void present_own(const SubmitJob& j, VkResult res, bool left_out) {
        CHECK(res == VK_SUCCESS && left_out == refuse_copy);
        if (left_out) return void(not_shown++);
        if (slow_us) std::this_thread::sleep_for(std::chrono::microseconds(slow_us));
        use("present");
        CHECK(own_open.exchange(false));      // (nothing between the copy's submit and it)
        shown.push_back(j.index);
        leave();
    }
    /// A copy the thread presents itself: nobody waits for it but the next one
    void copy_own(uint32_t index) {
        q.wait_presented();
        CHECK(!own_open.load() && shown.size() + (size_t)not_shown == (size_t)index);   // (the one before is out)
        SubmitJob j;
        std::lock_guard lk(present);
        send();
        j.cbs.push_back(cb(++next_cb));
        j.copy = j.joins = j.presents = true, j.index = index;
        j.fence = (VkFence)(uintptr_t)1, j.rendered.semaphore = (VkSemaphore)(uintptr_t)2, j.acquired.semaphore = (VkSemaphore)(uintptr_t)3;
        q.post(std::move(j), [this] { start(); });
    }
    /// (present held) a recording held; what is held handed over
    void hold() { pend.push_back(cb(++next_cb)), pend_held = true; }
    void send(uint64_t sparse = 0) {
        if (pend.empty()) return;
        SubmitJob j;
        j.cbs.swap(pend);
        j.batch = ++batch;
        if (sparse) j.sparse.semaphore = (VkSemaphore)(uintptr_t)7, j.sparse.value = sparse;
        pend_held = false;
        q.post(std::move(j), [this] { start(); });
    }
    bool copy(bool joins, bool window) {
        SubmitTicket t;
        SubmitJob j;
        {
            std::lock_guard lk(present);
            send();
            j.cbs.push_back(cb(++next_cb));
            j.copy = true, j.joins = joins, j.window = window, j.ticket = &t;
            j.fence = (VkFence)(uintptr_t)1, j.rendered.semaphore = (VkSemaphore)(uintptr_t)2, j.acquired.semaphore = (VkSemaphore)(uintptr_t)3;
            q.post(std::move(j), [this] { start(); });
        }
        q.wait(t);
        if (t.left_out) return false;
        if (window) std::this_thread::sleep_for(std::chrono::microseconds(200)), window_open = false, q.window_done();
        return true;
    }
    void end() {
        {
            std::lock_guard lk(present);
            send();
        }
        q.stop();
        th.join();
        for (size_t i = 0; i < ran.size(); i++) CHECK(ran[i] == i + 1);   // (every one, once, in the order they were recorded)
        CHECK(ran.size() == next_cb && batch_made == batch);
    }
};

void threads(bool joins, bool window, int slow_us, bool own = false) {
    auto r = std::make_unique<Rig>();
    r->slow_us = slow_us;
    r->start(), r->q.started = true;
    std::atomic<bool> stop{false};
    std::thread presenter([&] {
        for (int i = 0; i < 150; i++) own ? r->copy_own((uint32_t)i) : CHECK(r->copy(joins, window));
        r->q.wait_presented();
        stop = true;
    });
    std::thread drainer([&] {   // (a user of the queue itself: a sparse bind, a read-back)
        uint64_t sparse = 0;
        while (!stop) {
            {
                std::lock_guard lk(r->present);
                r->send(++sparse);
                r->q.drain();
                CHECK(!r->own_open.load());   // (drained: the present was called too)
                r->use("own");
                std::this_thread::sleep_for(std::chrono::microseconds(30));
                r->leave();
            }
            std::this_thread::sleep_for(std::chrono::microseconds(170));
        }
    });
    std::mt19937 rng(3);
    while (!stop) {
        {
            std::lock_guard lk(r->present);
            r->hold();
            if (rng() % 4 == 0) r->send();
            else r->q.poke([] {});
        }
        std::this_thread::sleep_for(std::chrono::microseconds(rng() % 60));
    }
    presenter.join(), drainer.join();
    r->end();   // (the thread joined: its counts may be read)
    CHECK(r->copies == 150);
    CHECK(r->shown.size() == (own ? 150u : 0u));
    for (uint32_t i = 0; i < r->shown.size(); i++) CHECK(r->shown[i] == i);
}
}   // namespace

int main() {
    {   // (nothing posted yet: a drain has nothing to wait for, with no thread made)
        SubmitQueue q;
        q.drain();
        CHECK(!q.started);
    }
    {   // what joins what
        SubmitJob a, b, c, d;
        a.batch = 1, a.rec = 5, a.cbs = {cb(1)};
        b.batch = 2, b.rec = 4, b.signal = 9, b.any_signal = true, b.cbs = {cb(2)}, b.sparse.semaphore = (VkSemaphore)(uintptr_t)7, b.sparse.value = 3;
        c.copy = true, c.cbs = {cb(3)}, c.fence = (VkFence)(uintptr_t)8;
        d = c, d.joins = true;
        CHECK(a.takes(b) && !a.takes(c) && a.takes(d) && !c.takes(b) && !d.takes(b));
        a.take(std::move(b));
        CHECK(a.batch == 2 && a.rec == 5 && a.signal == 9 && a.any_signal && a.sparse.value == 3 && !a.copy);
        a.take(std::move(d));
        CHECK(a.cbs.size() == 3 && a.copy && a.fence == c.fence && a.batch == 2 && a.sparse.value == 3 && !a.takes(c));
    }
    {   // what is held goes out with nobody sending it
        auto r = std::make_unique<Rig>();
        {
            std::lock_guard lk(r->present);
            r->hold(), r->hold();
            r->q.poke([&] { r->start(); });
        }
        for (int i = 0; i < 2000 && r->pend_held; i++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        {
            std::lock_guard lk(r->present);
            CHECK(r->pend.empty());
            r->q.drain();
            CHECK(r->ran.size() == 2 && r->made == 1);
        }
        r->end();
    }
    {   // a copy left out: its poster is told, and no window is left open
        auto r = std::make_unique<Rig>();
        r->refuse_copy = true;
        CHECK(!r->copy(true, true));
        std::lock_guard lk(r->q.mu);
        CHECK(!r->q.windowed);
        r->q.mu.unlock(), r->end(), r->q.mu.lock();
    }
    {   // the thread's own present: its poster goes on at once, and the next one waits for it; one left out is said so and holds nobody up
        auto r = std::make_unique<Rig>();
        r->q.wait_presented();   // (none yet: nothing to wait for)
        r->slow_us = 20000;
        const auto t0 = std::chrono::steady_clock::now();
        r->copy_own(0);
        CHECK(std::chrono::steady_clock::now() - t0 < std::chrono::milliseconds(15));
        r->copy_own(1);
        CHECK(std::chrono::steady_clock::now() - t0 >= std::chrono::milliseconds(40));
        while (!r->own_open) std::this_thread::yield();
        {   // (a drain with nothing else posted, between that copy's submit and its present: the queue is the caller's only after both)
            std::lock_guard lk(r->present);
            r->q.drain();
            CHECK(!r->own_open.load() && r->shown.size() == 2);
        }
        r->q.wait_presented();
        r->slow_us = 0, r->refuse_copy = true;
        r->copy_own(2), r->copy_own(3), r->q.wait_presented();
        CHECK(r->shown.size() == 2 && r->not_shown == 2);
        r->end();
    }
    threads(true, false, 0, true), threads(true, false, 40, true);
    threads(true, false, 0), threads(true, true, 40), threads(false, true, 0), threads(false, false, 80);
    std::puts("ok");
}
