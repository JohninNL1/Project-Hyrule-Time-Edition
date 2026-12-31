// Frame interpolation (RX_VK_FRAMEGEN=1; off by default): frames made between the game's, from its last two, shown in
// between by a display thread, so a game at 60 fps is shown at 120 (RX_VK_FRAMEGEN_MULT=3: 180). The WebGPU
// renderer's (gpu/render/rx_framegen.cpp, whose comments explain it), on Vulkan:
//   1. each frame is copied (it may be drawn over next frame) and reduced to quarter-size luma;
//   2. block matching: a vector per 16x16 pixels within +-32 pixels (RX_VK_FRAMEGEN_RADIUS quarter texels, default
//      8), then a 3x3 median of them;
//   3. each in-between frame at time t blends the last frame moved back along t and the new one forward along 1 - t.
// Recorded into the present's own recording, after the game's work; the display thread shows the made frames and
// then the game's, evenly over the game's recent frame time, about one frame behind the game. Loading hitches
// (frames over 100 ms apart) are not interpolated.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <deque>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <cmath>

#include "vk_framegen.h"
#include "vk_temporal.h"
#ifdef __PROSPERO__
#include "vk_fsr1.h"
#include "host_kernel.h"
#include "fsr1_output.h"
#endif
#ifdef HOOKSHOT_LOSSLESS
#include "vk_lossless.h"
#endif
#include "framegen_idle.h"
#include "framegen_rules.h"
#include "upscaler_rows.h"
#include "vk_antilag.h"   // (AMD Anti-Lag 2: which game frame a set shows, antilag_frame / antilag_present_frame)
#include "vk_dlss.h"   // (NVIDIA DLSS Frame Generation through NGX: dlss_fg_frames)
#include "vk_reflex.h"   // (NVIDIA Reflex: which game frame a set shows, reflex_frame / reflex_present_frame)
#include "vk_fsr3_inputs.h"   // (AMD FSR 3.1 frame interpolation's depth and motion)
#include "vk_fsr3fi.h"
#include "vk_menu.h"
#include "vk_present_rect.h"
#ifdef HOOKSHOT_MIHAWKGEN
#include "framegen.h"   // (PS5_MihawkGen's generator, framegen/include: ps5/build.py)
#endif
#include "crt_policy.h"
#include "vk_gprof.h"
#include "vk_texture.h"

#include "vk_builtin_spv.h"   // (RX_VK_SHADER_DIR)
#include "shaders/fg_copy_comp_spv.h"
#include "shaders/fg_flow_comp_spv.h"
#include "shaders/fg_hud_composite_rgba8_comp_spv.h"   // (these three: the HUD kept out of the made frames, hud_scene)
#include "shaders/fg_hud_layer_rgba8_comp_spv.h"
#include "shaders/fg_hudless_comp_spv.h"
#include "shaders/fg_luma_comp_spv.h"
#include "shaders/fg_median_comp_spv.h"
#include "shaders/fg_motion_comp_spv.h"   // (the made frames from the scene's depth and motion, motion_frame)
#include "shaders/fg_scale_comp_spv.h"
#include "shaders/fg_scale_pq_comp_spv.h"   // (fg_scale.comp with FG_SCALE_PQ: an RGB10A2 destination)
#include "shaders/fg_synth_comp_spv.h"
#include "shaders/hdr_encode_comp_spv.h"
#include "shaders/crt_downsample_comp_spv.h"
#include "shaders/crt_lottes_comp_spv.h"
#include "shaders/crt_hyllian_comp_spv.h"
#include "shaders/crt_zfast_comp_spv.h"
#ifndef HYRULE_ENV_H   // (env_on: the switches' one rule)
#include "hyrule_env.h"
#endif
#include "vk_draw.h"   // (extern_guarded_shader_module, descriptors_disturbed)
#include "host_kernel.h"   // (the pipelines from the PC-prepared pack on the console)
#include "vk_work.h"   // (after the others: counts the commands that do GPU work, for full_barrier)

#ifndef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION   // (older Windows SDKs lack it: Windows 10 1803 and later take it)
#define CREATE_WAITABLE_TIMER_HIGH_RESOLUTION 0x00000002
#endif

#ifdef __PROSPERO__
#include <pthread.h>
extern "C" int hos_vi_fps_now(void);             // (host/nn_vi.c: the cap the display pacing runs at now; 0 before the first present)
extern "C" int hos_oot_menu_open(void);          // (host/oot_menu.c: the game's pause or panel menu is up)
extern "C" uint64_t hos_ps5_direct_room(void);   // (host/ps5/win32_ps5.c: the title's free direct memory)
extern "C" int scePthreadGetprio(pthread_t, int*) __attribute__((weak));   // (libkernel)
extern "C" int scePthreadSetprio(pthread_t, int) __attribute__((weak));
#endif

namespace mkwvk {
#ifdef __PROSPERO__
uint64_t ps5_tex_reserve();   // (vk_texture.cpp: what is kept free for the game)
#endif
bool upscaler_sharpened_recently();   // (2026-11-23, vk_temporal.cpp up_sharpen: the 3D sharpened before the HUD)
int display_refresh_mhz();   // (vk_main.cpp: the window's display, mHz; outside the unnamed namespace, where it is defined)
extern std::mutex present_image_mu;
extern std::atomic<uint32_t> present_kind;   // (vk_replay.cpp: the frame log's)
namespace {

constexpr int kMaxMult = 8;   // (up to 8x: players asked; the made frames are allocated for the multiplier chosen only)

struct Img {
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation alloc = nullptr;
    VkImageView view = VK_NULL_HANDLE;
};
struct OutSet {
    Img frame[kMaxMult];
    int made = 0;   // (frame[0..made) are made frames; frame[made] is the game's)
    bool busy = false;
    // (Auto: frame[0..shown) each at its own time, due[k] (steady clock), game[k] the game's own frame; shown < 0: the
    // fixed multipliers' frames, made + 1 of them. A fixed multiplier's set with made frames has its times on the game's
    // own timeline too, by_time (framegen_record, fixed_dues); display_main shows it at them (fixed_on_timeline; under
    // FIFO one a refresh at most, fifo_slot))
    int shown = -1;
    int64_t due[kMaxMult] = {};
    bool game[kMaxMult] = {};
    bool by_time = false;
    // (by_time: the game's frame time it was made at (smoothed), the time since the game frame before (span), the same two
    // on the render thread's hand-overs (hand_span, hand_frame: pace_feeds), and the GPU's delay its times have
    // (fg.late_ns then): for pace_delay on the display thread. lag_ns: how long after the game's thread presented its game
    // frame the render thread handed it over, -1 not known (fixed_clock), for the log; below_cap: at its hand-over because
    // the game ran below its cap, for the log. hand_due_ns: its game frame's time where its hand-over puts it, when its
    // own came before the hand-over, else 0: for FIFO's catch-up, fifo_catch_up)
    int64_t frame_ns = 0, span_ns = 0, hand_span_ns = 0, hand_frame_ns = 0, extra_ns = 0, lag_ns = -1, hand_due_ns = 0;
    bool below_cap = false;
    uint64_t reflex_id = 0;   // (NVIDIA Reflex: the game frame it was made at, 0 none: its game frame is presented with it)
    uint64_t antilag_id = 0;  // (AMD Anti-Lag 2: the same, its game frame's present stage)
};
struct Job {
    OutSet* set;
    int64_t at;
    uint64_t value;   // (the recording that makes its frames)
    int64_t queued;   // (when framegen_queue handed it to the display thread)
};
struct Pipe {
    VkDescriptorSetLayout set = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipe = VK_NULL_HANDLE;
};

struct FixedClock {
    int64_t game = 0, lag = 0, at = 0, frame = 0, wait = 0;
    bool held = false;
};
struct ClockPlace {
    int64_t before = 0, at = 0, lag = -1;
    bool timed = false;
};

struct State {
    bool init = false;
    std::atomic<bool> failed{false};   // also read by Reflex's game-thread eligibility check
    uint32_t w = 0, h = 0;
    Pipe copy, luma, flow, median, synth;
    VkSampler nearest = VK_NULL_HANDLE, linear = VK_NULL_HANDLE;
    Img frames[2], lumas[2], flows[2];
    OutSet sets[3];   // (one shown, one waiting its place on the line, one being made: the pacer never holds the game back)
    int cur = 0, next_set = 0;
    bool have_prev = false;
    int64_t last_at = 0;
    std::mutex mu;
    std::condition_variable cv;
    std::deque<Job> jobs;
    bool thread_started = false;
    OutSet* recorded = nullptr;   // (the set the last framegen_record filled, for framegen_queue)
    int64_t recorded_at = 0;
    int mult = 0;   // (the multiplier the sets' frames were made for)
    int64_t game_ns = 0;     // (Auto: the game's frame time, smoothed: the delay its frames are shown at)
    FixedClock clock;
    std::atomic<int64_t> late_ns{0};
    std::atomic<uint32_t> auto_shown{0}, auto_late{0};   // (Auto's frames presented since the last present, and those over half a refresh past their own: motion_present)
    int64_t slot_next = 0;   // (Auto: the display's next refresh to be given a frame, on the game's timeline)
    framegen_rules::Retry retry;             // (its images refused: the replay's thread, wide_sides_tick)
    std::atomic<bool> resting{false};        // (that wait runs: framegen_on is false meanwhile, on any thread)
} fg;

// Replay owner: set before FSR generate, consumed after this present is queued.
bool fsr_given = false;

// Used only by present_image, whose lock serializes direct and interpolated presents.
struct ScaleState {
    bool init = false, failed = false;
    Pipe pipe;
    Pipe pipe_pq;           // (fg_scale_pq, for the game's own HDR10 picture: framegen_scale's pq; made at its first use)
    bool pq_tried = false;
    VkSampler linear = VK_NULL_HANDLE;
    Img cropped, scaled, small;   // (small: the picture at 1/8, for ultrawide's blurred menu sides)
    uint32_t cropped_w = 0, cropped_h = 0, scaled_w = 0, scaled_h = 0, small_w = 0, small_h = 0;
    bool pq = false;        // (the images above are RGB10A2, for pq, else RGBA8)
    VkImageView output_view = VK_NULL_HANDLE;   // the final scale/CRT image, also read by HDR expansion
} scale;

struct HdrState {   // (hyrule) the HDR10 pass (framegen_hdr)
    bool init = false, failed = false;
    Pipe pipe;
    Img out;
    uint32_t w = 0, h = 0;
} hdr;

int64_t now_ns() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

// (hyrule) Frame generation's Auto (the menu's 1): a frame for each refresh of the display, no more. Each game frame
// is given the display's refreshes that fall between it and the game's frame before (on the game's own timeline, a
// refresh period apart), and each of them a frame made at its place between the two: 45 fps on a 60 Hz display makes one
// frame for every three of the game's (3 of 4 shown are made, at 3/4, 1/2, 1/4), on 120 Hz two or three a frame; at
// 60 fps on 60 Hz none (a refresh near a game frame shows it), and faster than the display a game frame may be given no refresh and is not shown. Shown one
// game frame time later, each at its refresh's time. The sets' frames are made once for the most a game frame may be
// given (the refresh over 30 fps, 2 to 4). An unknown refresh counts as 60 Hz.
int auto_cap() {
    const int hz = (display_refresh_mhz() + 500) / 1000;
    return std::clamp(hz > 0 ? (hz + 29) / 30 : 2, 2, 4);
}
int multiplier() {   // (the Insert menu; 1 Auto (its most); the game's frames alone at 0)
    return opts.framegen == 1 ? auto_cap() : std::clamp(opts.framegen, 1, kMaxMult);
}
/// Auto: the display's refreshes in the game frame's interval (last, now], next the first not given a frame yet (moved
/// past them). Each one's place between the two game frames in t (1: this one) and its time in at; most of them at the
/// most, those past it skipped. A timeline outside the interval (the first frame, a hitch) starts again at now.
int auto_slots(int64_t last, int64_t now, int64_t period, int64_t& next, float* t, int64_t* at, int most) {
    if (now <= last || period <= 0) return 0;
    if (next <= last || next > now + period) next = now;
    int n = 0;
    for (; next <= now; next += period)
        if (n < most) t[n] = (float)(next - last) / (float)(now - last), at[n++] = next;
    // A refresh within a quarter period of the game's frame shows that frame itself: at the game's rate the frames come
    // a little early or late (jitter), and without this nearly every refresh got a made frame at t near 1 and some game
    // frames none (their neighbour two). The timeline is pulled an eighth of the way to the frame, so that a game at the
    // display's rate (or a whole fraction of it) stays on it while the two clocks drift apart, and other rates hardly
    // change how many frames the display is given
    const int64_t snap = period / 4;   // (not "near": windows.h defines it empty)
    if (next - now < snap) {
        n = std::min(n + 1, most);
        t[n - 1] = 1.0f, at[n - 1] = now, next += period + (now - next) / 8;
    } else if (n > 0 && now - (next - period) < snap) {
        t[n - 1] = 1.0f, at[n - 1] = now, next += (now - (next - period)) / 8;
    }
    return n;
}

void fixed_dues(int64_t last, int64_t now, int made, int64_t delay, int64_t* due) {
    for (int k = 0; k <= made; k++) due[k] = last + (now - last) * (k + 1) / (made + 1) + delay;
}

// doc: docs/dev/reference/architecture.md#frame-generations-presents (rule 2: the game's timeline is its presents)
/// (hyrule) Where a fixed multiplier's set is on the game's timeline (fixed_dues): when the game's thread presented its
/// game frame (game_at, vk_replay.cpp present), the render thread's lag after the presents later, smoothed over 16 sets
/// (c.lag); not when the render thread handed it over (now, framegen_record). The hand-over comes after the main thread's
/// signal and the frame's replay: 4.5 ms after the present at the median, its intervals 1.1 to 1.2 ms apart (sd) where the
/// presents' were 0.27 ms (RTX 4090, DLSS Frame Gen 2x at 60 fps, FIFO, 240 Hz VRR), and the screen followed the
/// hand-overs (the game frames' intervals on it against theirs: slope 0.93 to 0.98, r 0.92 to 0.94; against the
/// presents', r 0.24). So the presents give the intervals and the smoothed lag the phase: the set's frames are made after
/// its hand-over, and the GPU's delay (pace_delay) then takes up only how much the lag varies, not the lag itself (placed
/// at the presents, a lag near a game frame, GPU-bound or near 100 fps, held the delay at its most, a game frame, and
/// the frames went out late, as they came). A present not known (0: a present made without its time, which vk_replay.cpp's
/// present gives every one it makes, queued or on the game's thread; not after the last one known, after now or more than
/// 100 ms before it): now, the lag kept, so the next set is on the presents again (now
/// is about where they put it). A hitch (the hand-over over 100 ms after the one before) takes the lag again. The set
/// gets its times (timed) after a place, not after a hitch and at most 100 ms after it (two places far apart on either
/// timeline: nothing to place it between), and only then is the frame time smoothed, as framegen_record's game_ns on the
/// hand-overs. Only while the game runs at its cap: below it its thread waits in its present (wait: from game_at until
/// its job is in vk_replay.cpp's queue, the main thread's signal that the frame's data is written, then the room
/// there), so each present comes its own work after the one before let it go, and sets placed on them took in how both
/// vary (RTX 4090 under a GPU load at 33 to 50 fps: 436 to 599 presents of 600 waited 7 to 21 ms each for the signal;
/// on one scene at about 50 fps the GPU's delay reached a game frame 10.6 times a log window on the presents, against
/// 0.5 at the hand-over, that run first; at the cap 4 to 47 waited for it, 0.1 to 0.2 ms). How long it waited, each
/// taken to 2 ms at most, is smoothed over the known presents (c.wait): over 1 ms the set is at its hand-over (c.held),
/// until it is under 0.5 ms; the lag is then taken again, so the first set on the presents is at its hand-over too. A
/// 30 ms wait once a second (a load) raises it to 0.13 ms.
/// RX_VK_FG_GAME_CLOCK=0 (env_off): now, as before, no wait taken
ClockPlace fixed_clock(FixedClock& c, int64_t game_at, int64_t wait, int64_t now, bool hitch, bool env_off) {
    ClockPlace p{c.at, now, -1, false};
    if (!env_off && game_at > 0 && game_at > c.game && game_at <= now && now - game_at <= 100000000) {
        c.wait += (std::clamp<int64_t>(wait, 0, 2000000) - c.wait) / 16;
        if (c.wait > 1000000) c.held = true;
        else if (c.wait < 500000) c.held = false;
        c.game = game_at;
        if (c.held) {
            c.lag = 0;   // (taken again on the presents: the first set there is at its hand-over)
        } else {
            const int64_t lag = now - game_at;
            c.lag = c.lag && !hitch ? (c.lag * 15 + lag) / 16 : lag;
            p.at = game_at + c.lag;
            p.lag = lag;
        }
    }
    p.timed = p.before && !hitch && p.at > p.before && p.at - p.before <= 100000000;
    if (p.timed) c.frame = c.frame ? (c.frame * 7 + (p.at - p.before)) / 8 : p.at - p.before;
    c.at = p.at;
    return p;
}

// doc: docs/dev/reference/architecture.md#frame-generations-presents (rule 3: not from a long game frame, on either timeline)
/// (hyrule) Whether a fixed multiplier's set feeds the GPU's delay back (pace_delay): not after a long game frame, over
/// 1.5 smoothed ones, on the game's timeline (span, frame: its first frame's time came early by the difference, which is
/// not the GPU's) nor in the render thread's hand-overs (hand_span, hand_frame: a set handed over that late came late by
/// more than the smoothed lag follows, which is not the GPU's either). With RX_VK_FG_GAME_CLOCK=0 the two are the same
bool pace_feeds(int64_t span, int64_t frame, int64_t hand_span, int64_t hand_frame) {
    return span * 2 <= frame * 3 && hand_span * 2 <= hand_frame * 3;
}

/// (hyrule) A fixed multiplier's set's delay before the GPU's (pace_delay): its made frames come from the game frame that
/// came at now, so none of them can be shown before it. Delayed by made / (made + 1) of the game's frame time (frame), the
/// set's first frame is due at now when the game frame came a frame time after the one before (earlier after a longer
/// one), and its game frame that much later, where the next set's first one follows
int64_t pace_lead(int64_t frame, int made) { return made > 0 ? frame * made / (made + 1) : 0; }

// doc: docs/dev/reference/architecture.md#frame-generations-presents (rule 3: the GPU's delay from sets taken as they came)
/// (hyrule) The GPU's delay that a fixed multiplier's sets are shown at past their lead (fg.late_ns), from what the last
/// set needed: its own delay (extra_ns) and how late (negative: early) its first frame could be shown against its time,
/// and a millisecond to spare. The set's frames are done with the game frame's GPU work, so shown at times that did not
/// wait for it, they came past them and went out at once. Up by half of what is missing, down by a sixteenth of what is
/// left over; at most a game frame (the three sets: one shown, the next taken, one being made). A hitch (a need past four
/// game frames) is not the GPU's pace and leaves it as it was
int64_t pace_delay(int64_t extra, int64_t need, int64_t frame) {
    if (frame <= 0 || need > 4 * frame) return extra;
    extra += need > extra ? (need - extra) / 2 : (need - extra) / 16;
    return std::clamp<int64_t>(extra, 0, frame);
}

// doc: docs/dev/reference/architecture.md#frame-generations-presents (rule 2: sets on the game's timeline, any mode)
/// (hyrule) Whether display_main shows a fixed multiplier's set at its times on the game's timeline (by_time): whatever
/// Frame pacing says and whatever the swapchain's mode. Where it does not wait for a refresh (immediate: V-Sync Off;
/// mailbox), shown as they came, a set's frames went out within a millisecond, the made frames hardly on the screen, and
/// DLSS Frame Gen 3x at V-Sync Off looked like the game's own frame rate (RTX 5090, 165 Hz with G-Sync). Under FIFO (V-Sync
/// On, and Auto with DLSS Frame Gen) a VRR display shows each present when it comes, one a refresh at most: shown as they
/// came, a set's frames were a refresh apart and its last one stayed until the next set came (3x at 60 fps on a 240 Hz
/// G-Sync display: 4.2, 4.2 and 8.3 ms), and with Frame pacing On a set that came late went out at once and the frames
/// after it a step apart from there (RTX 5070 Ti: 3x uneven, Auto even). RX_VK_FG_TIMELINE=0 (env_off): never, as before
bool fixed_on_timeline(bool by_time, bool env_off) { return by_time && !env_off; }

/// (hyrule) Under FIFO, when a frame of a set on the game's timeline is presented: at its due time, but not sooner than a
/// refresh (refresh; 0: not known) after the time the frame before was given (slot; 0: none yet). The screen shows one a
/// refresh at most, and frames presented sooner (the game's rate times the multiplier at or past the display's; a set's
/// frames due together after it came late) waited in the swapchain, the next set's copies waiting for its images. The
/// times a refresh apart from the last one given, as Auto's slots, not from when the thread presented it: a wake up to a
/// millisecond late is not added to every frame (display_main makes a present later than that the next one's slot). A
/// slot past by more than half a refresh (the thread held up) gives now: the frame goes at once, as display_main does with
/// any time already past
int64_t fifo_slot(int64_t due, int64_t slot, int64_t refresh, int64_t now) {
    if (slot <= 0 || refresh <= 0) return due;
    const int64_t next = slot + refresh;
    return std::max(due, next < now - refresh / 2 ? now : next);
}

/// (hyrule) The set's frame shown k-th (0-based) when `shown` of its `frames` are shown: the frames at the even steps
/// k + 1 of shown across the set, rounded, so the frames left out are spread over it and the picture moves in even steps
/// (6x with 3 shown: the 2nd, 4th and 6th; left out at the front the picture moved 4/6, 1/6 and 1/6 of a game frame). The
/// last is always the set's last frame, the game's; all shown: frame k
int fifo_pick(int frames, int shown, int k) {
    return ((k + 1) * frames * 2 + shown) / (2 * shown) - 1;
}

/// (hyrule) The time RX_VK_FG_GAME_CLOCK=0's hand-over gives a fixed set's game frame, for a set on the game's presents
/// (fixed_clock) whose game frame is due (game_due) before the hand-over (now): its due time and how far its place is
/// behind the hand-over. 0 otherwise: a game frame due after the hand-over has its own time to be held to, and at the
/// hand-over itself it is due a lead and the GPU's delay later, never before. fifo_catch_up holds the game frame to the
/// later of its own time and this one
int64_t fixed_hand_due(int64_t game_due, int64_t place_at, int64_t now) {
    return game_due < now ? game_due + (now - place_at) : 0;
}

// doc: docs/dev/reference/architecture.md#frame-generations-presents (rule 6: under FIFO the made frames do not queue)
/// (hyrule) FIFO's catch-up (display_main's take): how many made frames a fixed multiplier's set on the game's timeline
/// leaves out, spread over it (fifo_pick). The frames shown go a refresh apart at the least (fifo_slot), the first a
/// refresh after each of the set before's frames still to show (left, the first of them at slot; 0: all shown, slot the
/// last one's): the most kept so that the set's game frame, its last (due[made]), is shown no more than a refresh after
/// its own time. None while the game's frames times the multiplier stay under the refresh; past it as many as the
/// refresh has no room for (3x at 60 game frames a second on 165 Hz: one every few sets), unless something holds the
/// game back (RX_VK_FG_FIFO_CAP: vk_reflex.cpp fifo_min_interval_us). At most made - 1: a made frame and the game's
/// stay, as one frame alone is not presented ahead and would leave the timeline (present_ahead_wanted); so 2x (one made
/// frame) keeps it. No slot or refresh yet: 0. Without it the frames queue: 6x at 165 Hz held the game to 27.5 frames a
/// second and showed each game frame 138 ms after its hand-over. The game frame's time is hand_due where that is later
/// (0: none): a set on the game's presents (fixed_clock) whose game frame was due before the render thread handed it
/// over (its lag past the smoothed one by more than the set's lead and the GPU's delay) is held to where its hand-over
/// puts it (framegen_record; RX_VK_FG_GAME_CLOCK=0's time). Its frames cannot be shown sooner whatever the refresh, and
/// from a time already past no frames a refresh apart fit: all its made frames but one were left out and the game
/// frame went late anyway (3x and 4x on 240 Hz, a present held 50 ms in the replay, hold_ms)
int fifo_catch_up(int made, const int64_t* due, int64_t slot, int left, int64_t refresh, int64_t now, int64_t hand_due) {
    if (made < 2 || slot <= 0 || refresh <= 0) return 0;
    const int64_t own = std::max(due[made], hand_due);
    int64_t next = slot + std::max(left, 1) * refresh;
    if (next < now - refresh / 2) next = now;   // (as fifo_slot: a line fallen behind starts again from now)
    for (int shown = made + 1; shown > 2; shown--) {
        // (the frames picked, each at its slot as fifo_slot gives them: the first at next or its own time)
        int64_t at = std::max(due[fifo_pick(made + 1, shown, 0)], next);
        for (int k = 1; k < shown; k++) at = std::max(due[fifo_pick(made + 1, shown, k)], at + refresh);
        if (at - own <= refresh) return made + 1 - shown;
    }
    return made - 1;
}

void drop_pipe(Pipe& p) {
    if (p.pipe) vkDestroyPipeline(dev.device, p.pipe, nullptr);
    if (p.layout) vkDestroyPipelineLayout(dev.device, p.layout, nullptr);
    if (p.set) vkDestroyDescriptorSetLayout(dev.device, p.set, nullptr);
    p = {};
}

/// A compute pipeline over bindings of these types (push descriptors), push constants of push bytes. On the console from the
/// PC-prepared pack (host_kernel.h); prepared_only: from it or not at all
bool make_pipe(Pipe& p, const uint32_t* code, size_t bytes, std::initializer_list<VkDescriptorType> types, uint32_t push,
               const VkSpecializationInfo* spec = nullptr, bool prepared_only = false) {
    Pipe made;
    const auto undo = [&] { drop_pipe(made); return false; };
    std::vector<VkDescriptorSetLayoutBinding> b;
    for (VkDescriptorType t : types) b.push_back({(uint32_t)b.size(), t, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr});
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    li.bindingCount = (uint32_t)b.size();
    li.pBindings = b.data();
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &made.set) != VK_SUCCESS) return false;
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, std::max(push, 4u)};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = 1;
    pi.pSetLayouts = &made.set;
    pi.pushConstantRangeCount = push ? 1 : 0;
    pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &made.layout) != VK_SUCCESS) {
        made.layout = VK_NULL_HANDLE;
        return undo();
    }
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = bytes;
    mi.pCode = code;
    VkShaderModule m = VK_NULL_HANDLE;
    VkResult r;
    {
        IntelDriverGate gate;
        if (extern_guarded_shader_module(&mi, &m) != VK_SUCCESS) return undo();
        VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        ci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
        ci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
        ci.stage.module = m;
        ci.stage.pName = "main";
        ci.stage.pSpecializationInfo = spec;
        ci.layout = made.layout;
        r = host_kernel(&ci, &made.pipe, prepared_only);
    }
    vkDestroyShaderModule(dev.device, m, nullptr);
    if (r != VK_SUCCESS) return undo();
    p = made;
    return true;
}

// The optional interpolation is disabled after setup fails: retain none of its unused setup objects.
void drop_setup() {
    for (Pipe* p : {&fg.copy, &fg.luma, &fg.flow, &fg.median, &fg.synth}) drop_pipe(*p);
    if (fg.nearest) vkDestroySampler(dev.device, fg.nearest, nullptr);
    if (fg.linear) vkDestroySampler(dev.device, fg.linear, nullptr);
    fg.nearest = fg.linear = VK_NULL_HANDLE;
}

constexpr int kRadius = 8;
/// The renderer's own interpolation's five (radius: the block matching's, in quarter texels)
bool make_interpolation(int radius) {
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    const VkSpecializationMapEntry me{0, 0, 4};
    const VkSpecializationInfo spec{1, &me, 4, &radius};
    return make_pipe(fg.copy, BUILTIN_SPV_ARGS(FG_COPY_COMP_SPV), {S, I}, 16) &&
           make_pipe(fg.luma, BUILTIN_SPV_ARGS(FG_LUMA_COMP_SPV), {S, I}, 0) &&
           make_pipe(fg.flow, BUILTIN_SPV_ARGS(FG_FLOW_COMP_SPV), {S, S, I}, 0, &spec) &&
           make_pipe(fg.median, BUILTIN_SPV_ARGS(FG_MEDIAN_COMP_SPV), {S, I}, 0) &&
           make_pipe(fg.synth, BUILTIN_SPV_ARGS(FG_SYNTH_COMP_SPV), {S, S, S, I}, 4);
}

bool init() {
    if (fg.init) return !fg.failed;
    fg.init = true;
    fg.failed = true;
    const auto undo = [] { drop_setup(); return false; };
    if (!dev.push_descriptor || !vkCmdPushDescriptorSetKHR) return false;
    const int radius = getenv("RX_VK_FRAMEGEN_RADIUS") ? std::clamp(atoi(getenv("RX_VK_FRAMEGEN_RADIUS")), 1, 16) : kRadius;
    if (!make_interpolation(radius)) return undo();
    VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    si.maxLod = 0.25f;
    if (vkCreateSampler(dev.device, &si, nullptr, &fg.nearest) != VK_SUCCESS) {
        fg.nearest = VK_NULL_HANDLE;
        return undo();
    }
    si.magFilter = si.minFilter = VK_FILTER_LINEAR;
    if (vkCreateSampler(dev.device, &si, nullptr, &fg.linear) != VK_SUCCESS) {
        fg.linear = VK_NULL_HANDLE;
        return undo();
    }
    fg.failed = false;
    if (opts.framegen == 1)
        logf("vk: frame interpolation ready: Auto, a frame for each of the display's refreshes (%d Hz; up to %d a game frame)",
             (display_refresh_mhz() + 500) / 1000, multiplier());
    else
        logf("vk: frame interpolation ready: %dx the game's frames (made from its last two, shown evenly)", multiplier());
    return true;
}

bool init_scale() {
    if (scale.init) return !scale.failed;
    scale.init = scale.failed = true;
    if (!dev.push_descriptor || !vkCmdPushDescriptorSetKHR) return false;
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    if (make_pipe(scale.pipe, BUILTIN_SPV_ARGS(FG_SCALE_COMP_SPV), {S, I, S}, 20)) {
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
        si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        si.maxLod = 0.25f;
        si.magFilter = si.minFilter = VK_FILTER_LINEAR;
        if (vkCreateSampler(dev.device, &si, nullptr, &scale.linear) == VK_SUCCESS) {
            scale.failed = false;
            return true;
        }
        scale.linear = VK_NULL_HANDLE;
    }
    drop_pipe(scale.pipe);
    return false;
}
bool make_scale_pq() {   // (framegen_scale's pq)
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    return make_pipe(scale.pipe_pq, BUILTIN_SPV_ARGS(FG_SCALE_PQ_COMP_SPV), {S, I, S}, 20);
}
bool make_hdr_encode() {   // (framegen_hdr)
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    return make_pipe(hdr.pipe, BUILTIN_SPV_ARGS(HDR_ENCODE_COMP_SPV), {S, I}, 48);
}

bool make_img(Img& i, uint32_t w, uint32_t h, VkFormat f, VkImageUsageFlags usage) {
    Img made;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = f;
    ci.extent = {w, h, 1};
    ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = usage;
    if (!create_image(ci, made.image, made.alloc)) return false;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vi.image = made.image;
    vi.viewType = VK_IMAGE_VIEW_TYPE_2D;
    vi.format = f;
    vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    if (vkCreateImageView(dev.device, &vi, nullptr, &made.view) != VK_SUCCESS) {
        destroy_image(made.image, made.alloc);
        return false;
    }
    i = made;
    return true;
}
void drop_img(Img& i) {
    if (i.view) vkDestroyImageView(dev.device, i.view, nullptr);
    if (i.image) destroy_image(i.image, i.alloc);
    i = {};
}

void to_general(VkCommandBuffer cmd, VkImage image) {
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image;
    b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1;
    d.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}

#ifdef HOOKSHOT_MIHAWKGEN
// (PS5_Hookshot) PS5_MihawkGen's trained network makes the frames between two of the game's, from their colour alone, at any
// place between them (as PS5_RetroArch's tooling/framegen drives it): in place of the block matching below and of FSR 3.1's
// midpoint. The generator keeps a descriptor set for each slot, and a slot is free again only once the recording that used it
// has run: a slot for each made frame of each of the three sets, whose frames are shown before the set is filled again. It has
// 8 slots, so two made frames a set (2x and 3x); more than that stays with the block matching.
// RX_VK_MIHAWKGEN=0: off. RX_VK_MIHAWKGEN_NET=<file>: the network (default framegen/network.fgw beside the game).
constexpr int kNeuralASet = 2;
struct Neural {
    fg_context* ctx = nullptr;
    bool tried = false;
    std::vector<uint8_t> weights;
} neural;

void neural_drop() {   // (with drop_size: the device is idle)
    if (neural.ctx) fg_context_destroy(neural.ctx);
    neural.ctx = nullptr;
    neural.tried = false;
}

bool neural_ready() {   // (after ensure_size: the context is made for the frames' size)
    if (neural.tried) return neural.ctx != nullptr;
    neural.tried = true;
    if (const char* e = getenv("RX_VK_MIHAWKGEN"); e && e[0] == '0') return false;
    const char* path = getenv("RX_VK_MIHAWKGEN_NET");
#ifdef __PROSPERO__
    if (!path) path = "/app0/framegen/network.fgw";
#else
    if (!path) path = "framegen/network.fgw";
#endif
    if (neural.weights.empty())
        if (FILE* f = fopen(path, "rb")) {
            uint8_t part[65536];
            for (size_t n; (n = fread(part, 1, sizeof part, f)) > 0;) neural.weights.insert(neural.weights.end(), part, part + n);
            fclose(f);
        }
    char error[256] = "no network file";
    const fg_create_info info{dev.device, dev.physical, fg.w, fg.h, 3 * kNeuralASet, VK_FORMAT_R8G8B8A8_UNORM, 0, 0};
    if (neural.weights.empty() || fg_context_create(&info, &neural.ctx, error, sizeof error) != VK_SUCCESS ||
        fg_context_load_network(neural.ctx, neural.weights.data(), neural.weights.size(), error, sizeof error) != VK_SUCCESS) {
        logf("vk: MihawkGen: %s (%s): the renderer's own interpolation makes the frames", error, path);
        if (neural.ctx) fg_context_destroy(neural.ctx);
        neural.ctx = nullptr;
        return false;
    }
    logf("vk: MihawkGen: its network makes the frames between the game's (%ux%u, %zu bytes of weights)", fg.w, fg.h,
         neural.weights.size());
    return true;
}

void neural_layout(VkCommandBuffer cmd, VkImage image, VkImageLayout from, VkImageLayout to) {
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.srcAccessMask = b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = from;
    b.newLayout = to;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image;
    b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1;
    d.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}

/// The n frames at t[k] between fg.frames[prev] and fg.frames[cur] into out[k] (set: which of fg.sets they are for); false
/// when the network does not make them (off, no network, more than a set's slots), and nothing is recorded
bool neural_frames(VkCommandBuffer cmd, int set, int prev, int cur, int n, const float* t, const VkImageView* out) {
    if (n < 1 || n > kNeuralASet || !neural_ready()) return false;
    // (the generator reads its inputs as sampled images in the read-only layout and writes the output in GENERAL: framegen.h)
    for (int i : {prev, cur})
        neural_layout(cmd, fg.frames[i].image, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
    for (int k = 0; k < n; k++) {
        const VkImageView a = fg.frames[prev].view, b = fg.frames[cur].view;
        const fg_frame_pair pair{a, b, a, b, b, t[k]};   // (the network reads the two colours only)
        fg_record_generate(neural.ctx, cmd, (uint32_t)(set * kNeuralASet + k), FG_METHOD_NEURAL, &pair, out[k]);
    }
    note_work();   // (the generator's dispatches are not counted: the barriers after them are not left out)
    for (int i : {prev, cur})
        neural_layout(cmd, fg.frames[i].image, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, VK_IMAGE_LAYOUT_GENERAL);
    static uint64_t made = 0, calls = 0;
    made += (uint64_t)n;
    if (++calls % 600 == 0) logf("vk: MihawkGen: %llu frames made in the last 600 presents", (unsigned long long)made), made = 0;
    return true;
}
#endif

#ifdef HOOKSHOT_LOSSLESS
bool lossless_tried = false, lossless_given = false;
uint64_t lossless_sequence = 0;
void lossless_drop() {
    lossless::shutdown();
    lossless_tried = lossless_given = false;
    lossless_sequence = 0;
}
bool lossless_ready(uint32_t w, uint32_t h) {
    if (lossless::ready()) return true;
    if (lossless_tried) return false;
    lossless_tried = true;
    return lossless::init(dev.instance, dev.physical, dev.device, w, h,
                          vkx::instance_proc_addr(), vkGetDeviceProcAddr, 3);
}
/// source: the frame it is given (null: the game's as presented), of the same size and format
int lossless_frame(VkCommandBuffer cmd, OutSet& set, int cur, uint32_t w, uint32_t h, bool reset, VkImage source = 0) {
    if (!lossless_ready(w, h)) return 0;
    lossless_given = true;
    full_barrier(cmd);
    lossless::prepare(cmd);
    const VkImageCopy copy{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                           {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {w, h, 1}};
    vkCmdCopyImage(cmd, source ? source : fg.frames[cur].image, VK_IMAGE_LAYOUT_GENERAL,
                   lossless::frame_image(), VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
    const bool made = lossless::record(cmd, reset, (uint32_t)(&set - fg.sets));
    lossless::advance();
    note_work();
    if (!made) return 0;
    vkCmdCopyImage(cmd, lossless::output_image(), VK_IMAGE_LAYOUT_GENERAL,
                   set.frame[0].image, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
    return 1;
}
#endif

// Only after the display jobs and device have drained (ensure_size), or before any frame used these images.
void drop_size() {
#ifdef HOOKSHOT_LOSSLESS
    lossless_drop();
#endif
#ifdef HOOKSHOT_MIHAWKGEN
    neural_drop();
#endif
    for (int i = 0; i < 2; i++) {
        drop_img(fg.frames[i]), drop_img(fg.lumas[i]), drop_img(fg.flows[i]);
    }
    for (OutSet& set : fg.sets)
        for (Img& t : set.frame) drop_img(t);
    fg.w = fg.h = 0;
    fg.mult = 0;
    fg.have_prev = false;
    fg.recorded = nullptr;
}

bool ensure_size(VkCommandBuffer cmd, uint32_t w, uint32_t h) {
    if (fg.w == w && fg.h == h && fg.mult == multiplier()) return true;
    {   // (the display thread is done with the old sets first)
        std::unique_lock lk(fg.mu);
        fg.cv.wait(lk, [] { return fg.jobs.empty() && !fg.sets[0].busy && !fg.sets[1].busy && !fg.sets[2].busy; });
    }
    {
        std::lock_guard qk(dev.present_mu);   // (every queue idle: the present queue's too, device_wait_idle_locked)
        device_wait_idle_locked();
    }
    drop_size();
    const uint32_t qw = (w + 3) / 4, qh = (h + 3) / 4, cw = (qw + 3) / 4, ch = (qh + 3) / 4;
    const VkImageUsageFlags rw = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    bool ok = true;
    for (int i = 0; i < 2; i++) {
        ok = ok && make_img(fg.frames[i], w, h, VK_FORMAT_R8G8B8A8_UNORM, rw | VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
        ok = ok && make_img(fg.lumas[i], qw, qh, VK_FORMAT_R16_SFLOAT, rw);
        ok = ok && make_img(fg.flows[i], cw, ch, VK_FORMAT_R16G16B16A16_SFLOAT, rw);
    }
    const int mult = multiplier();
    for (OutSet& set : fg.sets)
        for (int k = 0; k < mult; k++)
            ok = ok && make_img(set.frame[k], w, h, VK_FORMAT_R8G8B8A8_UNORM,
                                rw | VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
    if (!ok) {   // (off for a while, not for the run: framegen_rules.h Retry)
        // Older submissions were drained above; ensure_size precedes every pass recorded by framegen_record.
        drop_size();
        fg.retry.refused();
        fg.resting.store(true, std::memory_order_relaxed);
        logf("vk: frame interpolation: its images (%ux%u) were not made: off, asked for again after %u presents", w, h, fg.retry.in);
        return false;
    }
    fg.retry = {};
    fg.w = w, fg.h = h, fg.mult = mult;
    for (int i = 0; i < 2; i++) {
        to_general(cmd, fg.frames[i].image), to_general(cmd, fg.lumas[i].image), to_general(cmd, fg.flows[i].image);
    }
    for (OutSet& set : fg.sets)
        for (Img& t : set.frame)
            if (t.image) to_general(cmd, t.image);   // (only the multiplier's frames are made: a barrier on no image crashed the driver)
    fg.have_prev = false;
    return true;
}

/// One pass without a barrier after it: pipe over w x h in 8x8 groups, the bindings in order (a sampler when one is given: a
/// sampled image), at most twelve
void dispatch(VkCommandBuffer cmd, const Pipe& p, std::initializer_list<std::pair<VkImageView, VkSampler>> bindings,
              uint32_t w, uint32_t h, const void* push, uint32_t push_bytes) {
    VkDescriptorImageInfo ii[12];
    VkWriteDescriptorSet ws[12];
    uint32_t n = 0;
    for (const auto& [view, sampler] : bindings) {
        ii[n] = {sampler, view, VK_IMAGE_LAYOUT_GENERAL};
        ws[n] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        ws[n].dstBinding = n;
        ws[n].descriptorCount = 1;
        ws[n].descriptorType = sampler ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        ws[n].pImageInfo = &ii[n];
        n++;
    }
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.pipe);
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.layout, 0, n, ws);
    if (push_bytes) vkCmdPushConstants(cmd, p.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, push_bytes, push);
    descriptors_disturbed();   // (Longshot #2949: RX_VK_SHOT_MADE records into the game's own recording, whose draws keep what they bound last)
    vkCmdDispatch(cmd, (w + 7) / 8, (h + 7) / 8, 1);
}

/// One pass and a barrier for whatever comes after it
void pass(VkCommandBuffer cmd, const Pipe& p, std::initializer_list<std::pair<VkImageView, VkSampler>> bindings,
          uint32_t w, uint32_t h, const void* push = nullptr, uint32_t push_bytes = 0) {
    dispatch(cmd, p, bindings, w, h, push, push_bytes);
    full_barrier(cmd);
}

/// One pass of a made frame, read by the next compute pass or copy alone (after Longshot Oberon's FSR3_PERF1): a full barrier also
/// flushes the graphics' colour and depth caches, each time. RX_VK_FG_FAST_BARRIER=0: a full one, as before
void made_pass(VkCommandBuffer cmd, const Pipe& p, std::initializer_list<std::pair<VkImageView, VkSampler>> bindings,
               uint32_t w, uint32_t h, const void* push = nullptr, uint32_t push_bytes = 0) {
    static const bool fast = !getenv("RX_VK_FG_FAST_BARRIER") || atoi(getenv("RX_VK_FG_FAST_BARRIER")) != 0;
    dispatch(cmd, p, bindings, w, h, push, push_bytes);
    if (!fast) return full_barrier(cmd);
    VkMemoryBarrier2 b{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
    b.srcStageMask = VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT;
    b.srcAccessMask = VK_ACCESS_2_SHADER_WRITE_BIT;
    b.dstStageMask = VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_2_TRANSFER_BIT;
    b.dstAccessMask = VK_ACCESS_2_SHADER_READ_BIT | VK_ACCESS_2_SHADER_WRITE_BIT | VK_ACCESS_2_TRANSFER_READ_BIT;
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.memoryBarrierCount = 1;
    d.pMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}

/// (after Longshot Oberon's FSR3_MEM1) Room for frame generation's images beside the game's: on the console what vk_texture.cpp
/// keeps free for the game and 128 MB over it (FSR 3.1's own are about 70 MB at 1080p, the HUD's 75)
bool made_frames_room() {
#ifdef __PROSPERO__
    return hos_ps5_direct_room() >= ps5_tex_reserve() + (128ull << 20);
#else
    return true;
#endif
}

// (after Longshot Oberon's HUD1, its port of upstream's #1464, #1487, #1538, #1565 and #1755) The HUD kept out of the made frames.
// The game draws its HUD (hearts, minimap, prompts) into the same picture as the scene, after its gameplay upscale. The
// picture is copied just after the upscale wrote it (framegen_hud_before, vk_draw.cpp) and again as presented: where the two
// differ is the HUD. The frame given to FSR 3.1 or Lossless Scaling is then the scene alone (hud.scenes, fg_hudless.comp), and
// this frame's HUD goes over the made frame after, by how see-through each of its pixels is (fg_hud_layer.comp learns it
// from frame to frame: presented = B + T * scene; fg_hud_composite.comp lays B + T * the made scene). Where T is not known (a
// count that changed, a prompt that came) the presented pixel. A present without the copy (a menu, a movie, Native HDR): the frame
// as presented, as before. Oberon's tracking of moving pieces (a speech bubble steps with the game's frames) and its fit of
// full-screen fades are left out. RX_VK_FG_HUD=0: off. Nothing is made or copied unless framegen_hud_wanted().
struct HudState {
    std::mutex mu;   // (framegen_hud_before runs on the replay's workers)
    bool tried = false, failed = false, told = false;
    Pipe hudless, fit_pipe, over;
    // (the picture after the upscale and as presented: this frame's at k, the frame before's at k ^ 1, for the layer's fit)
    Img before[2], after[2];
    int k = 0;
    bool prev = false;       // (the pair at k ^ 1 is of these images' size, format and corner)
    Img fit, layer;          // (the layer's fit, kept from frame to frame; B and T: the crop's size)
    Img scenes[2];           // (the frames without their HUD, one for each of fg.frames)
    Img none;                // (zeros, for the composite's bindings that belong to the parts left out)
    bool scene_ok[2] = {};   // (framegen_record's alone)
    VkFormat format = VK_FORMAT_UNDEFINED;
    uint32_t pw = 0, ph = 0, sw = 0, sh = 0;
    int x0 = 0, y0 = 0;
    VkImage picture = VK_NULL_HANDLE;   // (the picture copied)
    const Texture* tex = nullptr;       // (its texture at gpu: read only while texture_alive finds it still there)
    uint64_t gpu = 0;
    uint32_t age = 2;        // (presents since the copy: over 1 it is an earlier frame's)
    uint32_t off = 0;        // (presents in a row that did not want it: framegen_idle.h)
    framegen_rules::Retry retry;   // (its images refused)
    struct Dead { uint64_t frame, value; Img img; };
    std::vector<Dead> dead;
} hud;
std::atomic<bool> hud_live{false};   // (there are images, or some waiting for the GPU to be done with them)

void hud_retire(Img& i) {   // (never destroyed at once: a worker may have recorded a copy into it for this very frame)
    if (i.image) hud.dead.push_back({texture_frame_no(), vk_retirement_value(), i});
    i = {};
}
void hud_free_dead() {
    if (hud.dead.empty()) return;
    const uint64_t now = texture_frame_no(), done = vk_timeline_completed();
    for (size_t i = 0; i < hud.dead.size();) {
        if (now - hud.dead[i].frame > 4 && hud.dead[i].value && done >= hud.dead[i].value) {
            drop_img(hud.dead[i].img);
            hud.dead[i] = hud.dead.back();
            hud.dead.pop_back();
        } else {
            i++;
        }
    }
}
bool hud_image(VkCommandBuffer cmd, Img& i, uint32_t w, uint32_t h, VkFormat f, VkImageUsageFlags usage) {
    if (i.image) return true;
    if (!make_img(i, w, h, f, usage)) return false;
    hud_live.store(true, std::memory_order_relaxed);
    to_general(cmd, i.image);
    return true;
}
/// Its three pipelines, once; on the console only from the PC-prepared pack
bool hud_pipes() {
    if (hud.tried) return !hud.failed;
    hud.tried = true;
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    if (make_pipe(hud.hudless, BUILTIN_SPV_ARGS(FG_HUDLESS_COMP_SPV), {S, S, S, I, S}, 20, nullptr, true) &&
        make_pipe(hud.fit_pipe, BUILTIN_SPV_ARGS(FG_HUD_LAYER_RGBA8_COMP_SPV), {S, S, S, S, I, I}, 20, nullptr, true) &&
        make_pipe(hud.over, BUILTIN_SPV_ARGS(FG_HUD_COMPOSITE_RGBA8_COMP_SPV), {I, S, S, S, I, I, S, S, I}, 20, nullptr, true))
        return true;
    drop_pipe(hud.hudless), drop_pipe(hud.fit_pipe), drop_pipe(hud.over);
    hud.failed = true;
    logf("vk: frame interpolation: the HUD's passes were not made (or are not in this package): the frames as presented, HUD and all");
    return false;
}
/// Room for more of its images: false is asked again at the next frame
bool hud_room() {
    if (made_frames_room()) return true;
    static uint64_t deferred = 0;
    if (deferred++ % 600 == 0) logf("vk: frame interpolation: the HUD's images wait for free memory: the frames as presented");
    return false;
}
/// All its images let go, once the GPU is done with them (hud_free_dead)
void hud_let_go() {
    for (Img* i : {&hud.before[0], &hud.before[1], &hud.after[0], &hud.after[1], &hud.fit, &hud.layer, &hud.scenes[0], &hud.scenes[1], &hud.none})
        hud_retire(*i);
    hud.scene_ok[0] = hud.scene_ok[1] = hud.prev = false;
    hud.format = VK_FORMAT_UNDEFINED;
    hud.pw = hud.ph = hud.sw = hud.sh = 0;
}
/// An image refused: the others let go, the memory may be what the game is short of, and all asked for again after a wait
bool hud_give_up(const char* what, uint32_t w, uint32_t h) {
    hud_let_go();
    hud.picture = VK_NULL_HANDLE;
    hud.retry.refused();
    hud_live.store(true, std::memory_order_relaxed);   // (hud_tick counts the wait)
    logf("vk: frame interpolation: %s (%ux%u) not made: the frames as presented, HUD and all, for %u presents", what, w, h, hud.retry.in);
    return false;
}

/// The gameplay upscale wrote picture: its copy, before the game draws its HUD over it
void hud_before(VkCommandBuffer cmd, Texture* picture, uint32_t level) {
    if (level || !picture->image || picture->samples != VK_SAMPLE_COUNT_1_BIT || picture->type != VK_IMAGE_TYPE_2D ||
        (picture->format != VK_FORMAT_B10G11R11_UFLOAT_PACK32 && picture->format != VK_FORMAT_R16G16B16A16_SFLOAT))
        return;
    std::lock_guard lk(hud.mu);
    if (hud.failed || hud.retry.in || !hud_pipes()) return;
    if (hud.format != picture->format || hud.pw != picture->width || hud.ph != picture->height) {
        for (int i = 0; i < 2; i++) hud_retire(hud.before[i]), hud_retire(hud.after[i]);
        hud.format = picture->format, hud.pw = picture->width, hud.ph = picture->height, hud.prev = false;
    }
    Img& before = hud.before[hud.k];
    if (!before.image && !hud_room()) return;
    if (!hud_image(cmd, before, hud.pw, hud.ph, hud.format, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT)) {
        hud_give_up("the copy of the picture before its HUD", picture->width, picture->height);
        return;
    }
    full_barrier(cmd);   // (the upscale's writes; and an earlier present's passes, which read this copy)
    const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                        {hud.pw, hud.ph, 1}};
    vkCmdCopyImage(cmd, picture->image, VK_IMAGE_LAYOUT_GENERAL, before.image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
    full_barrier(cmd);   // (before the game draws its HUD into the picture)
    hud.picture = picture->image, hud.tex = picture, hud.gpu = picture->gpu;
    hud.age = 0;
}

/// This present's frame without its HUD into hud.scenes[cur] (from fg.frames[cur], cropped at x0, y0 of the sw x sh picture), and its
/// HUD's layer into hud.layer: true when both are there, else the frame as presented
bool hud_scene(VkCommandBuffer cmd, int cur, uint32_t sw, uint32_t sh, int x0, int y0, uint32_t w, uint32_t h, bool pq) {
    std::lock_guard lk(hud.mu);
    const bool fresh = hud.age <= 1;
    hud.age = 2;
    // (pq: the game's native HDR picture: the HUD's colours there are not the frame's encoding)
    if (!fresh || pq || hud.failed || !hud.picture || !texture_alive(hud.gpu, hud.tex, hud.picture)) return hud.prev = false;
    // (the upscale's picture is the size of the window's texture, or of the part of it that is presented, or holds that part)
    const bool full = hud.pw == sw && hud.ph == sh, cropped = !full && hud.pw == w && hud.ph == h;
    const bool holds = x0 >= 0 && y0 >= 0 && (uint64_t)x0 + w <= hud.pw && (uint64_t)y0 + h <= hud.ph;
    if (!full && !cropped && !holds) {
        static uint64_t other = 0;
        if (other++ % 600 == 0)
            logf("vk: frame interpolation: the upscale's picture (%ux%u) is not the presented one (%ux%u, its part at %d,%d %ux%u): "
                 "the HUD stays in the made frames", hud.pw, hud.ph, sw, sh, x0, y0, w, h);
        return hud.prev = false;
    }
    if (cropped) x0 = y0 = 0;
    if (hud.sw != w || hud.sh != h) {
        for (int i = 0; i < 2; i++) hud_retire(hud.scenes[i]), hud.scene_ok[i] = false;
        hud_retire(hud.fit), hud_retire(hud.layer);
        hud.sw = w, hud.sh = h, hud.prev = false;
    }
    if (hud.x0 != x0 || hud.y0 != y0) hud.x0 = x0, hud.y0 = y0, hud.prev = false;
    const int k = hud.k;
    if (!(hud.after[k].image && hud.scenes[0].image && hud.scenes[1].image && hud.fit.image && hud.layer.image && hud.none.image) && !hud_room())
        return hud.prev = false;
    const VkImageUsageFlags rw = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    if (!hud_image(cmd, hud.after[k], hud.pw, hud.ph, hud.format, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT) ||
        !hud_image(cmd, hud.scenes[0], w, h, VK_FORMAT_R8G8B8A8_UNORM, rw | VK_IMAGE_USAGE_TRANSFER_SRC_BIT) ||
        !hud_image(cmd, hud.scenes[1], w, h, VK_FORMAT_R8G8B8A8_UNORM, rw | VK_IMAGE_USAGE_TRANSFER_SRC_BIT) ||
        !hud_image(cmd, hud.fit, w, h, VK_FORMAT_R16G16B16A16_SFLOAT, rw) || !hud_image(cmd, hud.layer, w, h, VK_FORMAT_R8G8B8A8_UNORM, rw))
        return hud_give_up("the images of the frames without their HUD", w, h);
    if (!hud.none.image) {
        if (!hud_image(cmd, hud.none, 64, 4, VK_FORMAT_R32_UINT, VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT))
            return hud_give_up("a small image of the HUD's", 64, 4);
        const VkClearColorValue zero{};
        const VkImageSubresourceRange all{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        vkCmdClearColorImage(cmd, hud.none.image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &all);
    }
    full_barrier(cmd);   // (the picture's last writes, and the last readers of this slot)
    const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                        {hud.pw, hud.ph, 1}};
    vkCmdCopyImage(cmd, hud.picture, VK_IMAGE_LAYOUT_GENERAL, hud.after[k].image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
    full_barrier(cmd);
    // (the fifth binding is Oberon's mask of additive effects, not here: the picture in its place, not read at 0)
    const int32_t scene[5] = {x0, y0, (int32_t)w, (int32_t)h, 0};
    made_pass(cmd, hud.hudless,
              {{fg.frames[cur].view, fg.nearest}, {hud.before[k].view, fg.nearest}, {hud.after[k].view, fg.nearest},
               {hud.scenes[cur].view, VK_NULL_HANDLE}, {hud.before[k].view, fg.nearest}},
              w, h, scene, sizeof scene);
    const int j = hud.prev ? k ^ 1 : k;   // (no frame before: this frame's bound in its place, not read)
    const int32_t fit[5] = {x0, y0, (int32_t)w, (int32_t)h, hud.prev ? 1 : 0};
    made_pass(cmd, hud.fit_pipe,
              {{hud.before[k].view, fg.nearest}, {hud.after[k].view, fg.nearest}, {hud.before[j].view, fg.nearest},
               {hud.after[j].view, fg.nearest}, {hud.fit.view, VK_NULL_HANDLE}, {hud.layer.view, VK_NULL_HANDLE}},
              w, h, fit, sizeof fit);
    hud.retry = {};
    if (!hud.told) {
        hud.told = true;
        logf("vk: frame interpolation: the HUD kept out of the made frames: what the game drew over its picture after the upscale "
             "(%ux%u, shown %ux%u, format %d) is laid over them after (RX_VK_FG_HUD=0: off)", hud.pw, hud.ph, w, h, (int)hud.format);
    }
    hud.prev = true;
    hud.k ^= 1;
    return hud.scene_ok[cur] = true;
}

/// This frame's HUD over the set's made frame k (its only one at 2x), made from hud.scenes[prev] and [cur] at the time t between them
void hud_over(VkCommandBuffer cmd, OutSet& set, int prev, int cur, uint32_t w, uint32_t h, int k = 0, float t = 0.5f) {
    // (the last: Oberon's mode for FSR 3.1's frames without its fit of fades; it then reads one word of `none`, the count of moving pieces)
    const struct { int32_t w, h, pq; float t; int32_t mode; } pc{(int32_t)w, (int32_t)h, 0, t, -1};
    static_assert(sizeof pc == 20);
    made_pass(cmd, hud.over,
              {{set.frame[k].view, VK_NULL_HANDLE}, {fg.frames[cur].view, fg.nearest}, {hud.layer.view, fg.nearest},
               {hud.scenes[cur].view, fg.nearest}, {hud.none.view, VK_NULL_HANDLE}, {hud.none.view, VK_NULL_HANDLE},
               {fg.frames[prev].view, fg.nearest}, {hud.scenes[prev].view, fg.nearest}, {hud.none.view, VK_NULL_HANDLE}},
              w, h, &pc, sizeof pc);
}

/// Each present (wide_sides_tick), on the replay's thread: the copy's age, and the images let go after 120 presents that did not
/// want them, as frame generation's others (framegen_idle.h). Nothing at all while there are none
void hud_tick() {
    if (!hud_live.load(std::memory_order_relaxed)) return;
    const bool wanted = framegen_hud_wanted();
    std::lock_guard lk(hud.mu);
    hud.age = std::min(hud.age + 1, 2u);
    hud.off = framegen_idle_rule::next_off(hud.off, wanted, false);
    hud.retry.present(wanted);
    if (framegen_idle_rule::release_due(hud.off, true)) {
        hud_let_go();
        if (hud.dead.empty()) hud.off = 0, hud_live.store(false, std::memory_order_relaxed);
    }
    hud_free_dead();
}

// The made frames from the scene's own depth and motion (shaders/fg_motion.comp), for Auto: a game held to 40 shown at 60, its made frames at
// 2/3 and at 1/3 between two of the game's. After VIVR's frame generation for the PS5 (Swordpdf's ps5-mvfg before it; docs/credits.md):
//  - an upscaler of the temporal chain has each frame's depth and motion, Link's and every moving figure's own in it. They are kept in an image
//    of this file's just after it read them (framegen_keep_motion), two frames of them;
//  - each present is given the two only when they are of its own frame and of the one just before (framegen_rules.h Fields), and the shader
//    looks at both for damage. In every other case the game's own picture is shown: nothing is made of the colour alone here;
//  - the HUD is kept out (hud_scene, for both frames) and laid over after;
//  - frames that come after their refresh make it rest (framegen_rules.h Load; RX_VK_FG_LOAD=0: never).
// RX_VK_FG_MOTION=0: off, Auto as before (from the colour).
constexpr int kMotionLevels = 7;     // (a render of 1600x900 down to 25x15)
constexpr int kMotionRing = 4;       // (one more than fg.sets: a set taken again has been shown, so its GPU work is done)
struct MotionFrames {
    std::mutex mu;                   // (framegen_keep_motion runs on the replay's workers)
    bool tried = false, failed = false, told = false, no_room = false;
    Pipe keep, nearest, spread, down, up, make;
    VkSampler point = VK_NULL_HANDLE, smooth = VK_NULL_HANDLE;
    Img kept[2], bad[2], key, level[kMotionLevels];
    uint32_t w = 0, h = 0;
    framegen_rules::Fields fields;
    framegen_rules::Load load;
    framegen_rules::Retry retry;     // (its images refused)
    uint32_t off = 0;                // (presents in a row that did not want it: framegen_idle.h)
    struct Dead { uint64_t frame, value; Img img; };
    std::vector<Dead> dead;
    // (for the log line: the damaged samples of each present's newer frame and the time its recording took the GPU, read kMotionRing later)
    VkBuffer counts = VK_NULL_HANDLE;
    VmaAllocation counts_alloc = nullptr;
    uint32_t* count = nullptr;
    VkQueryPool times = VK_NULL_HANDLE;
    bool timed[kMotionRing] = {}, counted[kMotionRing] = {};
    uint64_t presents = 0, why[(int)framegen_rules::Made::Count] = {}, frames = 0, damaged = 0, hudless = 0, shown = 0, late = 0;
    double gpu_ms = 0, gpu_most = 0;
    uint32_t gpu_n = 0;
} mf;
std::atomic<bool> motion_live{false}, motion_resting{false};

void motion_retire(Img& i) {   // (as hud_retire: a worker may have recorded into it for this very frame)
    if (i.image) mf.dead.push_back({texture_frame_no(), vk_retirement_value(), i});
    i = {};
}
void motion_let_go() {
    for (int i = 0; i < 2; i++) motion_retire(mf.kept[i]), motion_retire(mf.bad[i]);
    motion_retire(mf.key);
    for (Img& i : mf.level) motion_retire(i);
    mf.w = mf.h = 0;
    mf.fields = {};
}
/// Its six pipelines, once; on the console only from the PC-prepared pack
bool motion_pipes() {
    if (mf.tried) return !mf.failed;
    mf.tried = true;
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    if (make_pipe(mf.keep, BUILTIN_SPV_ARGS(FG_MOTION_KEEP_COMP_SPV), {S, S, I, I}, 16, nullptr, true) &&
        make_pipe(mf.nearest, BUILTIN_SPV_ARGS(FG_MOTION_NEAREST_COMP_SPV), {I, I}, 12, nullptr, true) &&
        make_pipe(mf.spread, BUILTIN_SPV_ARGS(FG_MOTION_SPREAD_COMP_SPV), {I, I, I}, 12, nullptr, true) &&
        make_pipe(mf.down, BUILTIN_SPV_ARGS(FG_MOTION_DOWN_COMP_SPV), {I, I}, 16, nullptr, true) &&
        make_pipe(mf.up, BUILTIN_SPV_ARGS(FG_MOTION_UP_COMP_SPV), {I, I}, 16, nullptr, true) &&
        make_pipe(mf.make, BUILTIN_SPV_ARGS(FG_MOTION_MAKE_COMP_SPV), {S, S, I, I, I, I, I, I, I}, 24, nullptr, true))
        return true;
    for (Pipe* p : {&mf.keep, &mf.nearest, &mf.spread, &mf.down, &mf.up, &mf.make}) drop_pipe(*p);
    mf.failed = true;
    logf("vk: made frames from depth and motion: the passes were not made (or are not in this package): the game's own pictures alone");
    return false;
}
/// Its passes and its images for a render of w x h; false: none yet, asked again later
bool motion_ready(VkCommandBuffer cmd, uint32_t w, uint32_t h) {
    if (mf.retry.in || !motion_pipes()) return false;
    if (!mf.point) {
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
        si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        si.maxLod = 0.25f;
        if (vkCreateSampler(dev.device, &si, nullptr, &mf.point) != VK_SUCCESS) return mf.point = VK_NULL_HANDLE, false;
        si.magFilter = si.minFilter = VK_FILTER_LINEAR;
        if (vkCreateSampler(dev.device, &si, nullptr, &mf.smooth) != VK_SUCCESS) {
            vkDestroySampler(dev.device, mf.point, nullptr);
            return mf.point = mf.smooth = VK_NULL_HANDLE, false;
        }
    }
    if (mf.w == w && mf.h == h) return true;
    motion_let_go();
    if (!made_frames_room()) {   // (asked again at the next frame)
        if (!mf.no_room) logf("vk: made frames from depth and motion: the images (%ux%u) wait for free memory: the game's own pictures", w, h);
        mf.no_room = true;
        return false;
    }
    mf.no_room = false;
    const VkImageUsageFlags rw = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    bool ok = make_img(mf.key, w, h, VK_FORMAT_R32_UINT, rw);
    for (int i = 0; i < 2; i++)
        ok = ok && make_img(mf.kept[i], w, h, VK_FORMAT_R16G16B16A16_SFLOAT, rw) &&
             make_img(mf.bad[i], 1, 1, VK_FORMAT_R32_UINT, rw | VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
    for (int i = 0, lw = (int)w, lh = (int)h; i < kMotionLevels; i++, lw = (lw + 1) / 2, lh = (lh + 1) / 2)
        ok = ok && make_img(mf.level[i], (uint32_t)lw, (uint32_t)lh, VK_FORMAT_R16G16B16A16_SFLOAT, rw);
    motion_live.store(true, std::memory_order_relaxed);
    if (!ok) {
        motion_let_go();
        mf.retry.refused();
        logf("vk: made frames from depth and motion: the images (%ux%u) were not made: the game's own pictures for %u presents", w, h, mf.retry.in);
        return false;
    }
    for (Img* i : {&mf.key, &mf.kept[0], &mf.kept[1], &mf.bad[0], &mf.bad[1]}) to_general(cmd, i->image);
    for (Img& i : mf.level) to_general(cmd, i.image);
    mf.w = w, mf.h = h;
    mf.retry = {};
    return true;
}

void motion_clear(VkCommandBuffer cmd, const Img& i) {
    const VkClearColorValue zero{};
    const VkImageSubresourceRange all{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    vkCmdClearColorImage(cmd, i.image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &all);
}

/// Set frame k, at the time t between the pictures a (the frame before) and b (the new one), w x h. hud_in: the HUD is in the two
void motion_frame(VkCommandBuffer cmd, OutSet& set, int k, float t, VkImageView a, VkImageView b, uint32_t w, uint32_t h, bool hud_in) {
    const int now = mf.fields.now, before = now ^ 1;
    const int32_t rw = (int32_t)mf.w, rh = (int32_t)mf.h;
    motion_clear(cmd, mf.key), motion_clear(cmd, mf.level[0]);
    full_barrier(cmd);
    const struct { int32_t w, h; float t; } spread{rw, rh, t};
    made_pass(cmd, mf.nearest, {{mf.kept[now].view, VK_NULL_HANDLE}, {mf.key.view, VK_NULL_HANDLE}}, mf.w, mf.h, &spread, sizeof spread);
    made_pass(cmd, mf.spread, {{mf.kept[now].view, VK_NULL_HANDLE}, {mf.key.view, VK_NULL_HANDLE}, {mf.level[0].view, VK_NULL_HANDLE}}, mf.w, mf.h,
              &spread, sizeof spread);
    int32_t lw[kMotionLevels] = {rw}, lh[kMotionLevels] = {rh};
    for (int i = 1; i < kMotionLevels; i++) {
        lw[i] = (lw[i - 1] + 1) / 2, lh[i] = (lh[i - 1] + 1) / 2;
        const int32_t pc[4] = {lw[i - 1], lh[i - 1], lw[i], lh[i]};
        made_pass(cmd, mf.down, {{mf.level[i - 1].view, VK_NULL_HANDLE}, {mf.level[i].view, VK_NULL_HANDLE}}, (uint32_t)lw[i], (uint32_t)lh[i], pc, sizeof pc);
    }
    for (int i = kMotionLevels - 2; i >= 0; i--) {
        const int32_t pc[4] = {lw[i], lh[i], lw[i + 1], lh[i + 1]};
        made_pass(cmd, mf.up, {{mf.level[i].view, VK_NULL_HANDLE}, {mf.level[i + 1].view, VK_NULL_HANDLE}}, (uint32_t)lw[i], (uint32_t)lh[i], pc, sizeof pc);
    }
    const struct { int32_t w, h, rw, rh; float t; int32_t flags; } make{(int32_t)w, (int32_t)h, rw, rh, t,
                                                                        (mf.fields.before_motion_ok() ? 1 : 0) | (hud_in ? 2 : 0)};
    static_assert(sizeof make == 24);
    made_pass(cmd, mf.make,
              {{a, mf.smooth}, {b, mf.smooth}, {mf.level[0].view, VK_NULL_HANDLE}, {mf.key.view, VK_NULL_HANDLE}, {mf.kept[before].view, VK_NULL_HANDLE},
               {mf.kept[now].view, VK_NULL_HANDLE}, {mf.bad[before].view, VK_NULL_HANDLE}, {mf.bad[now].view, VK_NULL_HANDLE}, {set.frame[k].view, VK_NULL_HANDLE}},
              w, h, &make, sizeof make);
}

/// One present: whether its in-between frames are made, else why the game's own picture is shown; and what the frames before it did
framegen_rules::Made motion_present(bool blend) {
    using framegen_rules::Made;
    static const bool rests = !getenv("RX_VK_FG_LOAD") || atoi(getenv("RX_VK_FG_LOAD")) != 0;
    const uint32_t late = fg.auto_late.exchange(0, std::memory_order_relaxed), shown = fg.auto_shown.exchange(0, std::memory_order_relaxed);
    mf.shown += shown, mf.late += late;
    if (rests && !mf.load.resting()) {
        for (uint32_t i = 0; i < shown; i++) mf.load.shown(i < late);
        if (mf.load.resting()) logf("vk: made frames from depth and motion: too many came after their refresh: the game's own pictures for %u presents", mf.load.rest);
    }
    const Made field = mf.fields.present(blend);   // (always asked: it is what makes the next present's a frame in a row)
    const bool make = mf.load.make();
    motion_resting.store(mf.load.resting(), std::memory_order_relaxed);
    const Made why = mf.failed || mf.retry.in || mf.no_room ? Made::Refused : !make ? Made::Resting : field;
    mf.why[(int)why]++;
    return why;
}

/// The GPU's clock into this present's place in the ring, at the start (0) or the end (1) of its recording; at the start also the ones of four
/// presents ago are read (and that one's damaged samples, motion_count's)
void motion_stamp(VkCommandBuffer cmd, int end) {
    const int slot = (int)(mf.presents % kMotionRing);
    if (!mf.times) {
        VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qi.queryType = VK_QUERY_TYPE_TIMESTAMP, qi.queryCount = 2 * kMotionRing;
        void* at = nullptr;
        if (vkCreateQueryPool(dev.device, &qi, nullptr, &mf.times) != VK_SUCCESS) mf.times = VK_NULL_HANDLE;
        if (!mf.counts && create_buffer_cached(kMotionRing * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT, mf.counts, mf.counts_alloc, &at)) mf.count = (uint32_t*)at;
        if (!mf.times) return;
    }
    if (!end) {
        uint64_t t[2] = {};
        if (mf.timed[slot] && vkGetQueryPoolResults(dev.device, mf.times, (uint32_t)slot * 2, 2, sizeof t, t, 8, VK_QUERY_RESULT_64_BIT) == VK_SUCCESS && t[1] > t[0]) {
            const double ms = (double)(t[1] - t[0]) * dev.props.limits.timestampPeriod / 1e6;
            mf.gpu_ms += ms, mf.gpu_most = std::max(mf.gpu_most, ms), mf.gpu_n++;
        }
        if (mf.counted[slot] && mf.count) {
            const uint32_t samples = ((mf.w + 3) / 8) * ((mf.h + 3) / 8);
            mf.damaged += samples && mf.count[slot] >= (samples + 899) / 900;
        }
        mf.timed[slot] = mf.counted[slot] = false;
        vkCmdResetQueryPool(cmd, mf.times, (uint32_t)slot * 2, 2);
    }
    vkCmdWriteTimestamp2(cmd, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, mf.times, (uint32_t)slot * 2 + (uint32_t)end);
    if (!end) return;
    mf.timed[slot] = true;
    if (++mf.presents % 600) return;
    std::string rest;
    for (int i = 1; i < (int)framegen_rules::Made::Count; i++)
        if (mf.why[i]) rest += ", " + std::to_string(mf.why[i]) + " " + framegen_rules::kMadeNames[i];
    logf("vk: made frames from depth and motion: %llu of the last 600 presents gave %llu made frames (%llu without the HUD in them); the game's own picture "
         "instead: %s; damaged motion in %llu; %llu of %llu frames after their refresh; the GPU %.2f ms a present, %.2f at most",
         (unsigned long long)mf.why[0], (unsigned long long)mf.frames, (unsigned long long)mf.hudless, rest.empty() ? "never" : rest.c_str() + 2,
         (unsigned long long)mf.damaged, (unsigned long long)mf.late, (unsigned long long)mf.shown, mf.gpu_n ? mf.gpu_ms / mf.gpu_n : 0.0, mf.gpu_most);
    std::fill(std::begin(mf.why), std::end(mf.why), 0);
    mf.frames = mf.hudless = mf.damaged = mf.shown = mf.late = 0;
    mf.gpu_ms = mf.gpu_most = 0, mf.gpu_n = 0;
}
/// The newer frame's count of damaged samples out for the log (motion_stamp reads it)
void motion_count(VkCommandBuffer cmd) {
    if (!mf.counts || !mf.count) return;
    const int slot = (int)(mf.presents % kMotionRing);
    VkBufferImageCopy c{};
    c.bufferOffset = (VkDeviceSize)slot * 4;
    c.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    c.imageExtent = {1, 1, 1};
    vkCmdCopyImageToBuffer(cmd, mf.bad[mf.fields.now].image, VK_IMAGE_LAYOUT_GENERAL, mf.counts, 1, &c);
    mf.counted[slot] = true;
}

/// Each present, as hud_tick
void motion_tick() {
    if (!motion_live.load(std::memory_order_relaxed)) return;
    const bool wanted = framegen_motion_wanted();
    std::lock_guard lk(mf.mu);
    mf.off = framegen_idle_rule::next_off(mf.off, wanted, false);
    mf.retry.present(wanted);
    if (framegen_idle_rule::release_due(mf.off, true)) {
        motion_let_go();
        mf.load = {}, motion_resting.store(false, std::memory_order_relaxed);
        if (mf.dead.empty()) mf.off = 0, motion_live.store(false, std::memory_order_relaxed);
    }
    if (mf.dead.empty()) return;
    const uint64_t now = texture_frame_no(), done = vk_timeline_completed();
    for (size_t i = 0; i < mf.dead.size();) {
        if (now - mf.dead[i].frame > 4 && mf.dead[i].value && done >= mf.dead[i].value) {
            drop_img(mf.dead[i].img);
            mf.dead[i] = mf.dead.back();
            mf.dead.pop_back();
        } else {
            i++;
        }
    }
}

// The fixed CRT profiles need no history or LUTs. Only the selected pipeline is made, and no CRT
// resource is touched while Off (including the normal direct-present path).
struct CrtState {
    bool init = false, failed = false;
    bool tried[3] = {};
    Pipe downsample, filter[3];
    VkSampler nearest = VK_NULL_HANDLE, linear = VK_NULL_HANDLE;
    Img raster, output;
    uint32_t rw = 0, rh = 0, w = 0, h = 0;
} crt;

bool init_crt(int filter) {
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    if (!crt.init) {
        crt.init = crt.failed = true;
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
        si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_BORDER;
        si.borderColor = VK_BORDER_COLOR_FLOAT_OPAQUE_BLACK;
        si.maxLod = 0.0f;
        if (dev.push_descriptor && vkCmdPushDescriptorSetKHR &&
            make_pipe(crt.downsample, BUILTIN_SPV_ARGS(CRT_DOWNSAMPLE_COMP_SPV), {S, I}, 0)) {
            if (vkCreateSampler(dev.device, &si, nullptr, &crt.nearest) != VK_SUCCESS) {
                crt.nearest = VK_NULL_HANDLE;
            } else {
                si.magFilter = si.minFilter = VK_FILTER_LINEAR;
                if (vkCreateSampler(dev.device, &si, nullptr, &crt.linear) == VK_SUCCESS) crt.failed = false;
                else crt.linear = VK_NULL_HANDLE;
            }
        }
        if (crt.failed) {
            drop_pipe(crt.downsample);
            if (crt.nearest) vkDestroySampler(dev.device, crt.nearest, nullptr);
            if (crt.linear) vkDestroySampler(dev.device, crt.linear, nullptr);
            crt.nearest = crt.linear = VK_NULL_HANDLE;
            logf("vk: CRT filter unavailable: its pipeline or samplers could not be made; the unfiltered picture is kept");
        }
    }
    if (crt.failed) return false;
    if (!crt.tried[filter]) {
        crt.tried[filter] = true;
        // (each filter's shader through builtin_spv, RX_VK_SHADER_DIR: only the one asked for is looked up)
        const bool made = filter == 0   ? make_pipe(crt.filter[filter], BUILTIN_SPV_ARGS(CRT_LOTTES_COMP_SPV), {S, I}, 36)
                          : filter == 1 ? make_pipe(crt.filter[filter], BUILTIN_SPV_ARGS(CRT_HYLLIAN_COMP_SPV), {S, I}, 36)
                                        : make_pipe(crt.filter[filter], BUILTIN_SPV_ARGS(CRT_ZFAST_COMP_SPV), {S, I}, 36);
        if (!made)
            logf("vk: CRT filter unavailable: shader %d could not be made; the unfiltered picture is kept", filter);
    }
    return crt.filter[filter].pipe != VK_NULL_HANDLE;
}

VkImage record_crt(VkCommandBuffer cmd, VkImageView src, uint32_t sw, uint32_t sh, uint32_t dw, uint32_t dh,
                   VkImageView& output_view) {
    const int mode = opts.crt_filter;
    const auto raster = crt_policy::raster(dw, dh, opts.crt_lines);
    const int filter = mode <= 2 ? 0 : mode - 2;
    if (!src || !sw || !sh || !raster.w || !raster.h || !init_crt(filter)) return VK_NULL_HANDLE;
    if (crt.rw != raster.w || crt.rh != raster.h || crt.w != dw || crt.h != dh) {
        {
            std::lock_guard qk(dev.present_mu);
            device_wait_idle_locked();
        }
        drop_img(crt.raster);
        drop_img(crt.output);
        crt.rw = crt.rh = crt.w = crt.h = 0;
        const VkImageUsageFlags sampled = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
        if (!make_img(crt.raster, raster.w, raster.h, VK_FORMAT_R8G8B8A8_UNORM, sampled) ||
            !make_img(crt.output, dw, dh, VK_FORMAT_R8G8B8A8_UNORM, sampled | VK_IMAGE_USAGE_TRANSFER_SRC_BIT)) {
            drop_img(crt.raster);
            drop_img(crt.output);
            crt.failed = true;
            logf("vk: CRT filter unavailable: its images could not be made; the unfiltered picture is kept");
            return VK_NULL_HANDLE;
        }
        crt.rw = raster.w, crt.rh = raster.h, crt.w = dw, crt.h = dh;
        to_general(cmd, crt.raster.image);
        to_general(cmd, crt.output.image);
    }
    const char* labels[] = {"", "crt-lottes-aperture", "crt-lottes-tv", "crt-hyllian", "crt-zfast"};
    GprofSpan timing(cmd, labels[mode]);   // existing opt-in GPU counters; no timestamp queries unless requested
    // Reduce the finished picture, not the 3D before its temporal upscaler. Area weights avoid aliasing
    // high-resolution detail into the deliberately low-resolution tube raster.
    pass(cmd, crt.downsample, {{src, crt.nearest}, {crt.raster.view, VK_NULL_HANDLE}}, raster.w, raster.h);
    const struct { float source[4], output[4]; uint32_t style; } pc{
        {(float)raster.w, (float)raster.h, 1.0f / raster.w, 1.0f / raster.h},
        {(float)dw, (float)dh, 1.0f / dw, 1.0f / dh}, (uint32_t)mode};
    static_assert(sizeof pc == 36);
    pass(cmd, crt.filter[filter], {{crt.raster.view, mode == 4 ? crt.linear : crt.nearest},
                                  {crt.output.view, VK_NULL_HANDLE}}, dw, dh, &pc, sizeof pc);
    static int last_mode = 0;
    static uint32_t last_w = 0, last_h = 0, last_lines = 0;
    if (last_mode != mode || last_w != dw || last_h != dh || last_lines != raster.h) {
        logf("vk: CRT %s: %ux%u virtual raster, %ux%u output; after scaling, before Project Hyrule overlays",
             labels[mode], raster.w, raster.h, dw, dh);
        last_mode = mode, last_w = dw, last_h = dh, last_lines = raster.h;
    }
    output_view = crt.output.view;
    return crt.output.image;
}

// (hyrule) The display thread's wait for a frame's time, on a high-resolution timer. sleep_for rests on the system timer,
// whose 1 ms (timeBeginPeriod) Windows 11 does not keep for a process whose window it takes as unseen: with the presents
// no longer blocking (a present queue of their own) the thread slept before most frames and woke up to 20 ms after their time.
void wait_until_near(int64_t ns) {
    static HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    LARGE_INTEGER d;
    d.QuadPart = -std::max<int64_t>(1, ns / 100);   // (relative, 100 ns units)
    if (timer && SetWaitableTimerEx(timer, &d, 0, nullptr, nullptr, nullptr, 0)) {
        WaitForSingleObject(timer, INFINITE);
        return;
    }
    std::this_thread::sleep_for(std::chrono::nanoseconds(ns));
}

/// Present ahead (display_main): a set of two (one made frame, paced) has its copies submitted together, which holds two
/// swapchain images acquired at once, so only where the swapchain has two to spare (an acquire past them has to time out,
/// the Vulkan spec). Larger sets present one at a time, as before
static bool present_ahead_wanted(bool pace, int shown, uint32_t spare) {
    // (2x was the only one at first; at 3x and 4x the made frames' copies queued behind the game's next frame the same way,
    // so their presents reached the screen unevenly. vk_main.cpp asks for the images the sets need: 6 spare on an NVIDIA
    // surface, sets of up to 6 frames)
    static const bool allowed = !getenv("RX_VK_PRESENT_AHEAD") || atoi(getenv("RX_VK_PRESENT_AHEAD")) != 0;
    return allowed && pace && shown >= 2 && spare >= (uint32_t)shown;
}

void display_main() {
    SetThreadDescription(GetCurrentThread(), L"mkw_vk display");
#ifdef TRACY_ENABLE
    HT_THREAD_NAME("mkw_vk display");
#endif
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);
#ifdef __PROSPERO__
    {   // (after Longshot Oberon's PR1) On the console the call above raises nothing (host/posix/win32_posix.c only lowers), so this
        // thread woke at the priority of the replay's workers, and a busy frame could hold a present past its time. Raised by this many
        // of the kernel's steps (a lower number is a higher priority, 256 the highest a title has); RX_VK_FG_DISPLAY_PRIO=0: as before
        const int steps = getenv("RX_VK_FG_DISPLAY_PRIO") ? std::max(0, atoi(getenv("RX_VK_FG_DISPLAY_PRIO"))) : 64;
        int was = 0;
        if (steps && scePthreadGetprio && scePthreadSetprio && scePthreadGetprio(pthread_self(), &was) == 0) {
            const int to = std::max(256, was - steps), r = scePthreadSetprio(pthread_self(), to);
            logf("vk: frame interpolation's display thread: priority %d, %s %d", was, r == 0 ? "now" : "not raised to", to);
        }
    }
#endif
    int64_t interval = 16666667, last_at = 0;
    // (by_time: sets on the game's timeline; early: those of them taken while the set before was shown; waited: those whose
    // copies did not go to the GPU as they came; ready: the others, ready_ns their first copies' ends past their game frames,
    // summed; slotted: their frames held back under FIFO to a refresh after the one before, fifo_slot; caught: made frames
    // left out by FIFO's catch-up, fifo_catch_up; games, game_ns: the sets' game frames presented and their time from the
    // game's handing over (framegen_record) to their present call, summed; clocked, lag_ns, lag_max: the sets on the line
    // placed on the game's presents (fixed_clock) and how long after them they were handed over, summed and at most;
    // below: the others at their hand-over because the game ran below its cap; capped: the GPU's delay fed back at its
    // most, a game frame (pace_delay))
    struct { int on_time, late, skipped; int64_t since; int by_time, early, waited, ready; int64_t ready_ns; int slotted, caught,
             games; int64_t game_ns; int clocked, below; int64_t lag_ns, lag_max; int capped; } stat{};
    int64_t next_show = 0, shown_at = 0, slot = 0;   // (slot: the time the last frame was given, for fifo_slot)
    int64_t fifo_refresh = 0;   // (the last set on the line's refresh, ns: take's catch-up under FIFO)
    int hist[7] = {};   // (<2 ms apart: two presents the screen hardly tells apart)
    static const char* timeline_env = getenv("RX_VK_FG_TIMELINE");
    const bool timeline_off = timeline_env && env_value_off(timeline_env);
    // (a set the display thread has taken: how it is shown; presented ahead, its copies, how many went to the GPU so far
    // (copied), whether its first one went as the set came (as_came: within 3 ms of framegen_queue), and when that one was
    // seen done (ready_at, while the set before was shown))
    struct Taken {
        Job j{};
        bool auto_timed = false, line = false, timed = false, ahead = false, early = false, as_came = false;
        int shown = 0, copied = 0;
        int first = 0;   // (made frames left out, spread over the set: FIFO's catch-up, take; frame k shown is fifo_pick's)
        int64_t step = 0, ready_at = 0;
        int64_t refresh = 0;   // (on the game's timeline: the display's refresh, ns, for fifo_slot; 0 not known)
        PendingPresent pending[kMaxMult];
    };
    Taken taken[2];   // (the set being shown, and the next one, taken early: take_early)
    int held = 0;
    // A fixed multiplier's set at its times on the game's timeline (by_time): fixed_on_timeline. Its game[] marks its
    // game frame, as Auto's
    const auto on_line = [&](const OutSet* set) { return set->shown < 0 && fixed_on_timeline(set->by_time, timeline_off); };
    // Frame k of a set presented ahead: its copy into the window to the GPU now, its present at its time (present_commit)
    const auto copy = [&](Taken& s, int k) {
        const Job& j = s.j;
        const bool timed = s.timed;
        const int f = s.first ? fifo_pick(j.set->made + 1, s.shown, k) : k;   // (the set's frame: the catch-up's picks)
        present_kind.store(timed ? (j.set->game[f] ? 0 : 1) : f < j.set->made ? 1 : 0);
        reflex_present_frame = (timed ? j.set->game[f] : f == j.set->made) ? j.set->reflex_id : 0;
        antilag_present_frame = (timed ? j.set->game[f] : f == j.set->made) ? j.set->antilag_id : 0;
        present_defer_into = &s.pending[k];
        const int64_t t0 = now_ns();
        present_image(j.set->frame[f].image, fg.w, fg.h, nullptr, j.set->frame[f].view);
        present_defer_into = nullptr;
        // (as it came: taken within 3 ms of its coming, and its first copy not held in present_image over 3 ms, waiting for a
        // frame slot, a swapchain image or a new swapchain. A wait there grows with the delay; the
        // copy's own time to submit (the game's held submits, the queue's lock) is the pipeline's and counts in the delay:
        // timed from after it, a CPU that takes 3 ms to submit would leave every set out, and the delay would stay at 0)
        if (k == 0) s.as_came = t0 - j.queued <= 3000000 && now_ns() - t0 <= 3000000;
    };
    // The copies of a set presented ahead still to go to the GPU, in order, for as many of its frames as `room` (the spare
    // swapchain images not held by the set before)
    const auto copy_up_to = [&](Taken& s, int room) {
        if (!s.ahead) return;
        for (const int n = std::min(s.shown, room); s.copied < n; s.copied++) copy(s, s.copied);
    };
    // The set taken: its stats, how it is shown, and, presented ahead, its copies to the GPU for `room` of its frames
    const auto take = [&](Taken& s, const Job& j, int room, int left) {
        s = Taken{};
        s.j = j;
        if (last_at) {
            const int64_t d = j.at - last_at;
            if (d > 0 && d < 100000000) interval = (interval * 7 + std::clamp<int64_t>(d, 4000000, 50000000)) / 8;
        }
        last_at = j.at;
        if (!stat.since) stat.since = j.at;
        if (j.at - stat.since > 5000000000LL) {
            const double seconds = (j.at - stat.since) / 1e9;
            logf("vk: interpolation present calls/s: real %.2f, generated %.2f (GPU display cadence not measured here)",
                 stat.games / seconds, (stat.on_time + stat.late - stat.games) / seconds);
            // (the game frame's latency here: from its handing over to its present call, the same with RX_VK_FG_TIMELINE=0, so
            // one build gives both sides. A present call, not the screen: under FIFO a present can still wait in the swapchain's
            // queue, which main's path fills more, so this reads main's side low, never the timeline's high)
            logf("vk: frame interpolation: %d frames shown on time, %d late (over 2 ms); shown apart: <2 ms %d, 2-7 %d, 7-9 %d, "
                 "9-12 %d, 12-17 %d, 17-25 %d, over 25 %d; the game's frames presented %.1f ms after the game handed them over",
                 stat.on_time, stat.late, hist[0], hist[1], hist[2], hist[3], hist[4], hist[5], hist[6],
                 stat.games ? stat.game_ns / 1e6 / stat.games : 0.0);
            if (stat.by_time)
                logf("vk: frame interpolation: %d sets on the game's timeline, %d taken early, %d with copies later than "
                     "they came (left out of the GPU's delay), %d frames held to a refresh after the one before (FIFO), %d made "
                     "frames left out to catch up (FIFO); first "
                     "copies done %.1f ms after their game frame (seen within 2 ms), %.1f ms past their lead for the GPU "
                     "(RX_VK_FG_TIMELINE=0: off)",
                     stat.by_time, stat.early, stat.waited, stat.slotted, stat.caught,
                     stat.ready ? stat.ready_ns / 1e6 / stat.ready : 0.0,
                     fg.late_ns.load(std::memory_order_relaxed) / 1e6);
            if (stat.by_time && !stat.clocked)
                logf("vk: frame interpolation: none of the sets on the game's timeline placed on the game's presents, all "
                     "at their hand-over (%d with the game below its cap; RX_VK_FG_GAME_CLOCK=0, or no present's time known: "
                     "all); the GPU's delay at its most, a game frame, %d times",
                     stat.below, stat.capped);
            else if (stat.by_time)
                logf("vk: frame interpolation: %d of the sets on the game's timeline placed on the game's presents, the "
                     "others at their hand-over (%d with the game below its cap; RX_VK_FG_GAME_CLOCK=0: all); handed over "
                     "%.1f ms after their present (at most %.1f); the GPU's delay at its most, a game frame, %d times",
                     stat.clocked, stat.below, stat.lag_ns / 1e6 / stat.clocked, stat.lag_max / 1e6, stat.capped);
            memset(hist, 0, sizeof hist);
            stat = {0, 0, 0, j.at, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
        }
        // (hyrule) The pacer. The game hands over frames 12 to 28 ms apart around a mean of 19, and shown as they came that
        // was the stutter, whatever the frame rate. Every frame now has its place on an even line, the recent frame time
        // apart, a frame early waiting for it: never more than one game frame behind what the game handed over, and a line
        // that has fallen behind what came starts again from now. RX_VK_PACE=0: as they come.
        const bool pace = opts.pace != 0;
        s.auto_timed = j.set->shown >= 0;   // (Auto: each frame at its own refresh's time)
        s.shown = s.auto_timed ? j.set->shown : j.set->made + 1;
        // (hyrule) FIFO's catch-up: a set whose game frame would come over a refresh late leaves made frames out, spread
        // over it, and their copies (fifo_catch_up, fifo_pick). Without it, 3x at 165 Hz and 60 a second puts the game frame
        // ~80 ms from its hand-over to the screen (~50 with it); 6x: 138 ms. left: the set before's frames still to show.
        // Only a set on the timeline, which the swapchain holds whole (present_ahead_wanted): one shown a frame at a time
        // (7x and 8x under FIFO on an NVIDIA surface by the renderer's own or FSR 3.1: DLSS FG runs them at 6x) goes out
        // whole, all its frames
        if (!s.auto_timed && dev.swap_mode == VK_PRESENT_MODE_FIFO_KHR && on_line(j.set) &&
            present_ahead_wanted(true, j.set->made + 1, dev.swap_spare.load(std::memory_order_relaxed)) &&
            (s.first = fifo_catch_up(j.set->made, j.set->due, slot, left, fifo_refresh, now_ns(), j.set->hand_due_ns)))
            s.shown -= s.first, stat.caught += s.first;
        s.step = interval / std::max(s.shown, 1);
        if (s.auto_timed) menu_note_frame(true, 0);   // (the overlay's game rate: Auto counts each game frame, given a refresh or not)
        // (hyrule) Present ahead. A frame's copy into the window submitted at its time sits behind the game's next frame on
        // the same queue, and is shown only once that frame's rendering is done: at 2x the game's own frames reach the screen
        // ~3 ms after the made ones, unevenly apart, and a VRR display's refresh changes every frame (flicker on OLED).
        // So a set's copies go to the GPU
        // together, the first one's end is waited for, and only the presents keep their times on the line.
        const bool line = on_line(j.set);
        s.ahead = present_ahead_wanted(pace || line, s.shown, dev.swap_spare.load(std::memory_order_relaxed));
        // (on the game's timeline only presented ahead: a set shown one frame at a time has no first copy that tells the GPU's
        // delay (pace_delay), and keeps the even line or none, as before)
        s.line = line && s.ahead;
        s.timed = s.auto_timed || s.line;
        if (s.ahead) {
            static bool said;
            if (!said) said = true, logf("vk: present ahead: a set's copies submitted at once, its presents on time");
            copy_up_to(s, room);
        }
        // (fifo_slot's refresh; whether the swapchain is FIFO is read at each present: it is made again for a new mode. Asked
        // after the copies: once a second it asks Windows, which is not the first copy's time, taken in copy)
        const int mhz = s.line ? display_refresh_mhz() : 0;
        s.refresh = mhz > 0 ? (int64_t)(1e12 / mhz) : 0;
        fifo_refresh = s.line ? s.refresh : 0;   // (the catch-up's: the last set's on the timeline; 0 off it or unknown)
    };
    // (hyrule) While a set on the game's timeline waits for its frames' times, the next one is taken as soon as it comes,
    // its copies to the GPU then for as many of its frames as the swapchain has images beside the ones this set still holds
    // (left: its frames still to be presented; vk_main.cpp asks for two sets' images, but an NVIDIA surface has 6 spare,
    // under two sets of 4); the rest as this set's presents give images back. Taken once this set's frames were shown, the
    // copies queued behind the parts of the game's next frame submitted meanwhile: they were done that much later, the set
    // past its times, and the GPU's delay (pace_delay) grew with its own lateness. Not within 3 ms of this set's next frame
    // (its copies take that long to submit)
    const auto take_early = [&](int left, int64_t until) {
        if (held != 1 || !taken[0].line || until - now_ns() < 3000000) return;
        const int spare = (int)dev.swap_spare.load(std::memory_order_relaxed);
        Job j;
        {
            std::lock_guard lk(fg.mu);
            if (fg.jobs.empty()) return;
            j = fg.jobs.front();
            const int shown = j.set->made + 1;
            if (!on_line(j.set) || shown < 2 || shown > spare || spare - left < 1) return;
            fg.jobs.pop_front();
        }
        take(taken[1], j, spare - left, left);
        taken[1].early = true;
        held = 2;
    };
    for (;;) {
        if (!held) {
            Job j;
            {
                std::unique_lock lk(fg.mu);
                fg.cv.wait(lk, [] { return !fg.jobs.empty(); });
                j = fg.jobs.front();
                fg.jobs.pop_front();
            }
            take(taken[0], j, (int)dev.swap_spare.load(std::memory_order_relaxed), 0);
            held = 1;
        }
        Taken& s = taken[0];
        const Job& j = s.j;
        const bool pace = opts.pace != 0;
        // (taken early: its copies that the set before left no images for)
        copy_up_to(s, (int)dev.swap_spare.load(std::memory_order_relaxed));
        const bool first = s.ahead && s.pending[0].used;   // (its first copy made ahead)
        if (first) vkWaitForFences(dev.device, 1, &s.pending[0].done, VK_TRUE, 100000000ull);   // (100 ms at most)
        // (hyrule) A fixed multiplier's set on the game's timeline, presented ahead (its first copy's end waited for): its own
        // delay and how late its first frame can be shown against its time, a millisecond to spare, set the delay of the sets
        // after it (pace_delay). The copy's end as seen while the set before was shown (ready_at, taken early), else now: a set
        // taken early was often done well before the set before it ended. Only from a set whose first copy went to the GPU
        // as it came (as_came): one that waited, for images or for the display thread, had its copies behind more of the
        // game's work the later the set before was shown, so the delay grew with its own lateness (at 4x a set waited for
        // the images of the one before once the delay passed 3/4 of a game frame, and the delay went up to a whole one).
        // Not from a set after a long game frame either, on the game's timeline or in the hand-overs (pace_feeds)
        if (s.line) {
            stat.by_time++;
            stat.early += s.early;
            stat.waited += !s.as_came;
            if (j.set->lag_ns >= 0)
                stat.clocked++, stat.lag_ns += j.set->lag_ns, stat.lag_max = std::max(stat.lag_max, j.set->lag_ns);
            else
                stat.below += j.set->below_cap;
            if (first && s.as_came) {
                const int64_t at = s.ready_at ? s.ready_at : now_ns();
                stat.ready++;
                stat.ready_ns += at - j.at;
                if (pace_feeds(j.set->span_ns, j.set->frame_ns, j.set->hand_span_ns, j.set->hand_frame_ns)) {
                    const int64_t extra = pace_delay(fg.late_ns.load(std::memory_order_relaxed),
                                                     j.set->extra_ns + (at - j.set->due[0]) + 1000000, j.set->frame_ns);
                    stat.capped += extra >= j.set->frame_ns;
                    fg.late_ns.store(extra, std::memory_order_relaxed);
                }
            }
        }
        const bool timed = s.timed;
        for (int k = 0; k < s.shown; k++) {
            const int f = s.first ? fifo_pick(j.set->made + 1, s.shown, k) : k;   // (the set's frame: the catch-up's picks)
            int64_t due = timed ? j.set->due[f] : pace ? next_show : 0;
            // (a frame on the game's timeline is late against its own time, below; under FIFO against its refresh slot, a
            // refresh after the slot before, also where fifo_slot starts again from now: so a set late from the GPU or a
            // held thread is counted)
            int64_t own = due;
            int64_t now = now_ns();
            if (s.refresh && dev.swap_mode == VK_PRESENT_MODE_FIFO_KHR) {   // (one a refresh at most)
                if (slot > 0) own = std::max(due, slot + s.refresh);
                const int64_t at = fifo_slot(due, slot, s.refresh, now);
                stat.slotted += at > due && at > now;
                due = at;
            }
            if (due < now) due = now;
            if (!timed && due > j.at + interval + s.step) due = j.at + interval + s.step;
            if (timed && due > now + 100000000) due = now;   // (a game frame time gone wrong: not held back)
            const int64_t slot_was = slot;
            slot = due;
            // (the wait in steps of 2 ms at most while the next set may still be taken early: at 2x it comes while this set's
            // game frame waits, which a look at the wait's start alone missed; and while a set taken early has its first copy's
            // end still to be seen, ready_at. Its copies that had no images go to the GPU as this set's presents give them back)
            for (;;) {
                take_early(s.shown - k, due);
                const bool may_see = held == 2 && !taken[1].ready_at && taken[1].pending[0].used;
                if (may_see && vkWaitForFences(dev.device, 1, &taken[1].pending[0].done, VK_TRUE, 0) == VK_SUCCESS)
                    taken[1].ready_at = now_ns();
                if (held == 2 && taken[1].copied < taken[1].shown && due - now_ns() >= 3000000)
                    copy_up_to(taken[1], (int)dev.swap_spare.load(std::memory_order_relaxed) - (s.shown - k));
                now = now_ns();
                if (due - now <= 1000000) break;
                const bool may_take = held == 1 && s.line;
                wait_until_near(may_take || may_see ? std::min<int64_t>(due - now - 1000000, 2000000) : due - now - 1000000);
            }
            while (now_ns() < due) SwitchToThread();
            const int64_t t = now_ns();
            if (t > slot + 1000000) slot = t;   // (presented late, the next set taken meanwhile: the next a refresh after it)
            if (s.ahead) {
                if (!present_commit(s.pending[k])) {   // (not shown: the line goes on, and the overlay and the counts leave it out)
                    next_show = t + s.step;
                    slot = slot_was;   // (nothing shown: its slot is not taken)
                    continue;
                }
            } else {
                present_kind.store(timed ? (j.set->game[f] ? 0 : 1) : f < j.set->made ? 1 : 0);
                // (NVIDIA Reflex: the set's game frame is presented as the game frame it was made at, made frames as none)
                reflex_present_frame = (timed ? j.set->game[f] : f == j.set->made) ? j.set->reflex_id : 0;
                antilag_present_frame = (timed ? j.set->game[f] : f == j.set->made) ? j.set->antilag_id : 0;
                present_image(j.set->frame[f].image, fg.w, fg.h, nullptr, j.set->frame[f].view);
            }

            menu_note_frame(!s.auto_timed && f == j.set->made);
            if (timed ? j.set->game[f] : f == j.set->made) stat.games++, stat.game_ns += t - j.at;   // (the set's game frame)
            if (shown_at) {
                const int64_t d = t - shown_at;
                hist[d < 2000000 ? 0 : d < 7000000 ? 1 : d < 9000000 ? 2 : d < 12000000 ? 3 : d < 17000000 ? 4
                     : d < 25000000 ? 5 : 6]++;
            }
            shown_at = t;
            next_show = t + s.step;
            (t - (s.line ? own : due) > 2000000 ? stat.late : stat.on_time)++;
            // (against the refresh it was made for: `due` above is already now for one whose GPU work was not done by then)
            if (s.auto_timed) {
                const int mhz = display_refresh_mhz();
                fg.auto_shown.fetch_add(1, std::memory_order_relaxed);
                if (t - j.set->due[f] > (int64_t)(5e11 / (mhz > 0 ? mhz : 60000))) fg.auto_late.fetch_add(1, std::memory_order_relaxed);
            }
        }
        {
            std::lock_guard lk(fg.mu);
            j.set->busy = false;
            fg.cv.notify_all();
        }
        if (held == 2) taken[0] = taken[1];
        held--;
    }
}

// (hyrule) The last sets' makers (framegen_maker): each framegen_record notes its set's on the replay thread; the menu's
// thread reads the counts. A ring of kMakerSets, the counts of each maker in it
constexpr int kMakerSets = 64;
std::atomic<int> maker_count[6] = {kMakerSets, 0, 0, 0, 0, 0};
uint8_t maker_ring[kMakerSets] = {};
int maker_pos = 0;
std::atomic<int64_t> maker_at{0};

void note_maker(FgMaker m) {
    uint8_t& slot = maker_ring[maker_pos];
    maker_count[slot].fetch_sub(1, std::memory_order_relaxed);
    slot = (uint8_t)m;
    maker_count[slot].fetch_add(1, std::memory_order_relaxed);
    maker_pos = (maker_pos + 1) % kMakerSets;
    maker_at.store(now_ns(), std::memory_order_relaxed);
}

} // namespace

FgMaker framegen_maker() {
    // (none recorded for half a second: Frame generation off, or the window's presents without it)
    if (now_ns() - maker_at.load(std::memory_order_relaxed) > 500000000) return FgMaker::None;
    int best = 0, count = 0;
    for (int i = 1; i < 6; ++i) {
        const int n = maker_count[i].load(std::memory_order_relaxed);
        if (n > count) best = i, count = n;
    }
    return (FgMaker)best;
}

// The Insert menu's Frame generation is off at 0. While it was ignored, every present still copied the frame and
// reduced it to luma (framegen_record), then a second thread showed it. Open areas paid for that on a full GPU and
// gained no made frames. Auto (1) and 2x and up are the interpolation; RX_VK_FRAMEGEN=0 keeps it off entirely.
bool framegen_wanted(int menu_value, int allow) {
    return allow && menu_value >= 1;   // (1: Auto)
}

/// (after Longshot Oberon's FG120) The screen has room for made frames beside the game's (framegen_rules.h): on the console, where the
/// presents wait for the screen, a game held to 60 on a 60 Hz one is shown as it is. RX_VK_FG_IDLE=0: made whatever the two are, as before
bool framegen_room() {
#ifdef __PROSPERO__
    static const bool always = getenv("RX_VK_FG_IDLE") && atoi(getenv("RX_VK_FG_IDLE")) == 0;
    return always || framegen_rules::room_for_made_frames(hos_vi_fps_now(), (display_refresh_mhz() + 500) / 1000, opts.framegen);
#else
    return true;
#endif
}

bool framegen_on() {
    static const int allow = !getenv("RX_VK_FRAMEGEN") || atoi(getenv("RX_VK_FRAMEGEN")) != 0;
    return framegen_wanted(opts.framegen, allow) && !dev.offscreen && !fg.failed &&
           !fg.resting.load(std::memory_order_relaxed) && framegen_room();
}

bool framegen_hud_wanted() {
    if (opts.framegen != 1 && opts.framegen != 2) return false;   // (FSR 3.1 and Lossless Scaling make 2x alone, Auto its own; and off, the least said)
    static const bool allow = !getenv("RX_VK_FG_HUD") || atoi(getenv("RX_VK_FG_HUD")) != 0;
    if (!allow || !framegen_on()) return false;
    if (opts.framegen == 1) return framegen_motion_wanted();
#ifdef HOOKSHOT_LOSSLESS
    if (opts.framegen_by == 0 && !opts.hdr && !dev.hdr) return true;
#endif
    return fsr3fi::frames_wanted() && !fsr3fi::waiting();
}
void framegen_hud_before(VkCommandBuffer cmd, Texture* picture, uint32_t level) {
    if (picture && framegen_hud_wanted() && !(opts.framegen == 1 && motion_resting.load(std::memory_order_relaxed))) hud_before(cmd, picture, level);
}

bool framegen_motion_wanted() {
    if (opts.framegen != 1 || opts.framegen_by == 2) return false;
    static const bool allow = !getenv("RX_VK_FG_MOTION") || atoi(getenv("RX_VK_FG_MOTION")) != 0;
    return allow && framegen_on() && upscaler_rows::is_fsr4(temporal_mode());   // (the rows whose engines draw on the chain with a depth to share)
}
void framegen_keep_motion(VkCommandBuffer cmd, VkImageView depth, VkImageView motion, uint32_t w, uint32_t h, const float view[2], bool reset,
                          uint64_t frame, bool faded) {
    if (!framegen_motion_wanted()) return;
    std::lock_guard lk(mf.mu);
    if (!motion_ready(cmd, w, h)) return;
    const int k = mf.fields.keep({frame, w, h, reset, faded});
    full_barrier(cmd);   // (the chain's writes; and an earlier present's passes, which read this place)
    motion_clear(cmd, mf.bad[k]);
    full_barrier(cmd);
    const struct { int32_t w, h; float view[2]; } pc{(int32_t)w, (int32_t)h, {view[0], view[1]}};
    made_pass(cmd, mf.keep, {{motion, mf.point}, {depth, mf.point}, {mf.kept[k].view, VK_NULL_HANDLE}, {mf.bad[k].view, VK_NULL_HANDLE}}, w, h, &pc, sizeof pc);
}

void framegen_idle(bool recorded) {
    using namespace framegen_idle_rule;
    static Counts counts;
    const bool on = framegen_on();
    // (FSR's own images by this present's own use of them, not by `recorded`: a set the built-in or DLSS-G made leaves them unused)
    const bool fsr_used = std::exchange(fsr_given, false);
    // This fork's FSR backend only makes a 2x midpoint; frames_wanted() alone ignores the multiplier.
    const Release due = step(counts, {on, on && opts.framegen == 2 && fsr3fi::frames_wanted(), recorded, fsr_used, fg.w != 0});
    if (due.fsr) fsr3fi::release();
    bool lossless_due = false;
#ifdef HOOKSHOT_LOSSLESS
    static uint32_t lossless_off = 0;
    const bool lossless_used = std::exchange(lossless_given, false);
    const bool lossless_wanted = on && opts.framegen == 2 && opts.framegen_by == 0 && !opts.hdr && !dev.hdr && !fsr3fi::frames_wanted();
    lossless_off = next_off(lossless_off, lossless_wanted, lossless_used);
    lossless_due = release_due(lossless_off, lossless_tried);
#endif
    if (!due.shared && !lossless_due) return;
    {   // (as ensure_size: the display thread done with the sets, then every queue idle)
        std::unique_lock lk(fg.mu);
        fg.cv.wait(lk, [] { return fg.jobs.empty() && !fg.sets[0].busy && !fg.sets[1].busy && !fg.sets[2].busy; });
    }
    {
        std::lock_guard qk(dev.present_mu);
        device_wait_idle_locked();
    }
#ifdef HOOKSHOT_LOSSLESS
    if (lossless_due) lossless_drop();
#endif
    if (!due.shared) return;
    const uint64_t mb = ((uint64_t)fg.w * fg.h * 4 * (2 + 3 * (uint64_t)fg.mult)) >> 20;   // (the RGBA8 frames; lumas and flows are small)
    logf("vk: frame interpolation off: its images (%ux%u, %dx) let go, about %llu MB", fg.w, fg.h, fg.mult, (unsigned long long)mb);
    drop_size();
}


// Ultrawide's menus (the Insert menu's Ultrawide menus): which of nx2/oot_wide.py's keep-list screens keep the whole picture, told
// to the game's side each present, and, while a menu shows, the sides of the middle 16:9 to show out of focus (1)
// or black (2), as fractions of the width. A menu's layout is set up once, when it is first opened: what tells one is
// that the frame draws no world (vk_draw.cpp world_drawn_at), as a pause, the map, a loading screen or a movie
// does not (3 presents' grace for a frame the world skips). The middle is centred: its right edge is 1 - x0. One 8-byte atomic: the
// frame generation's display thread reads it (framegen_scale) while the replay thread writes it (wide_sides_tick)
struct WideSides { float x0 = 0.0f; int side = 0; };
std::atomic<bool> wide_possible{false};   // (a margin and the setting on: vk_replay.cpp takes the scale pass's path for the sides)
WideSides wide_sides() {
    WideSides w;
    if (!host || !host->wide_menus) return w;
    // (KEEP_VTABLES 1 and 3: the pause / system menus and the loading fade, whose layout host/hos_wide_ui.c then places as the
    // HUD's. 0, the item wheel's background, and 2, the event fade, keep covering the whole picture)
    constexpr uint32_t kMenus = 0xa;
    const float margin = host->wide_menus(opts.wide_menus ? 0xfu & ~kMenus : 0xfu);
    extern std::atomic<int64_t> world_drawn_at;
    extern int64_t presents_now;
    extern std::atomic<int64_t> wheel_drawn_at;
    // (no world: a menu. But not the item wheel, whose background is the last frame of play over the whole picture, as on the
    // console: its sides are left as the game draws them)
    const bool no_world = presents_now - world_drawn_at.load(std::memory_order_relaxed) > 3 &&
                          presents_now - wheel_drawn_at.load(std::memory_order_relaxed) > 3;
    wide_possible.store(opts.wide_menus && margin > 0.0f, std::memory_order_relaxed);
    if (opts.wide_menus && margin > 0.0f && no_world) w.x0 = margin, w.side = opts.wide_menus;
    static int told = 0;
    if (w.side != told) {   // (each change logged: a report of blurred sides in play says when they came and went)
        logf("vk: ultrawide menu sides %s at present %lld (the world last drawn at present %lld)", w.side ? "on" : "off",
             (long long)presents_now, (long long)world_drawn_at.load(std::memory_order_relaxed));
        told = w.side;
    }
    return w;
}
std::atomic<WideSides> wide_now;   // (wide_sides_tick's, each present)
bool wide_sides_possible() { return wide_possible.load(std::memory_order_relaxed); }

#ifdef __PROSPERO__
struct Fsr1Output { uint32_t w = 0, h = 0, dw = 0, dh = 0; VkFormat format = VK_FORMAT_UNDEFINED; bool tried = false; } fsr1_output;
void fsr1_release() {
    if (!fsr1_output.tried) return;
    { std::lock_guard qk(dev.present_mu); device_wait_idle_locked(); }
    fsr1::shutdown();
    fsr1_output = {};
}
VkImage fsr1_scale(VkCommandBuffer cmd, VkImage image, const PresentSourceRect& source,
                   uint32_t dw, uint32_t dh, float sharpness, uint32_t slot, uint32_t phase) {
    if (fsr1_output.w != source.w || fsr1_output.h != source.h || fsr1_output.dw != dw || fsr1_output.dh != dh || fsr1_output.format != dev.swap_format) {
        fsr1_release();
        fsr1_output = {source.w, source.h, dw, dh, dev.swap_format, true};
        if (!fsr1::init(dev.instance, dev.physical, dev.device, source.w, source.h, dw, dh,
                        vkx::instance_proc_addr(), vkGetDeviceProcAddr, 8, dev.swap_format,
                        [](const VkComputePipelineCreateInfo* info, VkPipeline* made) { return host_kernel(info, made); })) return VK_NULL_HANDLE;
    }
    if (!fsr1::ready()) return VK_NULL_HANDLE;
    fsr1::prepare(cmd);
    VkImageBlit copy{};
    copy.srcSubresource = copy.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    copy.srcOffsets[0] = {(int)source.x, (int)source.y, 0};
    copy.srcOffsets[1] = {(int)(source.x + source.w), (int)(source.y + source.h), 1};
    copy.dstOffsets[1] = {(int)source.w, (int)source.h, 1};
    vkCmdBlitImage(cmd, image, VK_IMAGE_LAYOUT_GENERAL, fsr1::input_image(), VK_IMAGE_LAYOUT_GENERAL,
                   1, &copy, VK_FILTER_NEAREST);
    const bool made = fsr1::record(cmd, slot, phase, sharpness);
    note_work();
    static uint64_t calls = 0;
    if (++calls % 600 == 0) {
        double mean_ms = 0, max_ms = 0; uint32_t samples = 0;
        if (fsr1::gpu_time(mean_ms, max_ms, samples))
            logf("vk: FSR1 GPU (%ux%u to %ux%u): mean %.3f ms, max %.3f ms, %u samples (EASU/RCAS only)",
                 source.w, source.h, dw, dh, mean_ms, max_ms, samples);
    }
    return made ? fsr1::output_image() : VK_NULL_HANDLE;
}
#endif

bool scaled_fsr1 = false;
bool framegen_present_scaled(VkCommandBuffer cmd, VkImage image, VkImage destination, VkRect2D rect) {
#ifdef __PROSPERO__
    return scaled_fsr1 && fsr1::present(cmd, image, destination, rect);
#else
    return false;
#endif
}

VkImage framegen_scale(VkCommandBuffer cmd, VkImageView src, VkImage image, uint32_t sw, uint32_t sh, const int crop[4], uint32_t dw, uint32_t dh,
                       bool pq, uint32_t slot, uint32_t phase) {
    if (slot != UINT32_MAX) scaled_fsr1 = false;
    const WideSides wide = wide_now.load(std::memory_order_relaxed);   // (wide_sides_tick, each present)
    if (!src || !image || !sw || !sh || !dw || !dh) return VK_NULL_HANDLE;
    const PresentSourceRect source = present_source_rect(sw, sh, crop);
    if (!source.w || !source.h) return VK_NULL_HANDLE;
#ifdef __PROSPERO__
    // Only the serialized presenter, after its slot fence, owns this output stage.
    if (slot != UINT32_MAX) {
        if (fsr1_output_wanted(source.w, source.h, dw, dh, opts.upscale, pq, opts.hdr, wide.side, slot)) {
            if (const VkImage out = fsr1_scale(cmd, image, source, dw, dh, opts.sharpness / 100.0f, slot, phase)) {
                scaled_fsr1 = true;
                scale.output_view = fsr1::output_view();
                if (opts.crt_filter)
                    if (const VkImage crt_out = record_crt(cmd, scale.output_view, dw, dh, dw, dh, scale.output_view)) return crt_out;
                return out;
            }
        } else fsr1_release();
    }
#endif

    // (a picture larger than the window takes the pass even with the filter Off: the blit's linear filter reads 2 x 2 of the
    // picture whatever the shrink, and fine detail shimmered)
    const bool shrink = source.w > dw || source.h > dh;
    // (2026-11-23: the window's Sharpness leaves the picture alone while the upscaler sharpens the 3D before the HUD, up_sharpen)
    const int sharpness = upscaler_sharpened_recently() ? 0 : opts.sharpness;
    const bool scaling = (opts.upscale && !(opts.upscale == 3 && source.w == dw && source.h == dh)) || sharpness || wide.side || shrink;
    const bool tube = crt_policy::enabled(opts.crt_filter, pq);
    if (!scaling && !tube) return VK_NULL_HANDLE;
    if (scaling && !init_scale()) return VK_NULL_HANDLE;
    // (pq: the game's own HDR10 picture (Native HDR), PQ codes in RGB10A2. Scaled into RGB10A2 images by fg_scale_pq: through
    // the RGBA8 ones its codes lost two bits, banding in the dark. Without that pass it is shown unscaled. The images made for
    // the other format are made again)
    if (pq && !scale.pq_tried) {
        scale.pq_tried = true;
        if (!make_scale_pq())
            logf("vk: the 10-bit window scaling pass could not be made: Native HDR's picture is shown unscaled");
    }
    if (pq && !scale.pipe_pq.pipe) return VK_NULL_HANDLE;
    if (scale.pq != pq) {
        scale.pq = pq;
        scale.cropped_w = scale.cropped_h = scale.scaled_w = scale.scaled_h = scale.small_w = scale.small_h = 0;
    }
    const VkFormat format = pq ? VK_FORMAT_A2B10G10R10_UNORM_PACK32 : VK_FORMAT_R8G8B8A8_UNORM;
    const Pipe& pipe = pq ? scale.pipe_pq : scale.pipe;
    // (the game draws into part of its window textures, 2048 x 1152 of 2560 x 1440 here: the filter was given the whole texture, and the
    // picture came out in the top left corner of the window with black around it. The crop first, then the filter)
    if (source.x || source.y || source.w != sw || source.h != sh) {
        const uint32_t cw = source.w, ch = source.h;
        if (scale.cropped_w != cw || scale.cropped_h != ch) {
            {
                std::lock_guard qk(dev.present_mu);
                device_wait_idle_locked();
            }
            drop_img(scale.cropped);
            scale.cropped_w = scale.cropped_h = 0;
            if (!make_img(scale.cropped, cw, ch, format, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT)) {
                drop_img(scale.cropped);
                return VK_NULL_HANDLE;
            }
            scale.cropped_w = cw, scale.cropped_h = ch;
            to_general(cmd, scale.cropped.image);
        }
        if (pq) {   // (the bits as they are: a blit converts from the image's own format, which is not always the picture's
                    // (vk_texture.cpp format_class shares images by class); a copy keeps the game's 10-bit codes either way)
            VkImageCopy c{};
            c.srcSubresource = c.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
            c.srcOffset = {(int)source.x, (int)source.y, 0};
            c.extent = {cw, ch, 1};
            vkCmdCopyImage(cmd, image, VK_IMAGE_LAYOUT_GENERAL, scale.cropped.image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
        } else {
            VkImageBlit b{};
            b.srcSubresource = b.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
            b.srcOffsets[0] = {(int)source.x, (int)source.y, 0};
            b.srcOffsets[1] = {(int)(source.x + cw), (int)(source.y + ch), 1};
            b.dstOffsets[1] = {(int)cw, (int)ch, 1};
            vkCmdBlitImage(cmd, image, VK_IMAGE_LAYOUT_GENERAL, scale.cropped.image, VK_IMAGE_LAYOUT_GENERAL, 1, &b, VK_FILTER_NEAREST);
        }
        full_barrier(cmd);
        src = scale.cropped.view;
    }
    // With no window effect, the CRT itself maps the finished game image to the output pixel grid.
    // Avoid an otherwise redundant full-size scale image and dispatch.
    if (!scaling) return record_crt(cmd, src, source.w, source.h, dw, dh, scale.output_view);
    if (scale.scaled_w != dw || scale.scaled_h != dh) {
        {
            std::lock_guard qk(dev.present_mu);   // (the queue is idle only while nothing else submits to it)
            device_wait_idle_locked();
        }
        drop_img(scale.scaled);
        scale.scaled_w = scale.scaled_h = 0;
        // (sampled too: with HDR on, framegen_hdr reads the scaled picture through a sampler. Without the usage that read is
        // undefined, and an upscaler or a Sharpness above 0 (every preset) gave a black, grey or purple HDR picture where 0 did not)
        if (!make_img(scale.scaled, dw, dh, format,
                      VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_SAMPLED_BIT)) {
            drop_img(scale.scaled);
            return VK_NULL_HANDLE;
        }
        scale.scaled_w = dw, scale.scaled_h = dh;
        to_general(cmd, scale.scaled.image);
    }
    // (Longshot #3217) The window at the picture's own size, one picture pixel a window pixel: Catmull-Rom's and Lanczos' weights are 0 at
    // every other pixel there, so the pass reads that pixel instead of their 16 (fg_scale.comp's mode 3). Not beside an ultrawide menu
    const bool one_to_one = source.w == dw && source.h == dh && !wide.side;
    const int filter = opts.upscale == 3 ? 2 : opts.upscale;
    struct { int mode; float sharp; float x0, x1; int side; } pc{one_to_one ? 3 : filter, sharpness / 100.0f, wide.x0, 1.0f - wide.x0, wide.side};
    if (wide.side == 1) {   // (the blurred sides: first the picture at 1/8, each pixel the mean of its 8 x 8, which they blur)
        // (from #1448's checked source rectangle, as the crop above: the picture src now holds)
        const uint32_t smw = std::max(1u, source.w / 8), smh = std::max(1u, source.h / 8);
        if (scale.small_w != smw || scale.small_h != smh) {
            {
                std::lock_guard qk(dev.present_mu);
                device_wait_idle_locked();
            }
            drop_img(scale.small);
            scale.small_w = scale.small_h = 0;
            if (!make_img(scale.small, smw, smh, format, VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT)) {
                drop_img(scale.small);
                return VK_NULL_HANDLE;
            }
            scale.small_w = smw, scale.small_h = smh;
            to_general(cmd, scale.small.image);
        }
        pc.side = 3;   // (fg_scale.comp: make the small copy)
        pass(cmd, pipe, {{src, scale.linear}, {scale.small.view, VK_NULL_HANDLE}, {src, scale.linear}}, smw, smh, &pc, sizeof pc);
        full_barrier(cmd);
        pc.side = 1;
    }
    pass(cmd, pipe, {{src, scale.linear}, {scale.scaled.view, VK_NULL_HANDLE}, {wide.side == 1 ? scale.small.view : src, scale.linear}},
         dw, dh, &pc, sizeof pc);
    static const bool report = env_on("RX_VK_UPSCALE_LOG");
    static bool reported = false;
    if (report && !reported) {
        reported = true;
        logf("vk: upscale dispatched: mode %d (the filter %d), sharpness %d%% (of RCAS's strongest, neighbours one source pixel apart), source %ux%u, "
             "crop request %d,%d %dx%d, destination %ux%u",
             pc.mode, filter, sharpness, sw, sh, crop ? crop[0] : 0, crop ? crop[1] : 0,
             crop ? crop[2] : (int)sw, crop ? crop[3] : (int)sh, dw, dh);
    }
    if (tube)
        if (const VkImage filtered = record_crt(cmd, scale.scaled.view, dw, dh, dw, dh, scale.output_view)) return filtered;
    scale.output_view = scale.scaled.view;
    return scale.scaled.image;
}

VkImageView framegen_scaled_view() { return scale.output_view; }

/// (hyrule) The Insert menu's HDR: src's crop to a dw x dh HDR10 image (PQ, Rec. 2020, 10 bits), to be copied into an HDR10
/// swapchain's image as the SDR picture is (shaders/hdr_encode.comp); null when it cannot be made (then the SDR picture;
/// Native's scaled picture, else black).
/// src is the SDR picture, expanded, or with pq the game's own HDR10 picture (Native); either graded by the HDR contrast row
VkImage framegen_hdr(VkCommandBuffer cmd, VkImageView src, uint32_t sw, uint32_t sh, const int crop[4], uint32_t dw, uint32_t dh,
                     bool pq) {
    if (!src || !sw || !sh || !dw || !dh) return VK_NULL_HANDLE;
    const PresentSourceRect source = present_source_rect(sw, sh, crop);
    if (!source.w || !source.h) return VK_NULL_HANDLE;
    if (!hdr.init) {
        hdr.init = hdr.failed = true;
        if (dev.push_descriptor && vkCmdPushDescriptorSetKHR && init_scale() && make_hdr_encode())
            hdr.failed = false;
        else
            logf("vk: HDR: the HDR pass could not be made: SDR");
    }
    if (hdr.failed) return VK_NULL_HANDLE;
    if (hdr.w != dw || hdr.h != dh) {
        {
            std::lock_guard qk(dev.present_mu);
            device_wait_idle_locked();
        }
        drop_img(hdr.out);
        hdr.w = hdr.h = 0;
        if (!make_img(hdr.out, dw, dh, VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT)) {
            drop_img(hdr.out);
            static bool told;
            if (!told) told = true, logf("vk: HDR: no 10-bit storage image on this GPU: SDR");
            return VK_NULL_HANDLE;
        }
        hdr.w = dw, hdr.h = dh;
        to_general(cmd, hdr.out.image);
    }
    const float x0 = source.x / (float)sw, y0 = source.y / (float)sh;
    const float x1 = (source.x + source.w) / (float)sw, y1 = (source.y + source.h) / (float)sh;
    // (hdr_encode.comp's push constants: the crop, paper white, peak, knee, mode, contrast, exposure (1: none), two pads)
    const struct { float uv[4]; float white, peak, knee, mode, contrast, exposure, pad0, pad1; } pc{
        {x0, y0, x1, y1}, (float)std::clamp(opts.hdr_white, 80, 500), (float)std::clamp(opts.hdr_peak, 400, 10000), 0.6f,
        pq ? 1.0f : 0.0f, std::clamp(opts.hdr_contrast, 50, 200) / 100.0f, 1.0f, 0.0f, 0.0f};
    pass(cmd, hdr.pipe, {{src, scale.linear}, {hdr.out.view, VK_NULL_HANDLE}}, dw, dh, &pc, sizeof pc);
    return hdr.out.image;
}

VkImage framegen_made_image(uint32_t* w, uint32_t* h) {
    if (!fg.recorded || !fg.recorded->made) return VK_NULL_HANDLE;
    *w = fg.w, *h = fg.h;
    return fg.recorded->frame[0].image;
}

/// (hyrule) The made frame of a 2x set by AMD FSR 3.1's frame interpolation (vk_fsr3fi.h), from this frame's colour and
/// the scene's depth and motion (vk_fsr3_inputs.h): 1 when it made it into set.frame[0]; 0 when it did not (no inputs this
/// present, no memory for its images yet, anything not made), which leaves the set to the interpolation below; -1 when it took
/// the frame as its new start (a reset) or a menu covers the game, and the game's frame is shown alone. sequence:
/// framegen_record's count of its presents (one it did not hand over, a gap among them, makes the next one a reset:
/// vk_fsr3fi.h Inputs::sequence). cut: nothing to blend from here, a reset (called all the same, so that the frame after it is
/// made). hudless: the pair are hud.scenes, this frame's HUD laid over the made frame after
int fsr3fi_frame(VkCommandBuffer cmd, OutSet& set, int prev, int cur, uint32_t uw, uint32_t uh, uint64_t sequence, bool native_pq,
                 bool cut, bool hudless) {
    // (every 600 presents asked: how many FSR made, and how many it left to the interpolation below and why)
    static uint64_t asked = 0, made = 0, no_inputs = 0, held = 0;
    if (++asked % 600 == 0)
        logf("vk: fsr3fi: %llu of the last 600 made frames by FSR 3.1, %llu without its inputs (the renderer's own made them), "
             "%llu held (a cut, a menu: the game's frame alone)",
             (unsigned long long)made, (unsigned long long)no_inputs, (unsigned long long)held),
            made = no_inputs = held = 0;
#ifdef __PROSPERO__
    // (after Longshot Oberon's menu hold: the depth and motion kept are the world's behind the menu, not the menu's)
    if (hos_oot_menu_open()) return fsr3fi::reset(), held++, -1;
#endif
    fsr3_inputs::Frame f;
    if (!fsr3_inputs::take(f)) return no_inputs++, 0;
    const Img* const pair = hudless ? hud.scenes : fg.frames;
    fsr3fi::Inputs in;
    in.color = pair[cur].view;
    in.color_image = pair[cur].image;
    in.prev_color = pair[cut ? cur : prev].view;   // (a reset reads it, and nothing made of it is shown)
    in.out_view = set.frame[0].view;
    in.allow_alloc = made_frames_room();
    in.faded_near_actor = f.faded_near_actor;
    in.color_format = VK_FORMAT_R8G8B8A8_UNORM;   // (ensure_size, for fg.frames)
    in.native_pq = native_pq;
    in.max_luminance = native_pq ? (float)std::clamp(opts.hdr_peak, 400, 10000) : 1.0f;
    in.width = uw, in.height = uh;
    in.depth = f.depth, in.motion = f.motion;
    in.render_width = f.width, in.render_height = f.height;
    in.jitter[0] = f.jitter[0], in.jitter[1] = f.jitter[1];
    in.camera = f.camera;
    in.frame_time_ms = f.frame_ms;
    in.reset = f.reset || cut;
    in.sequence = sequence;
    fsr_given = true;
    if (!fsr3fi::generate(cmd, in)) return fsr3fi::held() ? (held++, -1) : 0;
    if (const VkImage own = fsr3fi::made_image()) {   // (null: written into set.frame[0])
        const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                            {uw, uh, 1}};
        vkCmdCopyImage(cmd, own, VK_IMAGE_LAYOUT_GENERAL, set.frame[0].image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
        full_barrier(cmd);
    }
    if (hudless) hud_over(cmd, set, prev, cur, uw, uh);
    made++;
    static bool told = false;
    if (!told) {
        told = true;
        logf("vk: fsr3fi: AMD FSR 3.1 makes the frame between each two of the game's (%ux%u, its depth and motion %ux%u)", uw,
             uh, f.width, f.height);
    }
    return 1;
}

bool framegen_record(VkCommandBuffer cmd, VkImageView src, uint32_t sw, uint32_t sh, const int crop[4], bool native_pq, int64_t game_at, int64_t game_wait) {
    const PresentSourceRect source = present_source_rect(sw, sh, crop);
    const int x0 = (int)source.x, y0 = (int)source.y, w = (int)source.w, h = (int)source.h;
    if (!src || w <= 0 || h <= 0 || !init() || !ensure_size(cmd, (uint32_t)w, (uint32_t)h)) return false;
    if (!fg.thread_started) {
        fg.thread_started = true;
        std::thread(display_main).detach();
    }
    const int64_t now = now_ns(), before = fg.last_at;
    const bool gap = fg.last_at && now - fg.last_at > 100000000;   // (a loading hitch: nothing to blend)
    if (fg.last_at && !gap)
        fg.game_ns = fg.game_ns ? (fg.game_ns * 7 + (now - fg.last_at)) / 8 : now - fg.last_at;
    fg.last_at = now;
    // (a fixed multiplier's sets: at the game's own presents, the render thread's smoothed lag later (fixed_clock), from
    // the game frame before's place there; below the game's cap at their hand-over)
    static const char* clock_env = getenv("RX_VK_FG_GAME_CLOCK");
    static const bool clock_off = clock_env && env_value_off(clock_env);
    const ClockPlace place = fixed_clock(fg.clock, game_at, game_wait, now, gap, clock_off);
    OutSet* set;
    {
        std::unique_lock lk(fg.mu);
        fg.cv.wait(lk, [] { return !fg.sets[fg.next_set].busy; });
        set = &fg.sets[fg.next_set];
        set->busy = true;
        fg.next_set = (fg.next_set + 1) % 3;
    }
    // (the multiplier the sets were made for, ensure_size above: the row read again here could be one step up by now, the
    // menu runs on the display thread, and the set's last image would be one that was never made)
    const int cur = fg.cur, prev = cur ^ 1, m = fg.mult;
    const bool auto_rate = opts.framegen == 1;   // (read once, for the same reason)
    const bool camera_reset = temporal_framegen_reset();
    const bool blend = fg.have_prev && !gap && !camera_reset;
    set->reflex_id = reflex_frame();   // (NVIDIA Reflex: the game frame this set shows, vk_reflex.cpp)
    set->antilag_id = antilag_frame();   // (AMD Anti-Lag 2: the same, vk_antilag.cpp)
    static uint64_t sequence = 0;
    sequence++;
    const uint32_t uw = (uint32_t)w, uh = (uint32_t)h;
    const uint32_t qw = (uw + 3) / 4, qh = (uh + 3) / 4, cw = (qw + 3) / 4, ch = (qh + 3) / 4;
    full_barrier(cmd);
    // (Auto from the scene's depth and motion, motion_frame; the frame's luma is the block matching's alone)
    const bool by_motion = auto_rate && framegen_motion_wanted();
    std::unique_lock<std::mutex> motion_lock(mf.mu, std::defer_lock);
    if (by_motion) motion_lock.lock(), motion_stamp(cmd, 0);
    const int32_t pc[4] = {x0, y0, w, h};
    pass(cmd, fg.copy, {{src, fg.nearest}, {fg.frames[cur].view, VK_NULL_HANDLE}}, uw, uh, pc, sizeof pc);
    if (!by_motion) pass(cmd, fg.luma, {{fg.frames[cur].view, fg.nearest}, {fg.lumas[cur].view, VK_NULL_HANDLE}}, qw, qh);
    set->made = 0;
    set->shown = -1;
    set->by_time = false;
    hud.scene_ok[cur] = false;   // (hud_scene's, this present)
    if (auto_rate) {   // (Auto: a frame for each of the display's refreshes, at its own time)
        const int mhz = display_refresh_mhz();
        const int64_t period = (int64_t)(1e12 / (mhz > 0 ? mhz : 60000));
        float t[kMaxMult];
        int64_t at[kMaxMult];
        int n;
        if (blend) {
            n = auto_slots(before, now, period, fg.slot_next, t, at, std::min(fg.mult, kMaxMult));
        } else {   // (nothing to blend from: the game's frame, and the timeline starts at it)
            n = 1, t[0] = 1.0f, at[0] = now, fg.slot_next = now + period;
        }
        bool flow = false, neural_made = false, motion_made = false, hudless = false;
        framegen_rules::Made why = framegen_rules::Made::Yes;
        if (by_motion) {
            why = motion_present(blend);
            // (each present's scene without its HUD, also of one that makes nothing: the next one's frame before)
            if (why != framegen_rules::Made::Resting) hudless = framegen_hud_wanted() && hud_scene(cmd, cur, sw, sh, x0, y0, uw, uh, native_pq) && hud.scene_ok[prev];
            if (mf.w) motion_count(cmd);
        }
#ifdef HOOKSHOT_MIHAWKGEN
        if (blend && opts.framegen_by == 0 && !by_motion) {   // (PS5_MihawkGen's network makes them where it can: neural_frames)
            float nt[kMaxMult];
            VkImageView out[kMaxMult];
            int made = 0;
            for (int k = 0; k < n; k++)
                if (t[k] <= 0.999f) nt[made] = t[k], out[made++] = set->frame[k].view;
            neural_made = neural_frames(cmd, (int)(set - fg.sets), prev, cur, made, nt, out);
        }
#endif
        for (int k = 0; k < n; k++) {
            set->game[k] = t[k] > 0.999f;
            set->due[k] = at[k] + fg.game_ns;
            if (set->game[k] || (by_motion && why != framegen_rules::Made::Yes)) {   // (the game's picture: at its own time, or for want of a frame that can be trusted)
                const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                                    {0, 0, 0}, {uw, uh, 1}};
                vkCmdCopyImage(cmd, fg.frames[cur].image, VK_IMAGE_LAYOUT_GENERAL, set->frame[k].image,
                               VK_IMAGE_LAYOUT_GENERAL, 1, &c);
                continue;
            }
            if (neural_made) continue;
            if (by_motion) {
                const Img* const pair = hudless ? hud.scenes : fg.frames;
                motion_frame(cmd, *set, k, t[k], pair[prev].view, pair[cur].view, uw, uh, !hudless);
                if (hudless) hud_over(cmd, *set, prev, cur, uw, uh, k, t[k]);
                motion_made = true, mf.frames++, mf.hudless += hudless;
                if (!mf.told) {
                    mf.told = true;
                    logf("vk: made frames from the scene's depth and motion (%ux%u, shown %ux%u), at any time between two of the game's", mf.w, mf.h, uw, uh);
                }
                continue;
            }
            if (!flow) {
                flow = true;
                pass(cmd, fg.flow, {{fg.lumas[prev].view, fg.nearest}, {fg.lumas[cur].view, fg.nearest},
                                    {fg.flows[0].view, VK_NULL_HANDLE}}, cw, ch);
                pass(cmd, fg.median, {{fg.flows[0].view, fg.nearest}, {fg.flows[1].view, VK_NULL_HANDLE}}, cw, ch);
            }
            pass(cmd, fg.synth, {{fg.frames[prev].view, fg.linear}, {fg.frames[cur].view, fg.linear},
                                 {fg.flows[1].view, fg.nearest}, {set->frame[k].view, VK_NULL_HANDLE}},
                 uw, uh, &t[k], 4);
        }
        set->shown = n;
        set->made = n > 0 && !set->game[n - 1] ? n : std::max(0, n - 1);   // (for framegen_made_image: any made)
        note_maker(neural_made ? FgMaker::Mihawk : flow || motion_made ? FgMaker::BuiltIn : FgMaker::None);   // (Auto: the renderer's own, DLSS-G is not asked)
        full_barrier(cmd);
        if (by_motion) motion_stamp(cmd, 1);
        fg.have_prev = true;
        fg.cur = prev;
        fg.recorded = set;
        fg.recorded_at = now;
        return true;
    }
    // (hyrule) NVIDIA DLSS Frame Generation through NGX where it runs and the Frame generation by row asks for it (vk_dlss.cpp):
    // every made frame of the set, from the scene's own depth, motion and camera. A set it does not make goes on below as before
    // (asked every present: turned off, it lets its feature go)
    if (m > 1) {
        VkImage outs[kMaxMult];
        VkImageView views[kMaxMult];
        for (int k = 0; k < m - 1; k++) outs[k] = set->frame[k].image, views[k] = set->frame[k].view;
        set->made = dlss_fg_frames(cmd, fg.frames[cur].image, fg.frames[cur].view, uw, uh, m - 1, outs, views, blend, sequence);
    }
    FgMaker maker = set->made ? FgMaker::Dlss : FgMaker::None;
    // (FSR 3.1 asked for by name, RX_VK_FSR_FG=1 or the row's own choice of it: before the networks built in, which Auto takes first)
    const bool by_fsr = m == 2 && fsr3fi::frames_wanted();
    // (the scene without its HUD, for FSR 3.1 and Lossless Scaling. The first with it after one without, or the other way round, is
    // a cut for them: a HUD that comes or goes is not motion)
    static bool was_hudless = false;
    const bool hudless = set->made == 0 && m == 2 && framegen_hud_wanted() && hud_scene(cmd, cur, sw, sh, x0, y0, uw, uh, native_pq);
    const bool cut = !blend || hudless != was_hudless || (hudless && !hud.scene_ok[prev]);
    was_hudless = hudless;
#ifdef HOOKSHOT_LOSSLESS
    // Warm up history even on reset frames; one midpoint only, SDR's linear RGBA8 contract.
    if (set->made == 0 && opts.framegen_by == 0 && !by_fsr && m == 2 && !native_pq && !opts.hdr && !dev.hdr) {
        set->made = lossless_frame(cmd, *set, cur, uw, uh, cut || lossless_sequence + 1 != sequence, hudless ? hud.scenes[cur].image : VK_NULL_HANDLE);
        if (set->made && hudless) full_barrier(cmd), hud_over(cmd, *set, prev, cur, uw, uh);
        lossless_sequence = sequence;
        if (sequence % 300 == 0) {
            double mean_ms = 0, max_ms = 0; uint32_t samples = 0;
            if (lossless::gpu_time(mean_ms, max_ms, samples))
                logf("vk: Lossless GPU (%ux%u): mean %.3f ms, max %.3f ms, %u samples (compute only)", uw, uh, mean_ms, max_ms, samples);
        }
        if (set->made) maker = FgMaker::Lossless;
    }
#endif
    // (hyrule) At 2x, AMD FSR 3.1's frame interpolation where it runs; it makes the midpoint only, so 3x and more (and Auto,
    // above) stay with the interpolation below, as does any present it does not take
#ifdef HOOKSHOT_MIHAWKGEN
    if (set->made == 0 && blend && m > 1 && opts.framegen_by == 0 && !by_fsr) {   // (PS5_MihawkGen's network first, where it is built in and makes them: neural_frames)
        float nt[kMaxMult];
        VkImageView out[kMaxMult];
        for (int k = 1; k < m; k++) nt[k - 1] = (float)k / (float)m, out[k - 1] = set->frame[k - 1].view;
        if (neural_frames(cmd, (int)(set - fg.sets), prev, cur, m - 1, nt, out)) set->made = m - 1;
        if (maker == FgMaker::None && set->made) maker = FgMaker::Mihawk;   // (the menu's "by": the renderer's own, as far as it can say)
    }
#endif
    framegen_rules::Fsr fsr = framegen_rules::Fsr::None;
    if (framegen_rules::ask_fsr(set->made, m, by_fsr)) {
        const int r = fsr3fi_frame(cmd, *set, prev, cur, uw, uh, sequence, native_pq, cut, hudless);
        fsr = r > 0 ? framegen_rules::Fsr::Made : r < 0 ? framegen_rules::Fsr::Held : framegen_rules::Fsr::None;
        set->made = r > 0;
    }
    if (maker == FgMaker::None && set->made) maker = FgMaker::Fsr3;
    if (framegen_rules::own_makes(set->made, blend, m, fsr)) {
        made_pass(cmd, fg.flow, {{fg.lumas[prev].view, fg.nearest}, {fg.lumas[cur].view, fg.nearest},
                            {fg.flows[0].view, VK_NULL_HANDLE}}, cw, ch);
        made_pass(cmd, fg.median, {{fg.flows[0].view, fg.nearest}, {fg.flows[1].view, VK_NULL_HANDLE}}, cw, ch);
        for (int k = 1; k < m; k++) {
            const float t = (float)k / (float)m;
            made_pass(cmd, fg.synth, {{fg.frames[prev].view, fg.linear}, {fg.frames[cur].view, fg.linear},
                                 {fg.flows[1].view, fg.nearest}, {set->frame[k - 1].view, VK_NULL_HANDLE}},
                 uw, uh, &t, 4);
        }
        set->made = m - 1;
        maker = FgMaker::BuiltIn;
    }
    note_maker(maker);
    // (hyrule) The set's times on the game's own timeline (fixed_dues, from its presents: fixed_clock): each frame at its
    // place between the two game frames, its lead (pace_lead) and the GPU's delay (pace_delay) later. display_main shows the
    // set at them (fixed_on_timeline; under FIFO one a refresh at most, fifo_slot). Without a frame before it (the first, a
    // hitch, a place far from the one before) or a made frame, none
    if (blend && place.timed && set->made > 0 && fg.clock.frame > 0) {
        const int64_t extra = fg.late_ns.load(std::memory_order_relaxed);
        fixed_dues(place.before, place.at, set->made, pace_lead(fg.clock.frame, set->made) + extra, set->due);
        for (int k = 0; k <= set->made; k++) set->game[k] = k == set->made;
        set->frame_ns = fg.clock.frame;
        set->span_ns = place.at - place.before;
        set->hand_span_ns = now - before;
        set->hand_frame_ns = fg.game_ns;
        set->lag_ns = place.lag;
        set->below_cap = place.lag < 0 && fg.clock.held;
        set->extra_ns = extra;
        // (its game frame due before its hand-over, the place that far behind it: FIFO's catch-up holds it to where the
        // hand-over puts it. Never at the hand-over itself, RX_VK_FG_GAME_CLOCK=0: a lead and a delay after it)
        set->hand_due_ns = fixed_hand_due(set->due[set->made], place.at, now);
        set->by_time = true;
    }

    const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                        {uw, uh, 1}};
    vkCmdCopyImage(cmd, fg.frames[cur].image, VK_IMAGE_LAYOUT_GENERAL, set->frame[set->made].image,
                   VK_IMAGE_LAYOUT_GENERAL, 1, &c);
    full_barrier(cmd);
    fg.have_prev = true;
    fg.cur = prev;
    fg.recorded = set;
    fg.recorded_at = now;
    return true;
}

void framegen_queue(uint64_t value) {
    if (!fg.recorded) return;
    std::lock_guard lk(fg.mu);
    fg.jobs.push_back({fg.recorded, fg.recorded_at, value, now_ns()});
    fg.recorded = nullptr;
    fg.cv.notify_all();
}

/// Each present (vk_replay.cpp): ultrawide's menu setting to the game's side, and the sides to treat now; and the HUD's images' upkeep
void wide_sides_tick() {
    wide_now = wide_sides(), hud_tick(), motion_tick();
    if (fg.retry.length) {   // (the shared frames were refused: asked for again once the wait is over, or the row was off)
        fg.retry.present(opts.framegen > 0);
        fg.resting.store(fg.retry.in != 0, std::memory_order_relaxed);
    }
}

#ifdef HYRULE_OFFLINE_DRIVER
/// (gpu/renderer_kernels.h) Every pipeline this file can ask for, but the block matching at another RX_VK_FRAMEGEN_RADIUS than its own
bool offline_make_framegen() {
    bool ok = make_interpolation(kRadius) && init_scale() && make_scale_pq() && make_hdr_encode() && hud_pipes() && motion_pipes();
    for (int filter = 0; filter < 3; filter++) ok = ok && init_crt(filter);
    return ok;
}
#endif

} // namespace mkwvk
