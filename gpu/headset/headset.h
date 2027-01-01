// SPDX-License-Identifier: GPL-3.0-or-later
// The PS VR2 (docs/headset.md). One thread of its own talks to the headset (session.cpp, through third_party/psvr2); the presenter
// (present.cpp) draws a picture for it when it asks for one. Here: what both share, and all of it that a PC can test
// (tests/test_headset.py). Centre and Queue come from the Star Fox port's session (GPL-3.0), changed for a screen that stands still.
//
// Places are in metres, x right, y up, z towards the player, as the headset gives them.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace headset {

constexpr int kEyeW = 1920, kEyeH = 2160;   // (one eye's picture; both side by side in one buffer)
constexpr int kBuffers = 6;                 // (0 stays black; one shown, two on their way out, one waiting for the GPU, one drawn)

struct Pose { float pos[3], quat[4]; };
/// Both eyes as seen from the place the player looked ahead from when the headset was put on
struct Tracking { float q[2][4], eye[2][4], tangents[4]; };   // (tangents: outside, inside, up, down)
struct Screen { float distance, half_w, half_h; };
/// 75 degrees wide: inside both lenses' inner side, so each eye sees all of it when looking at its middle
constexpr Screen kScreen{2.2f, 1.7f, 1.7f * 9 / 16};

inline float dot(const float* a, const float* b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
inline bool valid(const Pose& p) {
    float n = 0;
    for (float a : p.quat) n += a * a;
    for (float a : p.pos)
        if (!(a >= -100.f && a <= 100.f)) return false;
    return n > .98f && n < 1.02f;
}
inline void rotate(const float* q, const float* p, float* r) {
    for (int i = 0; i < 3; i++) {
        const int j = (i + 1) % 3, k = (i + 2) % 3;
        r[i] = p[i] + 2.f * (q[i] * dot(q, p) - p[i] * dot(q, q) + q[3] * (q[j] * p[k] - q[k] * p[j]));
    }
}
inline void unrotate(const float* q, const float* p, float* r) {
    const float back[4] = {-q[0], -q[1], -q[2], q[3]};
    rotate(back, p, r);
}
/// inverse(a) * b
inline void relative_rotation(const float* a, const float* b, float* q) {
    for (int i = 0; i < 3; i++) {
        const int j = (i + 1) % 3, k = (i + 2) % 3;
        q[i] = a[3] * b[i] - b[3] * a[i] - a[j] * b[k] + a[k] * b[j];
    }
    q[3] = a[3] * b[3] + dot(a, b);
}

/// Where "ahead" is: taken once the head has been still for a moment. Only which way it is turned, not how it is tilted, so the
/// screen stands upright whatever the head did while the headset went on
struct Centre {
    Pose origin{}, before{};
    unsigned steady = 0;
    bool centred = false;
    void reset() { centred = false, steady = 0; }
    bool update(const Pose& head, const Pose (&eyes)[2], Tracking& out) {
        if (!valid(head) || !valid(eyes[0]) || !valid(eyes[1])) return steady = 0, false;
        float mid[3], gap[3];
        for (int i = 0; i < 3; i++) mid[i] = .5f * (eyes[0].pos[i] + eyes[1].pos[i]), gap[i] = eyes[1].pos[i] - eyes[0].pos[i];
        if (!(dot(gap, gap) > .04f * .04f && dot(gap, gap) < .085f * .085f)) return steady = 0, false;
        if (!centred) {
            float moved[3];
            for (int i = 0; i < 3; i++) moved[i] = mid[i] - before.pos[i];
            const float c = dot(before.quat, head.quat) + before.quat[3] * head.quat[3];
            steady = dot(moved, moved) < .0001f && c * c > .9997f ? steady + 1 : 0;
            before = head;
            std::copy(mid, mid + 3, before.pos);
            const float n = std::sqrt(head.quat[1] * head.quat[1] + head.quat[3] * head.quat[3]);
            if (steady < 5 || n < .2f) return false;   // (n: looking straight up or down there is no "ahead")
            origin = {{mid[0], mid[1], mid[2]}, {0, head.quat[1] / n, 0, head.quat[3] / n}};
            centred = true;
        }
        for (int e = 0; e < 2; e++) {
            relative_rotation(origin.quat, eyes[e].quat, out.q[e]);
            float d[3];
            for (int i = 0; i < 3; i++) d[i] = eyes[e].pos[i] - origin.pos[i];
            unrotate(origin.quat, d, out.eye[e]);
            out.eye[e][3] = 0;
        }
        return true;
    }
};

/// The place on the screen (0..1, from its top left) seen at (x, y) of eye e's picture (0..1); false: beside it. screen.comp does the same
inline bool screen_at(const Tracking& t, const Screen& s, int e, float x, float y, float* u, float* v) {
    const float left = e ? t.tangents[1] : t.tangents[0], right = e ? t.tangents[0] : t.tangents[1];
    const float ray[3] = {-left + x * (left + right), t.tangents[2] - y * (t.tangents[2] + t.tangents[3]), -1.f};
    float d[3];
    rotate(t.q[e], ray, d);
    if (d[2] > -1e-4f) return false;
    const float k = (-s.distance - t.eye[e][2]) / d[2];
    if (k <= 0) return false;
    *u = .5f + .5f * (t.eye[e][0] + k * d[0]) / s.half_w;
    *v = .5f - .5f * (t.eye[e][1] + k * d[1]) / s.half_h;
    return *u >= 0 && *u <= 1 && *v >= 0 && *v <= 1;
}

/// The pictures on their way to the headset. A picture is finished when the GPU has written its number into the buffer's mark
struct Queue {
    enum Status { Free, Recording, Pending, Visible, Cooling };
    struct Slot { Status status = Free; uint64_t value = 0, epoch = 0; Pose device{}; uint64_t read_us = 0; unsigned looks = 0; };   // (read_us: world.h Sample::at_us)
    Slot slots[kBuffers]{};
    uint64_t epoch = 1;
    int displaying = 0;
    int kept = 0;   // (this one is being read by somebody else: not drawn over until that is 0 again)
    struct Fate { unsigned after[4]{}, passed = 0, none = 0; } fate;   // (for the log: finished at the 1st, 2nd, 3rd look or later; passed by a newer one; no place free)
    /// Those the GPU has not finished in 60 looks, a second
    int stuck() const {
        int n = 0;
        for (const Slot& s : slots) n += s.status == Pending && s.looks > 60;
        return n;
    }
    int reserve(const Pose& pose) {
        for (int i = 1; i < kBuffers; i++)
            if (slots[i].status == Free) return slots[i] = {Recording, 0, epoch, pose, 0, 0}, i;
        return fate.none++, -1;
    }
    void publish(int i, uint64_t serial) {
        if (i <= 0 || i >= kBuffers || slots[i].status != Recording) return;
        slots[i].value = serial;
        slots[i].status = serial ? Pending : Free;
    }
    int latest(const uint64_t* marks, uint64_t tick) {
        int best = -1;
        for (int i = 1; i < kBuffers; i++) {
            Slot& s = slots[i];
            if (s.status == Cooling && s.value <= tick && i != kept) s.status = Free;
            if (s.status != Pending) continue;
            if (__atomic_load_n(&marks[i], __ATOMIC_ACQUIRE) != s.value) { s.looks++; continue; }
            fate.after[std::min(s.looks, 3u)]++;
            if (s.epoch != epoch) { s.status = Free; continue; }
            fate.passed += best > 0;
            if (best < 0 || s.value > slots[best].value) {
                if (best > 0) slots[best].status = Free;
                best = i;
            } else s.status = Free;
        }
        return best;
    }
    void shown(int i, uint64_t tick) {
        if (displaying > 0 && displaying != i) slots[displaying].status = Cooling, slots[displaying].value = tick + 2;
        displaying = i;
        if (i > 0) slots[i].status = Visible;
    }
};

/// 60 frames a second by the clock, for the pretended headset: the next one's time, and how many went by since the last (1: in time)
struct Pace {
    uint64_t at = 0;
    unsigned next(uint64_t now_us) {
        if (!at) at = now_us;
        unsigned n = 1;
        for (at += 16667; at <= now_us; at += 16667) n++;
        return n;
    }
};

/// A USB device descriptor's maker and product: Sony's PS VR2
inline bool usb_is_headset(const uint8_t (&d)[18]) { return (d[8] | d[9] << 8) == 0x054c && (d[10] | d[11] << 8) == 0x0cde; }

// ---- the session (session.cpp)
bool enabled();         ///< HOS_HEADSET is not 0
void start();           ///< the headset's thread, once
void stop();            ///< before the title closes: the headset is let go
bool active();          ///< a picture is wanted: on a head, and its place is known
bool wants_buffers();   ///< somebody put it on for the first time
void give_buffers(void* const* addresses, const uint64_t* marks);   ///< (addresses null: they could not be made: the TV alone)
int acquire(Tracking* t);   ///< a buffer to draw in and the eyes to draw it for; -1: none wanted now
void publish(int slot, uint64_t serial);   ///< its commands are on their way (serial 0: they are not)
uint64_t next_number();     ///< a picture's number: more than every one before it, whoever made that
/// The world round the player is drawn for the head on the headset's own thread, each of its frames, whatever the game is doing: paint records
/// and sends off the picture in `slot`, for the eyes at `now`, and returns its number; 0: there is no world now, or no room. look: where it is
/// to be sharp (third_party/psvr2/gaze.h gaze_cone_at: how much is dot(look.xyz, direction, to the front and of length 1) - look.w, 0 to 1)
using Paint = uint64_t (*)(int slot, const Tracking& now, const float look[4]);
/// From Link's eyes, or (false) the game's place behind him. Any thread, at any time
void first_person(bool on);
/// How the right stick turns the player there: 0 in steps of 30 degrees, else smoothly as long as it is held, at most so many degrees a second. As above
void turning(float smooth);
/// The Sense controllers (hands.h): whether the player's hands press buttons by what they do, and whether our settings menu is open. As above
void hands(bool gestures, bool menu);
/// The player asked for the other view, both sticks held (once for each time)
bool view_asked();
/// Whether the world is drawn from Link's eyes at this moment (not while he aims or in a cutscene), and whether something that stands at `place` is his.
/// The renderer's: any thread, at every draw
bool own_eyes();
bool is_link(const float place[3]);
void paint_with(Paint paint);

}   // namespace headset
