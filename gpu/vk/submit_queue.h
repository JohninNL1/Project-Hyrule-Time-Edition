// The queue's submits on a thread of their own (vk_replay.cpp, RX_VK_SUBMIT_THREAD; after Longshot Oberon's SUBQ1): the jobs, their order and who waits
// for what. tests/test_submit_queue.py runs it with threads and no GPU.
//
// On the console vkQueueSubmit2 ends in sceAgcDriverSubmitDcb, and that call does not come back while the GPU is still at what was sent
// before it. Every submit was made under dev.present_mu, by whichever thread sent what was held, and the replay takes that lock at
// every recording slot it uses again, the recorder at every part: all of them stood still for as long as the console kept somebody
// else's call. And the frame's last batch lay held with the GPU idle until something sent it.
// Now one thread makes every submit, in order, holding none of the renderer's locks. It sends what is held as soon as the GPU has no more than
// one of its submissions left, and what comes while the console keeps the thread goes out as one.
// - A job is posted with dev.present_mu held. Who uses the queue itself holds that lock and drains first: nothing is posted meanwhile, so
//   the queue is the caller's when drain() returns and for as long as it holds the lock.
// - A wait for a batch may begin before its submit is made: the timelines allow that, and nothing else names a batch.
// - The copy to the screen names a fence and a binary semaphore: its poster waits until that submit is made (wait), and where the
//   presents have a queue of their own no other submit is made until the present was called (window, 3 ms at most): the driver's
//   present goes through the same locks, and its flip waits for all that was sent before the call.
// - Or the thread calls the present itself, right behind that submit (presents; after Longshot Oberon's TURBO3): its poster goes on at once, and
//   the next present, or whoever makes the swapchain again, waits for it (wait_presented). A drain has it behind it as well. It is called with
//   none of the renderer's locks, as the submits are, and may take none: their holder may be in drain().
#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <mutex>
#include <vector>

#include <vulkan/vulkan_core.h>

namespace mkwvk {

struct SubmitTicket {
    bool made = false;       // (SubmitQueue::mu)
    bool left_out = false;   // (refused for good: what waits for it goes on, but its commands did not run)
    VkResult result = VK_SUCCESS;
};
struct SubmitJob {
    std::vector<VkCommandBufferSubmitInfo> cbs;
    uint64_t batch = 0, signal = 0, rec = 0;   // (what batch_tl, timeline and rec_timeline come to at its end)
    bool any_signal = false;
    uint64_t reflex = 0;                       // (NVIDIA Reflex: the game frame of its first command buffer)
    VkSemaphoreSubmitInfo sparse{};            // (the sparse binds it comes after: one timeline, the latest value; no semaphore: none)
    // a copy to the screen:
    bool copy = false;                         // (nothing is added behind it)
    bool joins = false;                        // (it may go out in one submission with the batch before it: RX_VK_PRESENT_MERGE)
    bool window = false;                       // (no submit after it until its present was called)
    VkSemaphoreSubmitInfo acquired{}, rendered{};
    VkFence fence = VK_NULL_HANDLE;
    SubmitTicket* ticket = nullptr;
    bool presents = false;                     // (the thread calls its present: no ticket, no window)
    uint32_t index = 0;                        // (the swapchain's image it shows)

    bool takes(const SubmitJob& b) const { return !copy && (!b.copy || b.joins); }
    /// b, the job behind this one, made part of it
    void take(SubmitJob&& b) {
        cbs.insert(cbs.end(), b.cbs.begin(), b.cbs.end());
        batch = std::max(batch, b.batch), rec = std::max(rec, b.rec), signal = std::max(signal, b.signal), any_signal |= b.any_signal;
        if (b.sparse.semaphore && (!sparse.semaphore || b.sparse.value > sparse.value)) sparse = b.sparse;
        if (b.copy) presents = b.presents, index = b.index, copy = true, joins = b.joins, window = b.window, acquired = b.acquired, rendered = b.rendered, fence = b.fence, ticket = b.ticket;
    }
};

struct SubmitQueue {
    std::mutex mu;                         // (taken after dev.present_mu, never before it)
    std::condition_variable cv, made_cv;   // (the thread's; who waits for a submit, or for all of them)
    std::deque<SubmitJob> jobs;
    bool started = false, busy = false, windowed = false, stopping = false;
    bool presenting = false;               // (from the post of a copy the thread presents to the end of its present)
    std::atomic<bool> used{false};         // (a job was ever posted, or something held: a drain has something to look at)
    int64_t joined = 0, windows_late = 0;

    /// (dev.present_mu held) start: called once, before the first job is seen
    template <class Start>
    void post(SubmitJob&& j, Start&& start) {
        {
            std::lock_guard lk(mu);
            if (j.presents) presenting = true;
            jobs.push_back(std::move(j));
            used.store(true, std::memory_order_release);
            if (!started) started = true, start();
        }
        cv.notify_one();
    }
    /// Something is held: the thread looks whether the GPU has room for it
    template <class Start>
    void poke(Start&& start) {
        {
            std::lock_guard lk(mu);
            used.store(true, std::memory_order_release);
            if (!started) started = true, start();
        }
        cv.notify_one();
    }
    void wait(const SubmitTicket& t) {
        std::unique_lock lk(mu);
        made_cv.wait(lk, [&] { return t.made; });
    }
    /// (dev.present_mu held) Until every job posted is made
    void drain() {
        if (!used.load(std::memory_order_acquire)) return;
        std::unique_lock lk(mu);
        made_cv.wait(lk, [&] { return jobs.empty() && !busy; });
    }
    /// Until the last copy's present that is the thread's to call was called, or was not to be. At once when there is none
    void wait_presented() {
        if (!used.load(std::memory_order_acquire)) return;
        std::unique_lock lk(mu);
        made_cv.wait(lk, [&] { return !presenting; });
    }
    /// The present of the last copy was called
    void window_done() {
        {
            std::lock_guard lk(mu);
            windowed = false;
        }
        cv.notify_one();
    }
    /// (tests) the thread's end, once its jobs are made
    void stop() {
        {
            std::lock_guard lk(mu);
            stopping = true;
        }
        cv.notify_one();
    }

    /// The thread. make(job): one submission. held(): whether something is held; send_held(): posts it if the GPU has room, and whether it
    /// did (called without mu; it may only try dev.present_mu: its holder may be in drain()). idle(): nothing to do for now (mu held).
    /// present(job, result, left_out): the present of a copy that has presents (without mu; neither may it take dev.present_mu)
    template <class Make, class Held, class SendHeld, class Idle, class Present>
    void run(Make&& make, Held&& held, SendHeld&& send_held, Idle&& idle, Present&& present) {
        std::unique_lock lk(mu);
        for (;;) {
            if (windowed && !cv.wait_for(lk, std::chrono::milliseconds(3), [&] { return !windowed || stopping; })) windowed = false, windows_late++;
            if (jobs.empty()) {
                if (stopping) return;
                idle();
                if (!held()) {
                    cv.wait(lk, [&] { return !jobs.empty() || windowed || stopping || held(); });
                    continue;
                }
                lk.unlock();
                const bool sent = send_held();
                lk.lock();
                // (the GPU has enough for now: looked at again in a moment, or at once when there is a job)
                if (!sent && jobs.empty()) cv.wait_for(lk, std::chrono::microseconds(100), [&] { return !jobs.empty() || stopping; });
                continue;
            }
            SubmitJob j = std::move(jobs.front());
            jobs.pop_front();
            while (!jobs.empty() && j.takes(jobs.front())) {   // (what came while the console kept the call)
                j.take(std::move(jobs.front()));
                jobs.pop_front();
                joined++;
            }
            busy = true;
            lk.unlock();
            bool left_out = false;
            const VkResult res = make(j, left_out);
            if (j.presents) present(j, res, left_out);
            lk.lock();
            busy = false;
            if (j.presents) presenting = false;
            if (j.window && res == VK_SUCCESS && !left_out) windowed = true;
            if (j.ticket) j.ticket->result = res, j.ticket->left_out = left_out, j.ticket->made = true;
            made_cv.notify_all();
        }
    }
};
} // namespace mkwvk
