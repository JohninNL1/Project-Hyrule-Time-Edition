"""Compile actual idle cleanup/FSR retirement functions with display and GPU fences.

Verifies that shared images survive outstanding display jobs and the GPU drain,
and FSR images survive until their retirement value completes after switching away.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]


def main():
    fg = (ROOT / 'gpu/vk/vk_framegen.cpp').read_text()
    fsr = (ROOT / 'gpu/vk/vk_fsr3fi.cpp').read_text()
    idle = block(fg, 'void framegen_idle(bool recorded)')
    release = '\n'.join(block(fsr, signature) for signature in
                        ['void drop_image(Image& t)', 'void free_dead()', 'void release()'])
    fixture = r'''
#define HOOKSHOT_LOSSLESS 1
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <mutex>
#include <thread>
#include <utility>
#include <vector>
#include "framegen_idle.h"
#define VK_NULL_HANDLE 0
void logf(const char *, ...) {}
std::atomic<int> failures{0};
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); failures++; } } while (0)
namespace fsr3fi {
struct Image { int image = 0; };
struct {
    Image internal[3], made[2];
    int ready = 0, width = 0, height = 0, render_width = 0, render_height = 0;
    uint32_t retry_in = 7, retry_wait = 120;   // (images refused before: forgotten once they are let go)
} g;
std::atomic<bool> without_images{true};
std::vector<std::pair<uint64_t, Image>> dead;
uint64_t retired = 17, completed = 0;
int destroyed = 0;
std::vector<Image*> all_images() {
    return {&g.internal[0], &g.internal[1], &g.internal[2], &g.made[0], &g.made[1]};
}
uint64_t vk_retirement_value() { return retired; }
uint64_t vk_timeline_completed() { return completed; }
void destroy_now(Image& t) { CHECK(t.image); destroyed++; t = {}; }
bool wanted = false;
int frames_wanted() { return wanted; }
''' + release + r'''
}
struct Set { bool busy = false; };
std::mutex arrival_mu;
std::condition_variable arrival_cv;
bool display_wait_entered = false;
struct DisplayCondition {
    std::condition_variable cv;
    template<class P> void wait(std::unique_lock<std::mutex>& lock, P predicate) {
        if (!predicate()) {
            std::lock_guard arrival(arrival_mu);
            display_wait_entered = true;
            arrival_cv.notify_all();
        }
        cv.wait(lock, predicate);
    }
    void notify_all() { cv.notify_all(); }
};
struct {
    std::mutex mu;
    DisplayCondition cv;
    std::deque<int> jobs;
    Set sets[3];
    uint32_t w = 0, h = 0;
    int mult = 2;
} fg;
struct { std::mutex present_mu; int hdr = 0; } dev;
struct { int framegen = 0, framegen_by = 0, hdr = 0; } opts;
bool on = false, fsr_given = false;
bool framegen_on() { return on; }
std::mutex drain_mu;
std::condition_variable drain_cv;
bool drain_entered = false, gpu_done = false;
std::atomic<int> dropped{0};
void device_wait_idle_locked() {
    CHECK(fg.jobs.empty());
    for (auto& s : fg.sets) CHECK(!s.busy);
    std::unique_lock lock(drain_mu);
    drain_entered = true;
    drain_cv.notify_all();
    drain_cv.wait(lock, [] { return gpu_done; });
}
void drop_size() { CHECK(gpu_done); dropped++; fg.w = fg.h = 0; }
bool lossless_given=false,lossless_tried=false;
uint64_t lossless_sequence=0;
int lossless_dropped=0;
void lossless_drop(){CHECK(gpu_done);lossless_dropped++;lossless_tried=false;lossless_given=false;lossless_sequence=0;}
''' + idle + r'''
int main() {
    // FSR release retires every image exactly once, including all_images' made aliases.
    fsr3fi::g.ready = 1;
    fsr3fi::g.width = fsr3fi::g.height = fsr3fi::g.render_width = fsr3fi::g.render_height = 100;
    int id = 1;
    for (auto* image : fsr3fi::all_images()) image->image = id++;
    fsr3fi::release();
    CHECK(!fsr3fi::g.ready && !fsr3fi::g.width && !fsr3fi::g.render_height);
    CHECK(!fsr3fi::g.retry_in && !fsr3fi::g.retry_wait && !fsr3fi::without_images);
    CHECK(fsr3fi::dead.size() == 5 && fsr3fi::destroyed == 0);
    for (auto* image : fsr3fi::all_images()) CHECK(!image->image);
    fsr3fi::completed = 16; fsr3fi::release();
    CHECK(fsr3fi::dead.size() == 5 && fsr3fi::destroyed == 0);
    fsr3fi::completed = 17; fsr3fi::release(); fsr3fi::release();
    CHECK(fsr3fi::dead.empty() && fsr3fi::destroyed == 5);
    // Recreated images are independently retired; no stale size can bypass recreation.
    fsr3fi::g.ready = 1; fsr3fi::g.internal[0].image = 6;
    fsr3fi::retired = 19; fsr3fi::release();
    CHECK(fsr3fi::dead.size() == 1 && fsr3fi::destroyed == 5);
    fsr3fi::completed = 19;
    fg.w = 1920; fg.h = 1080;
    for (int i = 0; i < 119; i++) framegen_idle(false);
    CHECK(!dropped);
    // The 120th idle check must wait for an already-queued set to leave the display owner.
    fg.jobs.push_back(1); fg.sets[1].busy = true;
    std::thread cleanup([] { framegen_idle(false); });
    {
        std::unique_lock arrival(arrival_mu);
        arrival_cv.wait(arrival, [] { return display_wait_entered; });
        CHECK(!dropped && !drain_entered);
    }
    {
        std::lock_guard lock(fg.mu);
        CHECK(!dropped);
        fg.jobs.clear(); fg.sets[1].busy = false;
        fg.cv.notify_all();
    }
    {
        std::unique_lock lock(drain_mu);
        drain_cv.wait(lock, [] { return drain_entered; });
        CHECK(!dropped);
        gpu_done = true; drain_cv.notify_all();
    }
    cleanup.join();
    CHECK(dropped == 1 && fg.w == 0 && fsr3fi::dead.empty());
    CHECK(fsr3fi::destroyed == 6);
    framegen_idle(false); CHECK(dropped == 1);
    // Even if the row is Off by the check, a newly recorded set restarts the grace period.
    fg.w = 1920; fg.h = 1080;
    framegen_idle(true);
    for (int i = 0; i < 119; i++) framegen_idle(false);
    CHECK(dropped == 1);
    framegen_idle(false); CHECK(dropped == 2);
    // RX_VK_FSR_FG stays true at every multiplier in this fork. Actual FSR use is only 2x.
    on = true; opts.framegen = 2; fsr3fi::wanted = true;
    fsr3fi::g.ready = 1; fsr3fi::g.internal[0].image = 7;
    framegen_idle(true);
    for (int i = 0; i < 120; i++) framegen_idle(true);
    CHECK(fsr3fi::g.ready && fsr3fi::destroyed == 6);
    int releases = 0;
    for (int mode : {1, 3, 4}) {
        opts.framegen = 2;
        fsr3fi::g.ready = 1; fsr3fi::g.internal[0].image = 7 + releases;
        framegen_idle(true);
        opts.framegen = mode;
        for (int i = 0; i < 120; i++) framegen_idle(true);
        CHECK(!fsr3fi::g.ready);
        CHECK(fsr3fi::destroyed == 6 + ++releases);
    }
    CHECK(fsr3fi::destroyed == 9);
    // Auto -> built-in at fixed 2x retires only Lossless, even while every
    // present records fallback frames. Retirement waits for display + GPU.
    fg.w=1920;fg.h=1080;opts.framegen=2;opts.framegen_by=0;
    lossless_tried=true;lossless_given=true;lossless_sequence=77;
    framegen_idle(true); opts.framegen_by=1;
    for(int i=0;i<119;i++)framegen_idle(true);
    CHECK(lossless_dropped==0 && fg.w==1920);
    gpu_done=false;drain_entered=false;display_wait_entered=false;
    fg.jobs.push_back(1);fg.sets[0].busy=true;
    std::thread lossless_cleanup([]{framegen_idle(true);});
    {
        std::unique_lock lock(arrival_mu);
        arrival_cv.wait(lock,[]{return display_wait_entered;});
        CHECK(!lossless_dropped && !drain_entered);
    }
    {
        std::lock_guard lock(fg.mu);fg.jobs.clear();fg.sets[0].busy=false;fg.cv.notify_all();
    }
    {
        std::unique_lock lock(drain_mu);drain_cv.wait(lock,[]{return drain_entered;});
        CHECK(!lossless_dropped);gpu_done=true;drain_cv.notify_all();
    }
    lossless_cleanup.join();
    CHECK(lossless_dropped==1 && !lossless_tried && lossless_sequence==0 && fg.w==1920);
    // Return to auto: first use warms fresh history; use beats a concurrent row change.
    opts.framegen_by=0;lossless_tried=true;lossless_given=true;framegen_idle(true);
    opts.framegen_by=1;
    for(int i=0;i<119;i++)framegen_idle(true);
    CHECK(lossless_dropped==1);
    lossless_given=true;framegen_idle(true);
    for(int i=0;i<119;i++)framegen_idle(true);
    CHECK(lossless_dropped==1);framegen_idle(true);CHECK(lossless_dropped==2);
    if (!failures) puts("PASS: idle images wait for display ownership and GPU retirement; repeated cleanup/recreation safe");
    return failures ? 1 : 0;
}
'''
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d) / 'lifetime.cpp', Path(d) / 'lifetime'
        c.write_text(fixture)
        subprocess.run(['c++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-pthread',
                        '-I'+str(ROOT/'gpu/vk'), str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=10)


if __name__ == '__main__':
    main()
