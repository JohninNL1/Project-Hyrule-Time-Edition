// (after Longshot Oberon's DRS) RX_VK_DRS=1 (off unless asked for): the 3D drawn smaller while the GPU does not keep up with the frame rate, and at the Render
// resolution row's own size again once it does. The rules alone (tests/test_drs.py); vk_replay.cpp measures and asks, 30 presents at a time,
// and vk_menu.cpp resolution_scale hands the size to the game with its next frame, as a step of the row does.
//
// In twelfths of the output, the sizes the row has and the game draws exactly (Oberon: steps of 5 %).
//  - the ceiling is the row: never above it. The row on Auto (the game's own dynamic resolution) or Native (an upscaler that wants the
//    whole size): nothing is done
//  - the floor: three quarters of it, less for a picture of more lines, or RX_VK_DRS_MIN=<percent of the output>
//  - down after 3 windows with the GPU over 92 % of a frame's time and the frame rate missed (2 windows over 115 %: straight to what should
//    fit). A frame rate the CPU holds down keeps its size
//  - up after 8 windows under 72 % where the next size should stay under 86 %, and later each time that turned out wrong
//  - a step makes the game's targets again, about twenty of them: a few tens of ms once, which is what the slow way up is for
#pragma once

#include <algorithm>
#include <atomic>

namespace mkwvk::drs {

constexpr float kMinDraws = 150.0f;   // (fewer: a menu, a movie, a loading screen)
constexpr float kDownShare = 0.92f, kSevereShare = 1.15f, kUpShare = 0.72f, kUpProjected = 0.86f, kBounceShare = 0.05f;
// with the replay on a thread of its own a frame takes the longer of the CPU's and the GPU's time: smaller helps only while the GPU is at
// work nearly all of it
constexpr float kGpuBusy = 0.88f;
constexpr int kDownWindows = 3, kSevereWindows = 2, kUpWindows = 8, kCooldown = 10, kMostCooldown = 40, kBounceDecay = 80;
constexpr int kLeast = 4;   // (4/12, the row's smallest)

/// 35 % of the GPU's time stays, the rest goes with the pixels
inline float projected_ms(float gpu_ms, int from, int to) {
    const float r = from > 0 ? (float)to / (float)from : 1.0f;
    return gpu_ms * (0.35f + 0.65f * r * r);
}
/// The smallest size for a row of `ceiling` twelfths and an output of `lines`. own: RX_VK_DRS_MIN, 0 for none
inline int floor_of(int ceiling, int lines, int own) {
    const int k = own > 0 ? (own * 12 + 99) / 100 : lines <= 1200 ? (ceiling * 3 + 3) / 4 : lines <= 1620 ? (ceiling * 3 + 4) / 5 : (ceiling + 1) / 2;
    return std::clamp(k, kLeast, 12);
}

struct Sample {
    float gpu_ms = 0, draws = 0, fps = 0;
    int target_fps = 60, ceiling = 0, floor = 0;   // (ceiling: 0 for none, see above)
    bool active = false, apart = false;            // (apart: kGpuBusy)
};

struct Controller {
    int now = 0;   // (0: nothing done)
    int last_ceiling = 0, over = 0, severe = 0, under = 0, cooldown = 0, since_up = -1, bounces = 0, bounce_at = 0, calm = 0;
    float least_over_ms = 0;

    /// One window's measurements: the size from here on, 0 for the row's own
    int update(const Sample& s) {
        if (!s.active || s.ceiling <= s.floor) {
            *this = {};
            return 0;
        }
        if (!now || last_ceiling != s.ceiling) *this = {}, now = last_ceiling = s.ceiling;
        now = std::clamp(now, s.floor, s.ceiling);
        if (s.draws < kMinDraws || s.gpu_ms <= 0.01f) {
            over = severe = 0;
            return now;
        }
        if (since_up >= 0) since_up++;
        const float budget = 1000.0f / (float)std::clamp(s.target_fps, 30, 120), share = s.gpu_ms / budget;
        const bool bound = !s.apart || s.gpu_ms * s.fps >= 1000.0f * kGpuBusy;
        if (bound && share >= kDownShare && s.fps < 0.985f * 1000.0f / budget) {
            under = calm = 0;
            least_over_ms = over++ ? std::min(least_over_ms, s.gpu_ms) : s.gpu_ms;
            severe = share >= kSevereShare && s.fps < 0.96f * 1000.0f / budget ? severe + 1 : 0;
            if (now > s.floor && (severe >= kSevereWindows || over >= kDownWindows)) {
                int next = now - 1;
                if (severe >= kSevereWindows)
                    while (next > s.floor && projected_ms(least_over_ms, now, next) > budget * 0.95f) next--;
                if (since_up >= 0 && since_up <= kCooldown) bounces = std::min(bounces + 1, 3), bounce_at = next;   // (that step up was wrong)
                now = next;
                over = severe = 0, since_up = -1;
                cooldown = std::min(kMostCooldown, kCooldown << bounces);
            }
            return now;
        }
        over = severe = 0;
        if (cooldown > 0) {
            cooldown--;
            return now;
        }
        if (bounces > 0 && ++calm >= kBounceDecay) {
            calm = 0;
            if (!--bounces) bounce_at = 0;
        }
        const float margin = now == bounce_at ? (float)bounces * kBounceShare : 0.0f;
        if (now < s.ceiling && share <= kUpShare - margin && projected_ms(s.gpu_ms, now, now + 1) <= budget * (kUpProjected - margin)) {
            if (++under >= kUpWindows) now++, under = 0, since_up = 0;
        } else {
            under = 0;
        }
        return now;
    }
};

/// What vk_replay.cpp's controller decided, for resolution_scale (the game's thread) and the menu's tuning: twelfths, 0 for the row's own
inline std::atomic<int> g_size{0};
// Separate from fixed-mode DRS so a headset switch immediately restores the headset's selected size.
inline std::atomic<int> adaptive_size{6};

} // namespace mkwvk::drs
