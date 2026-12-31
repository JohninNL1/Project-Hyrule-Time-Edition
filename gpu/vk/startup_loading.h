// Native startup ownership and CSS geometry, independent of guest rendering/resources.
#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <string>
#include <thread>

namespace mkwvk::loading_ui {
class Loading {
    enum class Phase { Dormant, Loading, Game, Failed };
    std::atomic<Phase> phase_{Phase::Dormant};
    mutable std::mutex mutex_;
    std::string message_;
public:
    void begin() { auto p=Phase::Dormant; phase_.compare_exchange_strong(p,Phase::Loading); }
    bool active() const { return phase_.load(std::memory_order_acquire)==Phase::Loading; }
    bool failed() const { return phase_.load(std::memory_order_acquire)==Phase::Failed; }
    bool visible() const { return active() || failed(); }
    bool presented(bool valid_guest, bool success) {
        if (!valid_guest || !success) return false;
        auto p=Phase::Loading;
        return phase_.compare_exchange_strong(p,Phase::Game);
    }
    void fail(const char* message) {
        std::lock_guard lock(mutex_);
        if (!active()) return;
        message_=message ? message : "Startup failed. Rebuild this package.";
        auto expected=Phase::Loading;
        phase_.compare_exchange_strong(expected,Phase::Failed,std::memory_order_release);
    }
    std::string message() const { std::lock_guard lock(mutex_); return message_; }
};
inline Loading state;
struct Layout {
    float artwork_x,artwork_y,artwork_w,artwork_h;
    float spinner_x,spinner_y,spinner_diameter,gap,arc_start,arc_end;
};
inline Layout layout(float w,float h,float artwork_w,float artwork_h,double seconds) {
    constexpr double pi=3.14159265358979323846;
    const float aw=w*0.25f, ah=artwork_w>0 ? aw*artwork_h/artwork_w : 0;
    const float gap=std::clamp(h*0.035f,24.f,48.f), diameter=std::clamp(w*0.022f,22.f,36.f);
    const float top=(h-ah-gap-diameter)*0.5f;
    const float angle=(float)(std::fmod(std::max(0.,seconds),0.85)/0.85*2*pi-0.75*pi);
    return {(w-aw)*0.5f,top,aw,ah,w*0.5f,top+ah+gap+diameter*0.5f,diameter,gap,angle,angle+(float)(pi*0.5)};
}
// Callback owns serialization of renderer resources. Never stop/join under its locks.
class Pump {
    std::mutex mutex_;
    std::condition_variable wake_;
    bool stopped_=true;
    std::thread thread_;
public:
    ~Pump() { stop(); }
    void start(std::function<bool()> paint) {
        stop();
        { std::lock_guard lock(mutex_); stopped_=false; }
        thread_=std::thread([this,paint=std::move(paint)] {
            std::unique_lock lock(mutex_);
            while (!stopped_) {
                lock.unlock(); const bool again=paint(); lock.lock();
                if (!again) break;
                wake_.wait_for(lock,std::chrono::microseconds(16667),[this]{return stopped_;});
            }
        });
    }
    void stop() {
        { std::lock_guard lock(mutex_); stopped_=true; }
        wake_.notify_all();
        if (thread_.joinable()) thread_.join();
    }
};
} // namespace mkwvk::loading_ui
namespace mkwvk {
bool startup_loading_start();
bool startup_loading_healthy();
void startup_loading_stop();
void startup_loading_error(const char* message);
}
