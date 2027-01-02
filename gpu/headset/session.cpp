// SPDX-License-Identifier: GPL-3.0-or-later
// The PS VR2's thread (headset.h): it looks whether a headset is there and on a head, starts its display then, reads where the head is
// and hands over the newest finished picture. After the Star Fox port's session (GPL-3.0). Without a headset the TV goes on alone, and
// with one taken off again it does too: the game never stops for it.
//
// The headset library is only called with a headset connected: in a title that says it can use one, the console may answer a call
// without one with a full screen message. The USB devices say whether one is there.
//
// HOS_HEADSET=0: none of this. HOS_HEADSET_WORLD=0: always the large screen, the game keeps its own camera. HOS_HEADSET_TEST=1 (an automatic test): a head of our own that looks around, the library not called;
// 2: sharp where it looks and sharp everywhere in turns, 10 s each, for the graphics chip's times. HOS_HEADSET_SHOTS=<folder>: some of the
// pictures as eyes_<n>.ppm. HOS_HEADSET_FOVEA=<degrees>: how far round the gaze the world is sharp (10); 0: everywhere.
#ifdef HYRULE_HEADSET
#include "arms.h"
#include "hands.h"
#include "world.h"
#include "../../host/headset_hands.h"

#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <thread>
#include <utility>
#include <vector>

#include <fcntl.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "gaze.h"
#include "psvr2.h"

#ifdef __PROSPERO__
extern "C" void hos_log(const char* fmt, ...);
extern "C" int hos_ps5_native_vr_available(void) __attribute__((weak));   // (gpu/vk/vk_qssr_ps5.cpp, in a build with the native upscaler)
extern "C" int hos_ps5_native_vr_ready(void) __attribute__((weak));
#include <sys/sysctl.h>
#endif
extern "C" void ps5xr_log(const char* fmt, ...) {   // (third_party/psvr2/xr_log.h)
    char line[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
#ifdef __PROSPERO__
    hos_log("headset: %s", line);
#else
    if (getenv("HEADSET_LOG")) fprintf(stderr, "headset: %s\n", line);
#endif
}

#ifdef HEADSET_TEST_USB
int headset_test_connected();
constexpr int kHaste = 20;   // (the test's waits)
#else
constexpr int kHaste = 1;
#endif

namespace headset {
namespace {

constexpr int kHold = 120;   // (that many of the headset's frames, 2 s, a picture stays without a newer one; then black)
constexpr int kLost = 10;    // (and that many without the head's place before the picture goes)

struct State {
    std::mutex lock;
    Queue queue;
    Tracking view{};
    Pose device{};
    std::atomic<bool> active{false}, stop{false}, started{false}, finished{false}, wanted{false}, given{false}, refused{false}, recentre{false}, other_view{false};
    void* memory[kBuffers]{};
    const uint64_t* marks = nullptr;
    std::thread::id thread;
    Sample samples[16]{};                // (the head positions the game's camera was written with, the newest at written % 16)
    uint64_t written = 0;
    std::atomic<uint64_t> world_us{0};   // (when that was last)
    uint64_t ages = 0, aged = 0;         // (of the pictures shown: how long ago their head position was read, for the log)
    std::atomic<Paint> paint{nullptr};
    std::atomic<uint64_t> number{0};
    std::atomic<bool> first{false};      // (first person is asked for)
    std::atomic<float> smooth{0};        // (turning)
    uint64_t longest = 0;              // (of making a picture, for the log; the headset's thread's)
    std::atomic<uint64_t> first_us{0};   // (when the camera was at Link's eyes last)
    Link link;
    Heading heading;
    Walk walk;                           // (HOS_HEADSET_TEST: which way he goes, against the camera's way, the picture's, and the stick the game got)
    Aim aim;
    Steer steer;                         // (the game's own aim, to the player's)
    float camera_yaw = 0, camera_up = 0, game_stick[2]{};
    std::atomic<float> stick{0};         // (the right one, to the right is more)
    std::atomic<bool> held{false};       // (ZL)
    gaze_state gaze{};                   // (the headset's thread)
    Hands hands;                         // (that thread's too)
    Pose hands_head{{0, 0, 0}, {0, 0, 0, 1}};
    headset_hands pad{};                 // (what they came to last, and when; 0: none is switched on)
    std::atomic<uint64_t> pad_us{0};
    std::atomic<bool> gestures{true}, menu{false};
    std::atomic<uint32_t> gear{0};       // (what they want with Link's: hands.h kTakeSword and the others)
    std::atomic<uint64_t> doing{0}, doing_us{0};   // (Link's state, and above it what he has drawn: one value, so both are of one moment)
    std::atomic<float> rumble{0};
    std::atomic<uint64_t> buzz_us[2]{};  // (a knock in a hand: until then)
    float felt[2]{};
    uint64_t felt_us[2]{};
    Reach reach[2];                      // (that thread's: the hands as they are drawn, arms.h)
    Stance::Hand drawn_hands[2];         // (the same for the game's thread)
    std::atomic<uint64_t> arms_us{0};    // (when the world was drawn with them last)
};
uint64_t now_us() { return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
State& state() {
    static State* s = new State;   // (never destroyed: its thread may outlive the statics)
    return *s;
}
bool world_wanted() {
    static const bool on = [] { const char* e = getenv("HOS_HEADSET_WORLD"); return !e || !*e || atoi(e) != 0; }();
    return on;
}
/// HOS_HEADSET_ARMS=0: the player's hands are not seen, and Link's body is
bool arms_wanted() {
    static const bool on = [] { const char* e = getenv("HOS_HEADSET_ARMS"); return !e || !*e || atoi(e) != 0; }();
    return on;
}
/// VR needs the model's native upscaler: QSSR on Base/Slim, system PSSR on PS5 Pro. Without it VR stays off and the TV
/// keeps FSR 4. On a PC build this is always true; a console without the native upscaler compiled in has null weak symbols.
bool upscaler_available() {
#ifdef __PROSPERO__
    return hos_ps5_native_vr_available && hos_ps5_native_vr_available();
#else
    return true;
#endif
}
/// The headset thread may start only after the native upscaler has actually drawn a frame.
bool upscaler_ready() {
#ifdef __PROSPERO__
    return hos_ps5_native_vr_ready && hos_ps5_native_vr_ready();
#else
    return true;
#endif
}
bool testing() {
    static const bool on = [] { const char* e = getenv("HOS_HEADSET_TEST"); return e && atoi(e) != 0; }();
    return on;
}
void rest(int ms) { std::this_thread::sleep_for(std::chrono::microseconds(ms * 1000 / kHaste)); }

/// 1 a PS VR2 is connected, 0 none, -1 the USB devices cannot be read here
int connected() {
#ifdef HEADSET_TEST_USB
    return headset_test_connected();
#else
    int read = 0;
    for (int bus = 0; bus < 4; bus++)
        for (int at = 2; at < 12; at++) {   // (1: the port itself)
            char path[24];
            snprintf(path, sizeof path, "/dev/ugen%d.%d", bus, at);
            const int fd = open(path, O_RDONLY);
            if (fd < 0) continue;
            uint8_t d[18]{};
            const bool ok = ioctl(fd, 0x40125569ul /* USB_GET_DEVICE_DESC */, d) == 0;
            close(fd);
            read += ok;
            if (ok && usb_is_headset(d)) return 1;
        }
    return read ? 0 : -1;
#endif
}

void set_active(State& s, bool on) {   // (lock held)
    if (s.active == on) return;
    s.active = on;
    s.queue.epoch++;   // (pictures from before are not shown)
    ps5xr_log("%s", on ? "the picture is on the headset" : "no picture on the headset");
}

/// One picture's turn: what to show now, 0 black, -1 what is there. lock not held
int choose(State& s, bool good, const Tracking& t, const Pose& head, uint64_t tick, uint64_t& last_new, int& lost, Pose& drawn) {
    std::lock_guard g(s.lock);
    if (good) lost = 0, s.view = t, s.device = head, set_active(s, true);
    else if (++lost > kLost) set_active(s, false);
    const int next = s.queue.latest(s.marks, tick);
    if (next > 0) {
        if (const uint64_t at = s.queue.slots[next].read_us) s.ages += now_us() - at, s.aged++;
        return last_new = tick, drawn = s.queue.slots[next].device, next;
    }
    const bool keep = s.active && last_new && tick - last_new <= kHold && s.queue.displaying > 0 &&
                      s.queue.slots[s.queue.displaying].epoch == s.queue.epoch;
    return keep ? -1 : 0;
}

/// For the log: ", the head's place N ms old in them", the mean since the last time
const char* age(State& s) {
    static char text[360];
    static uint64_t since = 0;
    const uint64_t now = now_us();
    std::lock_guard g(s.lock);
    text[0] = 0;
    if (s.aged) snprintf(text, sizeof text, "; %llu of the world, their head position %.0f ms old", (unsigned long long)s.aged, double(s.ages) / double(s.aged) / 1000.);
    s.ages = s.aged = 0;
    const Queue::Fate f = std::exchange(s.queue.fate, {});
    const size_t n = strlen(text);
    snprintf(text + n, sizeof text - n, "; in %.1f s; finished within 1, 2, 3 or more frames: %u, %u, %u, %u; %u of them passed by a newer one, %u times no place for one, %d never finished; the longest of making one %.1f ms",
             since ? double(now - since) * 1e-6 : 0., f.after[0], f.after[1], f.after[2],
             f.after[3], f.passed, f.none, s.queue.stuck(), double(std::exchange(s.longest, 0)) * 1e-3);
    since = now;
    return text;
}

/// Where the world is to be sharp now. t: a new sample of where the eyes look, or null
void look_at(State& s, const float* t, uint64_t now, bool everywhere, float look[4]) {
    static const float size = [] { const char* e = getenv("HOS_HEADSET_FOVEA"); return e && *e ? float(atof(e)) : 10.f; }();
    const bool before = s.gaze.seen;
    gaze_step(&s.gaze, t, now);
    if (!before && s.gaze.seen) ps5xr_log("it sees where the eyes look: sharp there");
    gaze_cone(look, everywhere || !(size > 0) ? 0.f : 1.f, std::min(size, 50.f), &s.gaze, 0);
}
/// The world's next picture, for the head and the gaze as they are now
void paint_next(State& s, const Tracking& t, const Pose& head, uint64_t now, const float look[4]) {
    const Paint paint = s.paint;
    if (!paint || s.stop) return;
    int slot;
    {
        std::lock_guard g(s.lock);
        if (!s.active || (slot = s.queue.reserve(head)) < 0) return;
        s.queue.slots[slot].read_us = now;
    }
    const uint64_t from = now_us();
    publish(slot, paint(slot, t, look));
    s.longest = std::max(s.longest, now_us() - from);
}

/// What the hands did, for the log of a play test: where each was as its button closed and what came of it, how fast a strike was, and how long the cameras did not see one
struct Diary {
    bool grip = false, lost = false;
    unsigned strikes = 0;
    uint64_t lost_at = 0;
    void tell(const char* name, const Hand& h, int sight, const Hands::Seen& seen, const Doing& d, const HandsPad& p, bool right, uint64_t now) {
        static int lines = 0;
        const bool closed = h.there && (h.buttons & kGrip), gone = h.there && !(h.tracked && h.seen);
        const uint32_t gear = p.gear & (right ? kTakeShield | kStowShield | kStowAll : kTakeSword | kStowSword | kStowThing);
        if (lines < 400 && d.playing && ((closed && !grip) || gear))
            lines++, ps5xr_log("%s hand closed %.2f beside, %.2f up, %.2f behind the eyes (sight %d, Link %#x, drawn %#x): %s", name, right ? seen.place[0] : -seen.place[0], seen.place[1], seen.place[2], sight, d.state, d.drawn,
                               gear & kStowAll ? "all put away" : gear & kTakeSword ? "takes the sword" : gear & kStowSword ? "puts the sword back" : gear & kTakeShield ? "takes the shield" :
                               gear & kStowShield ? "puts the shield back" : gear ? "puts back what it held" : p.buttons & kPadL2 ? "the shield is up" : p.buttons & kPadCross ? "takes hold" : "nothing");
        if (lines < 400 && seen.strikes > strikes) lines++, ps5xr_log("%s hand strikes, the blade at %.1f metres a second", name, seen.fast);
        if (gone && !lost) lost_at = now;
        if (lines < 400 && !gone && lost && h.there && now - lost_at > 200000)
            lines++, ps5xr_log("%s hand out of sight for %.1f s from %.2f beside, %.2f up, %.2f behind the eyes", name, (now - lost_at) * 1e-6, right ? was[0] : -was[0], was[1], was[2]);
        if (!gone) std::copy(seen.place, seen.place + 3, was);
        grip = closed, lost = gone, strikes = seen.strikes;
    }
private:
    float was[3]{};
};
/// The Sense controllers, once for each of the headset's frames: where they are from where the player looked ahead, and what that is to the game
void read_hands(State& s, const Centre& centre, bool good, const Tracking& t, uint64_t at, uint64_t now) {
    psvr2_poll();
    if (psvr2_take_recenter()) s.recentre = true;   // (the DualSense's Options, held for a second)
    Hand h[2];
    int sight[2]{-1, -1};
    for (int i = 0; i < 2; i++) {
        psvr2_controller c;
        psvr2_get_controller(i, at, &c);
        if (!c.connected) continue;
        sight[i] = c.sight;
        h[i].there = true, h[i].buttons = c.buttons, h[i].trigger = c.trigger, h[i].stick[0] = c.stick[0], h[i].stick[1] = c.stick[1];
        Pose room;
        std::memcpy(&room, &c.pose, sizeof room);
        if (!good || !c.tracked || !valid(room)) continue;
        float d[3];
        for (int k = 0; k < 3; k++) d[k] = room.pos[k] - centre.origin.pos[k];
        unrotate(centre.origin.quat, d, h[i].at.pos), relative_rotation(centre.origin.quat, room.quat, h[i].at.quat);
        h[i].tracked = true, h[i].seen = c.sight < 0 || c.sight >= 6;   // (6: its own sensors follow it, for a third of a second)
    }
    for (int i = 0; i < 2; i++)
        s.reach[i].update(h[i].there, h[i].tracked && h[i].seen, grip_of(h[i].at), h[i].trigger, h[i].buttons & kGrip, h[i].buttons || h[i].trigger > .1f || std::fabs(h[i].stick[0]) + std::fabs(h[i].stick[1]) > .2f, now);
    if (good) {
        for (int k = 0; k < 3; k++) s.hands_head.pos[k] = .5f * (t.eye[0][k] + t.eye[1][k]);
        std::copy(t.q[0], t.q[0] + 4, s.hands_head.quat);
    }
    const uint64_t doing = s.doing, said = s.doing_us, drawn = s.world_us;
    Doing d = doing_of(uint32_t(doing), uint32_t(doing >> 32));
    d.menu = s.menu, d.gestures = s.gestures;
    d.free = own_eyes() && arms_wanted() && s.reach[0].hand.there;   // (the blade is where the hand is: host/oot_blade.h)
    d.playing = !d.menu && !d.notes && said && drawn && now - std::min(now, said) < 300000 && now - std::min(now, drawn) < 300000;   // (not in the game's menus, texts on the large screen and cutscenes)
    const HandsPad p = s.hands.update(h, s.hands_head, d, now);
    static Diary diary[2];
    for (int i = 0; i < 2; i++) diary[i].tell(i ? "right" : "left", h[i], sight[i], s.hands.seen(i), d, p, i == 1, now);
    s.gear |= p.gear;
    {
        std::lock_guard g(s.lock);
        for (int i = 0; i < 2; i++) s.drawn_hands[i] = s.reach[i].hand;
        s.aim.update(s.drawn_hands, now);
        headset_hands& o = s.pad;
        o.buttons = p.buttons, o.l2 = p.l2, o.r2 = p.r2, o.motion = p.motion;
        std::copy(p.left, p.left + 2, o.left), std::copy(p.right, p.right + 2, o.right), std::copy(p.accel, p.accel + 3, o.accel), std::copy(p.gyro, p.gyro + 3, o.gyro);
    }
    if (p.present != (s.pad_us != 0)) ps5xr_log("%s", p.present ? "a Sense controller is switched on: it plays too" : "no Sense controller is switched on any more");
    s.pad_us = p.present ? now : 0;
    for (int i = 0; i < 2; i++) {   // (told again in time: the library ends each by itself)
        const float how = h[i].there ? std::max({p.feel[i], float(s.rumble), now < s.buzz_us[i] ? .75f : 0.f}) : 0;
        if (how == s.felt[i] && (!(how > 0) || now - s.felt_us[i] < 60000)) continue;
        s.felt[i] = how, s.felt_us[i] = now;
        psvr2_haptic(i, how, .12f);
    }
}

bool buffers_ready(State& s) {
    s.wanted = true;
    for (int i = 0; i < 100 && !s.given && !s.refused && !s.stop; i++) rest(50);
    return s.given && !s.stop;
}

/// The display from its start until the headset is taken off
void show(State& s, uint64_t& serial) {
    if (!buffers_ready(s)) return ps5xr_log("no memory for its pictures: the TV alone");
    if (psvr2_init_output() != 0) return ps5xr_log("its display and tracker did not start: the TV alone");
    psvr2_set_mirror(0);   // (the TV keeps the game's own picture)
    if (psvr2_output_start(kEyeW, kEyeH, s.memory, kBuffers, PSVR2_MODE_120_HALF) != 0 || psvr2_output_mode() != PSVR2_MODE_120_HALF)
        return ps5xr_log("its 120 Hz with 60 pictures did not start: the TV alone");
    psvr2_info info{};
    psvr2_get_info(&info);
    for (float a : info.fov)
        if (!(a > .05f && a < 5.f)) return ps5xr_log("its lenses' size is not known");
    const float left[4] = {info.fov[0], info.fov[1], info.fov[2], info.fov[3]}, right[4] = {info.fov[1], info.fov[0], info.fov[2], info.fov[3]};
    ps5xr_log("display on: %dx%d an eye, 120 Hz with 60 pictures", kEyeW, kEyeH);
    Centre centre;
    uint64_t checked = 0, last_new = 0;
    int errors = 0, lost = 0;
    unsigned frames = 0, fresh = 0, black = 0;
    bool was_black = false;
    while (!s.stop && !psvr2_exit_requested() && upscaler_ready()) {
        const uint64_t frame = ++serial, t0 = psvr2_now_us();
        if (t0 - checked > 100000) {
            checked = t0;
            if (psvr2_wear_sensor() <= 0) break;
        }
        uint64_t display = 0;
        if (psvr2_begin_frame(frame, &display) != 0) {
            if (++errors >= 5) { ps5xr_log("it takes no pictures any more"); break; }
            rest(8);
            continue;
        }
        errors = 0;
        const uint64_t now = psvr2_now_us();
        psvr2_pose pose{}, eye[2]{};
        // (for the frame after this one: a picture made now is shown then)
        const bool located = psvr2_head(std::min(display + 16667, now + 40000), &pose, eye, nullptr, nullptr) != 0;
        static_assert(sizeof(Pose) == sizeof(psvr2_pose));
        Pose head, eyes[2];
        std::memcpy(&head, &pose, sizeof head), std::memcpy(eyes, eye, sizeof eyes);
        Tracking t{};
        std::copy(info.fov, info.fov + 4, t.tangents);
        if (s.recentre.exchange(false)) centre.reset();
        const bool good = located && centre.update(head, eyes, t);
        read_hands(s, centre, good, t, std::min(display + 16667, now + 40000), now_us());
        Pose drawn{{0, 0, 0}, {0, 0, 0, 1}};
        if (located && valid(head)) drawn = head;
        int next = choose(s, good, t, head, frame, last_new, lost, drawn);
        if (!next && was_black) next = -1;   // (black is there already)
        if (next >= 0) {
            psvr2_pose p;
            std::memcpy(&p, &drawn, sizeof p);
            if (psvr2_submit(next, frame, display, &p, left, right) != 0) { ps5xr_log("a picture was refused"); break; }
            std::lock_guard g(s.lock);
            s.queue.shown(next, frame);
            was_black = !next;
        } else psvr2_repeat_frame(frame);
        float at[2], look[4];
        const bool sees = psvr2_gaze_tan(at, now) != 0;
        look_at(s, sees ? at : nullptr, now, false, look);
        if (good) paint_next(s, t, head, now_us(), look);
        fresh += next > 0, black += was_black;
        if (++frames % 600 == 0) {
            const float apart = 1.f - std::fabs(dot(t.q[0], t.q[1]) + t.q[0][3] * t.q[1][3]);   // (the eyes look the same way: world.comp counts on it)
            ps5xr_log("600 of its frames: %u new pictures, %u black%s; head at %.2f %.2f %.2f%s", fresh, black, age(s), t.eye[0][0], t.eye[0][1], t.eye[0][2],
                      apart > 1e-6f ? "; its eyes do NOT look the same way" : "");
            arms_report();
            fresh = black = 0;
        }
    }
}

void let_go(State& s, uint64_t serial) {
    s.pad_us = 0, s.hands = Hands{}, s.felt[0] = s.felt[1] = 0;
    {
        std::lock_guard g(s.lock);
        for (int i = 0; i < 2; i++) s.reach[i] = {}, s.drawn_hands[i] = {};
        set_active(s, false);
        s.queue.shown(0, serial);
    }
    psvr2_output_stop();
}

void run(State& s) {
#ifdef __PROSPERO__
    {   // (what the console knows of this title: without 0x400 the headset library refuses it)
        alignas(16) uint8_t info[256]{};
        size_t size = 0x58;
        int name[4] = {CTL_KERN, KERN_PROC, 0x23, getpid()};
        uint32_t can = 0;
        const int asked = sysctl(name, 4, info, &size, nullptr, 0);
        if (asked == 0 && size >= 0x50) std::memcpy(&can, info + 0x4c, 4);
        ps5xr_log("this title %s use a headset (%d, %zu bytes, %#x)", can & 0x400 ? "may" : "may NOT", asked, size, can);
        if (!(can & 0x400)) return;
    }
#endif
    psvr2_set_dualsense(0);   // (the game has the controller)
    uint64_t serial = 0;
    int was = -2, ready = 0, open = 0;
    while (!s.stop) {
#ifdef __PROSPERO__
        if (!upscaler_ready()) {
            ps5xr_log("native upscaler unavailable: VR stays off, TV alone");
            return;
        }
#endif
        if (!open) {   // (while it is open its own answers say whether it is still there)
            const int there = connected();
            if (there != was) ps5xr_log("%s", there > 0 ? "a PS VR2 is connected" : there ? "the USB devices cannot be read: the TV alone" : "no PS VR2 is connected");
            was = there;
            if (there < 0) return;
            if (!there) { for (int i = 0; i < 20 && !s.stop; i++) rest(100); continue; }
        }
        const int worn = psvr2_wear_sensor();
        open = worn >= 0;
        ready = worn > 0 ? ready + 1 : 0;
        if (worn < 0) psvr2_shutdown();
        if (ready >= 2) {
            show(s, serial);
            let_go(s, serial);
            ready = 0;
            if (s.stop) break;
            if (psvr2_wear_sensor() != 0) {   // (not taken off: it went away, or did not start. Begun anew, a while later)
                psvr2_shutdown();
                open = 0;
                for (int i = 0; i < 40 && !s.stop; i++) rest(100);
            }
        }
        for (int i = 0; i < (worn < 0 ? 30 : 2) && !s.stop; i++) rest(100);
    }
}

void write_eyes(const State& s, int slot, unsigned n) {   // (a quarter of the pixels, as a PPM)
    const char* folder = getenv("HOS_HEADSET_SHOTS");
    if (!folder || !*folder || slot <= 0) return;
    constexpr int w = kEyeW, h = kEyeH / 2;
    std::vector<uint8_t> out(size_t(w) * h * 3);
    const auto* px = static_cast<const uint32_t*>(s.memory[slot]);
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            const uint32_t c = px[size_t(y) * 2 * 2 * kEyeW + x * 2];
            uint8_t* o = &out[(size_t(y) * w + x) * 3];
            o[0] = uint8_t(c), o[1] = uint8_t(c >> 8), o[2] = uint8_t(c >> 16);
        }
    char path[256];
    snprintf(path, sizeof path, "%s/eyes_%u.ppm", folder, n);
    if (FILE* f = fopen(path, "wb")) {
        fprintf(f, "P6\n%d %d\n255\n", w, h);
        fwrite(out.data(), 1, out.size(), f);
        fclose(f);
        ps5xr_log("test: %s", path);
    }
}

#ifdef __PROSPERO__
extern "C" int scePthreadGetprio(pthread_t, int*) __attribute__((weak));   // (libkernel)
extern "C" int scePthreadSetprio(pthread_t, int) __attribute__((weak));
#endif
/// This thread before the game's (as the submits' and the display's are, gpu/vk/vk_replay.cpp): it sleeps nearly all the time, and what it is late with is felt.
/// HOS_HEADSET_PRIORITY=0: as the others
int priority_was = 0;   // (0: not changed)
void before_the_game() {
#ifdef __PROSPERO__
    const char* e = getenv("HOS_HEADSET_PRIORITY");
    int was = 0;
    if ((e && *e && !atoi(e)) || !scePthreadGetprio || !scePthreadSetprio || scePthreadGetprio(pthread_self(), &was) != 0) return;
    ps5xr_log("its thread goes before the game's: priority %d to %d (%d)", was, std::max(256, was - 64), scePthreadSetprio(pthread_self(), std::max(256, was - 64)));
    priority_was = was;
#endif
}

/// A thread the headset's own one made has its priority too: back to the game's
void as_the_game() {
#ifdef __PROSPERO__
    if (priority_was) scePthreadSetprio(pthread_self(), priority_was);
#endif
}

/// HOS_HEADSET_TEST: a head that looks to both sides, 60 times a second; its eyes a little further than it
void pretend(State& s) {
    const int kind = atoi(getenv("HOS_HEADSET_TEST"));
    const bool turns = kind == 2;
    ps5xr_log("test: a head of our own, no headset is used");
    if (!buffers_ready(s)) return ps5xr_log("test: no memory for its pictures");
    Centre centre;
    uint64_t last_new = 0, serial = 0;
    int lost = 0;
    unsigned fresh = 0, late = 0, shots = 0, step = 1;
    uint64_t shot_at = 240, said_at = 600;
    Pace pace;
    while (!s.stop && upscaler_ready()) {
        const uint64_t frame = serial += step;
        if (kind == 3) {   // (half a minute each: on the table, worn, worn with the other view)
            static uint64_t was = 0;
            const uint64_t part = frame / 1800 % 3;
            if (part != was && part != 1) s.other_view = true;
            if (part != was) ps5xr_log("test: %s", part == 0 ? "taken off" : part == 1 ? "put on" : "the other view");
            was = part;
            if (!part) {
                { std::lock_guard g(s.lock); set_active(s, false), s.queue.shown(0, frame); }
                step = 1, pace = Pace{};
                std::this_thread::sleep_for(std::chrono::microseconds(16667));
                continue;
            }
        }
        const float a = frame < 60 ? 0.f : .3f * std::sin(float(frame - 60) / 90.f), sy = std::sin(a), cy = std::cos(a);
        const Pose head{{0, 1.5f, 0}, {0, std::sin(a / 2), 0, std::cos(a / 2)}};
        const Pose eyes[2] = {{{-.032f * cy, 1.5f, .032f * sy}, {head.quat[0], head.quat[1], head.quat[2], head.quat[3]}},
                              {{.032f * cy, 1.5f, -.032f * sy}, {head.quat[0], head.quat[1], head.quat[2], head.quat[3]}}};
        Tracking t{};
        const float lens[4] = {1.84f, .95f, 1.33f, 1.33f};
        std::copy(lens, lens + 4, t.tangents);
        Pose drawn{};
        const bool good = centre.update(head, eyes, t);
        const int next = choose(s, good, t, head, frame, last_new, lost, drawn);
        if (next >= 0) {
            std::lock_guard g(s.lock);
            s.queue.shown(next, frame);
            if (next && frame >= shot_at && !s.queue.kept) {   // (by a thread of its own: the console's memory for the graphics chip is slow to read)
                shot_at = frame + 240, s.queue.kept = next;
                std::thread([&s, next, n = ++shots] {
                    as_the_game();
                    write_eyes(s, next, n);
                    std::lock_guard k(s.lock);
                    s.queue.kept = 0;
                }).detach();
            }
        }
        float at_eyes[2] = {-a, 0}, look[4];
        look_at(s, at_eyes, now_us(), turns && frame / 600 % 2, look);
        if (good) paint_next(s, t, head, now_us(), look);
        fresh += next > 0;
        if (frame >= said_at) {
            ps5xr_log("test: %llu frames: %u new pictures%s; %u frames went by while one was made", (unsigned long long)(frame + 600 - said_at), fresh, age(s), late);
            said_at = frame + 600, fresh = late = 0;
        }
        const uint64_t now = now_us();
        step = pace.next(now), late += step - 1;
        std::this_thread::sleep_for(std::chrono::microseconds(pace.at - now));
    }
}

}   // namespace

bool enabled() {
    static const bool on = [] { const char* e = getenv("HOS_HEADSET"); return !e || !*e || atoi(e) != 0; }();
    return on;
}
void start() {
    State& s = state();
    if (!enabled() || s.started.load(std::memory_order_relaxed)) return;
    if (!upscaler_available()) {
        static std::atomic<bool> told{false};
        if (!told.exchange(true, std::memory_order_relaxed))
            ps5xr_log("VR disabled: the model's native upscaler (QSSR on Base, PSSR on Pro) is unavailable; TV alone");
        return;
    }
    if (!upscaler_ready()) return;   // (first successful native-upscaled frame not yet drawn: try again next present)
    if (s.started.exchange(true)) return;
    std::thread([&s] {
        { std::lock_guard g(s.lock); s.thread = std::this_thread::get_id(); }
        before_the_game();
        const char* test = getenv("HOS_HEADSET_TEST");
        if (test && atoi(test)) pretend(s);
        else run(s), psvr2_shutdown();
        { std::lock_guard g(s.lock); set_active(s, false); }
        s.finished = true;
    }).detach();
}
void stop() {
    State& s = state();
    s.stop = true;
    if (!s.started) return;
    { std::lock_guard g(s.lock); if (s.thread == std::this_thread::get_id()) return; }
    for (int i = 0; i < 300 && !s.finished; i++) std::this_thread::sleep_for(std::chrono::milliseconds(10));
}
bool active() { return state().active && !state().stop; }
bool wants_buffers() { State& s = state(); return s.wanted && !s.given && !s.refused; }
void give_buffers(void* const* addresses, const uint64_t* marks) {
    State& s = state();
    if (!addresses || !marks) { s.refused = true; return; }
    std::copy(addresses, addresses + kBuffers, s.memory);
    s.marks = marks;
    s.given = true;
}
int acquire(Tracking* t) {
    State& s = state();
    if (!s.active || s.stop || !s.given) return -1;
    std::lock_guard g(s.lock);
    if (!s.active) return -1;
    *t = s.view;
    return s.queue.reserve(s.device);
}
uint64_t next_number() { return ++state().number; }
void first_person(bool on) { state().first = on; }
void turning(float smooth) { state().smooth = smooth; }
void hands(bool gestures, bool menu) { state().gestures = gestures, state().menu = menu; }
bool view_asked() { return state().other_view.exchange(false); }
bool own_eyes() {
    const State& s = state();
    const uint64_t at = s.first_us.load(std::memory_order_relaxed);
    return at && s.first && now_us() - at < 300000;
}
bool first_arms() {
    const uint64_t at = state().arms_us.load(std::memory_order_relaxed);
    return at && now_us() - std::min(now_us(), at) < 300000;
}
bool is_link(const float place[3]) {
    State& s = state();
    std::lock_guard g(s.lock);
    float far = 0;
    for (int i = 0; i < 3; i++) far += (place[i] - s.link.place[i]) * (place[i] - s.link.place[i]);
    return far < 1.5f * 1.5f;   // (NaN: no)
}
void paint_with(Paint paint) { state().paint = paint; }
bool find(const float projection[16], const float view_projection[16], Sample* out) {
    State& s = state();
    std::lock_guard g(s.lock);
    float best = kSame;
    uint64_t id = 0;
    for (const Sample& x : s.samples) {
        if (!x.id) continue;
        const float d = drawn_with(projection, view_projection, x.view);
        if (d < best - 1e-5f || (d < best + 1e-5f && x.id > id)) best = std::min(best, d), id = x.id, *out = x;   // (a head and a camera that stand still: the newest)
    }
    return id != 0;
}
void publish(int slot, uint64_t serial) {
    State& s = state();
    std::lock_guard g(s.lock);
    s.queue.publish(slot, serial);
}

}   // namespace headset

/// host/hos_main.c hos_oot_free_view: the gameplay camera at eye, looking at `at`; view: its matrix with the head in it, or 0: as the game made it
extern "C" int hos_headset_world(const float eye[3], const float at[3], float view[12]) {
    using namespace headset;
    if (!world_wanted() || !active()) return 0;
    State& s = state();
    std::lock_guard g(s.lock);
    if (!s.active) return 0;
    Sample x{s.written + 1, now_us(), s.view, s.device};
    float own_eye[3], own_at[3];
    s.camera_yaw = std::atan2(eye[0] - at[0], eye[2] - at[2]), s.camera_up = std::atan2(at[1] - eye[1], std::hypot(eye[0] - at[0], eye[2] - at[2]));
    const bool first = s.first && s.link.at_us && x.at_us - s.link.at_us < 300000;   // (while he aims too: the game's camera is then its aim alone)
    if (first) {
        static const float forced = [] { const char* e = getenv("HOS_HEADSET_TURN"); return e && *e ? float(atof(e)) : -1.f; }();
        const float smooth = s.smooth, step = forced >= 0 ? forced : smooth > 0 ? 0.f : 30.f;
        s.heading.update(s.camera_yaw, x.at_us, s.stick, s.held, step * .017453293f, (smooth > 0 ? smooth : 120.f) * .017453293f);
        first_person(s.link, s.heading.yaw, own_eye, own_at), eye = own_eye, at = own_at;
    }
    if (!world_view(eye, at, x.t, x.view)) return 0;
    s.first_us = first ? x.at_us : 0;
    x.arms = first && arms_wanted();
    if (x.arms) {
        x.stance = stance_of(own_eye, s.heading.yaw, x.t, s.drawn_hands, s.link.child), x.drawn = doing_of(0, uint32_t(s.doing >> 32)).drawn;
        std::copy(s.link.place, s.link.place + 3, x.feet), s.arms_us = x.at_us;
    }
    if (first && s.link.aims && (doing_of(0, uint32_t(s.doing >> 32)).drawn & (kHeld | kRanged))) {   // (what he shoots or throws goes along it: world.comp draws it)
        float from[3], way[3];
        s.aim.ray(stance_of(own_eye, s.heading.yaw, x.t, s.drawn_hands, s.link.child), from, way), x.aims = true;
        for (int i = 0; i < 3; i++) {
            x.aim[i] = x.view[i * 4 + 3], x.aim[3 + i] = 0;
            for (int k = 0; k < 3; k++) x.aim[i] += x.view[i * 4 + k] * from[k], x.aim[3 + i] += x.view[i * 4 + k] * way[k];
        }
    }
    std::copy(x.view, x.view + 12, view);
    s.samples[++s.written % 16] = x;
    s.world_us = x.at_us;
    return 1;
}
/// The gameplay camera's lens then: its angle from top to bottom, and how much wider it is than high; 0: the game's own
extern "C" float hos_headset_lens(float* angle) {
    using namespace headset;
    State& s = state();
    if (!world_wanted() || !active()) return 0;
    std::lock_guard g(s.lock);
    const Lens l = lens_of(s.view.tangents);
    if (!s.active || !(l.y > .1f)) return 0;
    *angle = 2.f * std::atan(l.y);
    return l.x / l.y;
}
/// host/ps5/platform.c pad_poll: the left stick (right and forward are more), while the world is drawn for the head
extern "C" void hos_headset_stick(float* x, float* y, int) {
    using namespace headset;
    State& s = state();
    const uint64_t at = s.world_us;
    if (!at || !active() || now_us() - at > 100000) return;
    std::lock_guard g(s.lock);
    if (!s.first_us) turn_stick(yaw_of(s.samples[s.written % 16].t.q[0]), x, y);   // (from Link's eyes forward is where the player looks)
    s.game_stick[0] = *x, s.game_stick[1] = *y;
}
/// Whether Link's place is wanted (hos_headset_link), and the player's: his feet, a child or not, whether he aims
extern "C" int hos_headset_first(void) { return (headset::state().first || headset::state().pad_us || headset::testing()) && headset::world_wanted() && headset::active(); }
/// What he does, for the player's hands (host/headset_hooks.h); what they want with what he has drawn: once; and the pad that they are (host/headset_hands.h)
extern "C" void hos_headset_doing(uint32_t state, uint32_t drawn) {
    headset::State& s = headset::state();
    s.doing = uint64_t(drawn) << 32 | state, s.doing_us = headset::now_us();
}
extern "C" uint32_t hos_headset_gear(void) { return headset::state().gear.exchange(0); }
/// Whether the picture is from Link's eyes now
extern "C" int hos_headset_eyes(void) { return headset::active() && headset::own_eyes(); }
extern "C" int hos_headset_hands(headset_hands* h) {
    using namespace headset;
    State& s = state();
    const uint64_t at = s.pad_us;
    if (!at || now_us() - std::min(now_us(), at) > 200000) return 0;
    std::lock_guard g(s.lock);
    *h = s.pad;
    return 1;
}
extern "C" void hos_headset_rumble(float how) { headset::state().rumble = how > 0 ? std::min(how, 1.f) : 0.f; }
extern "C" void hos_headset_link(const float place[3], int child, int aims) {
    using namespace headset;
    State& s = state();
    if (!std::isfinite(place[0]) || !std::isfinite(place[1]) || !std::isfinite(place[2])) return;
    std::lock_guard g(s.lock);
    std::copy(place, place + 3, s.link.place);
    s.link.child = child != 0, s.link.aims = aims != 0, s.link.at_us = now_us();
    if (float to; testing() && s.walk.step(place, s.link.at_us, &to)) {
        const float* v = s.samples[s.written % 16].view;
        const auto degrees = [&](float yaw) { return std::remainder(yaw, 6.2831853f) * 57.29578f; };
        ps5xr_log("test: Link goes to %.0f degrees: %.0f from the game's camera, %.0f from the picture's; the stick was %.2f right, %.2f ahead", degrees(to), degrees(to - s.camera_yaw),
                  degrees(to - std::atan2(v[8], v[10])), s.game_stick[0], s.game_stick[1]);
    }
}
/// The player in the world at this moment, in first person; s.lock is held
namespace headset {
static Stance standing(State& s) {
    float eye[3], at[3];
    first_person(s.link, s.heading.yaw, eye, at);
    return stance_of(eye, s.heading.yaw, s.view, s.drawn_hands, s.link.child);
}
}
/// What the game's side gets of the player's hands then, and of what they aim at (host/headset_hooks.h)
extern "C" int hos_headset_hold(int side, headset_hold* h) {
    using namespace headset;
    State& s = state();
    if (!active() || !own_eyes() || !arms_wanted() || side < 0 || side > 1) return 0;
    std::lock_guard g(s.lock);
    const Pose& room = s.drawn_hands[side].at;
    if (!s.active || !s.drawn_hands[side].there) return 0;
    const Pose at = standing(s).hand[side].at;
    std::copy(at.pos, at.pos + 3, h->pos), std::copy(at.quat, at.quat + 4, h->quat), std::copy(room.pos, room.pos + 3, h->room_pos), std::copy(room.quat, room.quat + 4, h->room_quat);
    h->guard = s.pad.l2 > .3f;
    return 1;
}
extern "C" int hos_headset_aim(float from[3], float way[3]) {
    using namespace headset;
    State& s = state();
    if (!active() || !own_eyes()) return 0;
    std::lock_guard g(s.lock);
    if (!s.active) return 0;
    s.aim.ray(standing(s), from, way);
    return s.drawn_hands[0].there ? 2 : 1;
}
extern "C" int hos_headset_gestures(void) {
    const headset::State& s = headset::state();
    const uint64_t at = s.pad_us, now = headset::now_us();
    return at && s.gestures && headset::active() && now - std::min(now, at) < 1000000;
}
extern "C" void hos_headset_buzz(int side) { if (side == 0 || side == 1) headset::state().buzz_us[side] = headset::now_us() + 50000; }
/// The right stick (right and up are more): in first person it turns the player and the game does not get it, but while Link aims the one that brings its aim
/// to the player's. lock: ZL is held
extern "C" void hos_headset_look(float* x, float* y, int lock) {
    using namespace headset;
    State& s = state();
    const uint64_t at = s.first_us;
    const bool ours = at && active() && now_us() - at < 100000;
    s.stick = ours ? *x : 0.f, s.held = ours && lock;
    if (!ours) return;
    *x = *y = 0;
    std::lock_guard g(s.lock);
    if (!s.link.aims) return;
    float from[3], way[3], out[2];
    s.aim.ray(standing(s), from, way);
    const float is[2] = {-s.camera_yaw, s.camera_up}, want[2] = {-std::atan2(-way[0], -way[2]), std::asin(std::clamp(way[1], -1.f, 1.f))};
    s.steer.step(is, want, now_us(), out), *x = out[0], *y = out[1];
}
/// host/ps5/win32_ps5.c hos_ps5_exit
extern "C" void hos_headset_stop(void) { headset::stop(); }
/// host/ps5/picture_mode.c, at the start: 1 one is connected (or a test has its own), 0 none, -1 not known. The headset library is not called
extern "C" int hos_headset_connected(void) {
    if (!headset::enabled() || !headset::upscaler_available()) return 0;
    const char* test = getenv("HOS_HEADSET_TEST");
    return test && atoi(test) ? 1 : headset::connected();
}
/// host/ps5/platform.c pad_poll: both sticks pressed or not. A press puts the screen in front of the player again; held, it is the other view
extern "C" void hos_headset_sticks(int both) {
    static std::atomic<uint64_t> since{0};   // (0: not pressed; 1: this press has had its other view)
    if (!both || !headset::active()) return void(since = 0);
    const uint64_t now = headset::now_us(), at = since;
    if (!at) since = std::max<uint64_t>(now, 2), headset::state().recentre = true;
    else if (at > 1 && now > at + 700000) since = 1, headset::state().other_view = true;
}
#endif
