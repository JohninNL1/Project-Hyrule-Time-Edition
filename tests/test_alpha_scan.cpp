// The blocks of an ASTC texture read by several threads (gpu/vk/alpha_scan.h) against vk_texture.cpp's own single read, which the check
// (test_alpha_scan.py) cuts out of it: the same answer for every storage, by the workers there are and no other thread, and a worker that
// comes after the answer reads nothing.
#include <sys/mman.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <random>
#include <set>
#include <thread>
#include <vector>
#include <array>
#include "alpha_scan.h"
#define CHECK(x, ...) do { if (!(x)) { std::fprintf(stderr, "%d: %s: ", __LINE__, #x); std::fprintf(stderr, __VA_ARGS__); std::fputc('\n', stderr); std::_Exit(1); } } while (0)

// ---- the renderer's workers: two, as vk_jobs.cpp has on the PS5
static std::mutex mu;
static std::condition_variable cv;
static std::deque<std::function<void()>> queue_;
static std::atomic<bool> held{false};   // (the workers busy with something else)
static std::atomic<int> running{0};
static void worker() {
    for (;;) {
        std::function<void()> fn;
        {
            std::unique_lock lk(mu);
            cv.wait(lk, [] { return !queue_.empty() && !held; });
            fn = std::move(queue_.front()), queue_.pop_front(), running++;
        }
        fn();
        running--;
    }
}
static void jobs_push(std::function<void()> fn, bool) { { std::lock_guard lk(mu); queue_.push_back(std::move(fn)); } cv.notify_one(); }
static void settle() { for (;;) { { std::lock_guard lk(mu); if (queue_.empty() && !running) return; } std::this_thread::yield(); } }

// ---- the renderer's host, and which thread read what
struct Host { const uint8_t* (*gpu_ptr)(uint64_t, uint64_t*); bool (*gpu_read)(uint64_t, void*, uint64_t); };
static const uint8_t* storage;
static uint64_t storage_size, piece;   // (piece: how much a look finds in one stretch)
static const uint8_t* ptr_of(uint64_t gpu, uint64_t* avail) { *avail = std::min(storage_size - gpu, piece - gpu % piece); return storage + gpu; }
static bool read_of(uint64_t gpu, void* to, uint64_t n) { return gpu + n <= storage_size && std::memcpy(to, storage + gpu, n); }
static const Host the_host{ptr_of, read_of}, *host = &the_host;
static bool threads_on;
static bool alpha_threads() { return threads_on; }
using namespace mkwvk;
//CUT//
static std::mutex who_mu;
static std::set<std::thread::id> who;
static std::atomic<uint64_t> looked{0};

int main() {
    for (int i = 0; i < 2; i++) std::thread(worker).detach();
    std::mt19937_64 rng(5);
    const uint64_t most = 12ull << 20;
    auto* const mem = (uint8_t*)mmap(nullptr, most, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    CHECK(mem != MAP_FAILED, "memory");
    // (blocks of each kind, found by the cut function itself among random ones)
    std::vector<std::array<uint8_t, 16>> kinds[3];   // (reserved, none, alpha)
    for (uint64_t tries = 0; tries < 400000; tries++) {
        std::array<uint8_t, 16> b;
        const uint64_t v[2] = {rng(), rng()};
        std::memcpy(b.data(), v, 16);
        auto& to = kinds[astc_block_alpha(b.data()) + 1];
        if (to.size() < 500) to.push_back(b);
    }
    kinds[0].push_back({});
    CHECK(kinds[0].size() > 100 && kinds[1].size() > 100 && kinds[2].size() > 100, "%zu %zu %zu", kinds[0].size(), kinds[1].size(), kinds[2].size());
    storage = mem, piece = 1ull << 40;
    int seen[3] = {0, 0, 0};
    for (int round = 0; round < 420; round++) {
        // sizes from under the line up, whole parts and not, now and then no whole block at the end
        uint64_t size = (round % 3 == 0 ? alpha_scan::kFrom - 64 * (rng() % 3) : alpha_scan::kFrom + 16 * (rng() % ((most - alpha_scan::kFrom) / 16)));
        if (round % 29 == 0) size -= 1 + rng() % 15;
        const int filling = round % 7;   // (0: nothing valid; 1: one valid; 2-3: none with alpha; 4-6: one or a few with)
        for (uint64_t b = 0; b * 16 < size; b++) {
            const auto& from = kinds[filling < 2 || rng() % 3 == 0 ? 0 : 1];
            std::memcpy(mem + b * 16, from[rng() % from.size()].data(), 16);
        }
        const uint64_t blocks = size / 16, parts = alpha_scan::kPart;
        const uint64_t places[] = {0, blocks - 1, parts - 1, parts, blocks / parts * parts - 1, rng() % blocks, rng() % blocks};
        const uint64_t at = std::min(places[rng() % 7], blocks - 1);
        if (filling == 1) std::memcpy(mem + at * 16, kinds[1][rng() % kinds[1].size()].data(), 16);
        if (filling >= 4) for (int k = 0; k < filling - 3; k++) std::memcpy(mem + (k ? rng() % blocks : at) * 16, kinds[2][rng() % kinds[2].size()].data(), 16);
        storage_size = size;
        threads_on = false;
        const int one = astc_storage_alpha(0, size);
        threads_on = true;
        held = round % 5 == 1;   // (no worker comes until it is over)
        const int many = astc_storage_alpha(0, size);
        CHECK(one == many, "round %d, %llu bytes, filling %d: %d alone, %d together", round, (unsigned long long)size, filling, one, many);
        seen[one + 1]++;
        if (held) {
            // the workers come to it now: the storage may be gone
            CHECK(!mprotect(mem, most, PROT_NONE), "mprotect");
            { std::lock_guard lk(mu); held = false; }
            cv.notify_all(), settle();
            CHECK(!mprotect(mem, most, PROT_READ | PROT_WRITE), "mprotect");
        }
    }
    CHECK(seen[0] > 20 && seen[1] > 50 && seen[2] > 50, "%d %d %d", seen[0], seen[1], seen[2]);
    // in several stretches: read as before, by the asking thread
    settle(), piece = 1ull << 20, storage_size = most;
    CHECK(astc_storage_alpha(0, most) >= 0, "in stretches");
    CHECK(queue_.empty(), "a worker was asked");
    // every block once when there is no alpha, by the asking thread and the two workers
    for (uint64_t b = 0; b * 16 < most; b++) std::memcpy(mem + b * 16, kinds[1][b % kinds[1].size()].data(), 16);
    size_t together = 0, asker = 0;
    for (int i = 0; i < 20; i++) {
        who.clear(), looked = 0;
        const int r = alpha_scan::scan(mem, most, [](const uint8_t* b) {
            if (((uintptr_t)b & 0xffff) == 0) { std::lock_guard lk(who_mu); who.insert(std::this_thread::get_id()); }
            looked.fetch_add(1, std::memory_order_relaxed);
            return astc_block_alpha(b);
        }, 2, [](std::function<void()> fn) { jobs_push(std::move(fn), true); });
        CHECK(r == 0 && looked == most / 16, "%d, %llu blocks looked at", r, (unsigned long long)looked.load());
        settle();
        // (on a busy machine the two workers may have taken every part before the asking thread's first: allowed, now and then)
        CHECK(!who.empty() && who.size() <= 3, "%zu threads", who.size());
        together = std::max(together, who.size()), asker += who.count(std::this_thread::get_id());
    }
    CHECK(asker > 0, "the asking thread never read a part");
    CHECK(together > 1, "no worker ever helped");
    // the only alpha is in a part a worker is slow with: the asking thread, done with all others, waits for it
    static std::atomic<bool> begun{false};
    static const std::thread::id asking = std::this_thread::get_id();
    const int slow = alpha_scan::scan(mem, 8 * alpha_scan::kPart * 16, [](const uint8_t*) {
        if (std::this_thread::get_id() == asking) {
            while (!begun) std::this_thread::yield();
            return 0;
        }
        if (!begun.exchange(true)) return std::this_thread::sleep_for(std::chrono::milliseconds(200)), 1;
        return 0;
    }, 2, [](std::function<void()> fn) { jobs_push(std::move(fn), true); });
    CHECK(slow == 1, "%d: a worker's part not waited for", slow);
    settle();
    std::printf("PASS: the blocks' alpha read together as alone (%d with none valid, %d with none, %d with alpha), by %zu threads at most\n", seen[0], seen[1], seen[2], together);
    std::fflush(stdout), std::_Exit(0);
}
