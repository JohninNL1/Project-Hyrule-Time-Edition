// SPDX-License-Identifier: GPL-3.0-or-later
// The world round the player (docs/headset.md): the head turns and moves the game's own camera behind Link, before the game decides what
// to draw. The picture it draws then is one wide one, from between the eyes; both eyes are made from it and its depth (world.comp). Here:
// everything of it that a PC can test (tests/test_headset.py). What the head does to the camera is after LongshotVR's view_host.c
// (GPL-3.0), changed: the horizon stays level.
#pragma once
#include "arms.h"
#include "headset.h"

namespace headset {

/// Half the picture's width and height at a distance of 1
struct Lens { float x = 0, y = 0; };
/// One picture for both eyes, so as wide to both sides as the outer side of an eye
inline Lens lens_of(const float tangents[4]) {
    return {1.01f * std::max(tangents[0], tangents[1]), 1.01f * std::max(tangents[2], tangents[3])};
}

inline void middle(const Tracking& t, float* p) {
    for (int i = 0; i < 3; i++) p[i] = .5f * (t.eye[0][i] + t.eye[1][i]);
}
/// To the left is more
inline float yaw_of(const float* q) {
    const float ahead[3] = {0, 0, -1};
    float d[3];
    rotate(q, ahead, d);
    return std::atan2(-d[0], -d[2]);
}
inline float pitch_of(const float* q) {
    const float ahead[3] = {0, 0, -1};
    float d[3];
    rotate(q, ahead, d);
    return std::asin(std::clamp(d[1], -1.f, 1.f));
}

constexpr float kLevel = .34906585f;   // (20 degrees)
/// The view (3 rows of 4: right, up, back) from the game's camera at eye, looking at `at`, with the player's head in it. The player's floor
/// stays level: of the camera's look only the direction is followed, and up or down what is past 20 degrees (a ledge, aiming high).
/// 1 metre is 1 metre. False, and nothing written: it looks straight up or down
inline bool world_view(const float eye[3], const float at[3], const Tracking& t, float view[12]) {
    const float back[3] = {eye[0] - at[0], eye[1] - at[1], eye[2] - at[2]};
    const float flat = std::hypot(back[0], back[2]), all = std::hypot(flat, back[1]);
    if (!(all > 1e-4f && all < 1e6f) || !(flat > .02f * all)) return false;
    const float s = back[0] / flat, c = back[2] / flat, down = std::atan2(back[1], flat);
    const float kept = down > kLevel ? down - kLevel : down < -kLevel ? down + kLevel : 0.f, sp = std::sin(kept), cp = std::cos(kept);
    const float axes[3][3] = {{c, 0, -s}, {-sp * s, cp, -sp * c}, {cp * s, sp, cp * c}};   // (right, up, back)
    const auto world = [&](const float* v, float* r) {
        for (int i = 0; i < 3; i++) r[i] = axes[0][i] * v[0] + axes[1][i] * v[1] + axes[2][i] * v[2];
    };
    float mid[3], place[3];
    middle(t, mid), world(mid, place);
    for (int i = 0; i < 3; i++) place[i] += eye[i];
    for (int row = 0; row < 3; row++) {
        const float unit[3] = {float(row == 0), float(row == 1), float(row == 2)};
        float turned[3];
        rotate(t.q[0], unit, turned), world(turned, view + row * 4);
        view[row * 4 + 3] = -dot(view + row * 4, place);
    }
    return true;
}

// ---- first person: the same picture, from Link's eyes. (His height, and that the room keeps a direction of its own, are after LongshotVR.)
/// Link as the game moved him last: his feet, whether he is a child, and whether he aims (the game's camera is then its own aim, which Steer below brings to the player's)
struct Link { float place[3]{}; bool child = true, aims = false; uint64_t at_us = 0; };
constexpr float kFace = .10f;   // (so far before the middle of his head)
/// A camera at his eyes, for world_view; yaw: Heading's
inline void first_person(const Link& l, float yaw, float eye[3], float at[3]) {
    const float back[3] = {std::sin(yaw), 0, std::cos(yaw)};
    for (int i = 0; i < 3; i++) eye[i] = l.place[i] - kFace * back[i];
    eye[1] += l.child ? 1.25f : 1.6f;
    for (int i = 0; i < 3; i++) at[i] = eye[i] - back[i];
}
/// Link's face, eyes, brows, teeth and hair, by the bytes of their points (after LongshotVR's rig::head_shape; game version 1.1.1): seen from his own
/// eyes they would hang in the picture
constexpr bool head_points(uint64_t bytes) {
    switch (bytes) {
    case 229440: case 18228: case 25284: case 10836: case 110880: case 40032: case 12276: case 18324: case 32544: case 2912496:   // (adult)
    case 1577752: case 207360: case 38400: case 7904: case 7704: case 12456: case 12672: case 14924: case 14420: case 94824: case 30688:   // (child)
        return true;
    }
    return false;
}
/// Which way Link goes, for a test's log: at most every quarter of a second, when he went somewhere on his own feet
struct Walk {
    float from[3]{};
    uint64_t at_us = 0;
    bool step(const float place[3], uint64_t now_us, float* yaw) {
        if (at_us && now_us - at_us < 250000) return false;
        const float x = place[0] - from[0], z = place[2] - from[2], far = std::hypot(x, z);
        const bool before = at_us != 0;
        std::copy(place, place + 3, from), at_us = now_us;
        if (!before || far < .2f || far > 5.f) return false;
        *yaw = std::atan2(-x, -z);
        return true;
    }
};
/// Which way the player's room is turned in the world, to the left is more. The game's camera swings round behind Link as he walks, which nobody's head
/// should do: it gives the direction at the start and after a gap (a cutscene, a load). Then the right stick turns it, a step for each push or
/// (step 0) as long as it is held, `speed` a second with the whole stick; and while ZL is held it goes to where the game's camera looks, past Link at what he faces
struct Heading {
    float yaw = 0;
    uint64_t at_us = 0;
    bool pushed = false;
    void update(float camera_yaw, uint64_t now_us, float stick, bool lock, float step, float speed) {
        const bool gap = !at_us || now_us < at_us || now_us - at_us > 500000;
        const float dt = gap ? 0.f : std::min(float(now_us - at_us) * 1e-6f, .05f), push = std::fabs(stick);
        at_us = now_us;
        if (gap) return void((yaw = camera_yaw, pushed = push > .3f));
        if (lock) {
            const float to = std::remainder(camera_yaw - yaw, 6.2831853f) * std::min(1.f, 6.f * dt);
            yaw += std::clamp(to, -2.f * dt, 2.f * dt);
        }
        if (step > 0) {
            if (!pushed && push > .6f) yaw -= std::copysign(step, stick), pushed = true;
            else if (push < .3f) pushed = false;
        } else {
            if (push > .15f) yaw -= std::copysign((push - .15f) / .85f * speed * dt, stick);
            pushed = push > .3f;   // (steps chosen with the stick still held: none for that push)
        }
        yaw = std::remainder(yaw, 6.2831853f);
    }
};

/// A head position the game's camera was written with. arms: from Link's eyes, with the player's hands in the world then, if any (arms.h): what Link has drawn (hands.h's bits), his feet
struct Sample { uint64_t id = 0, at_us = 0; Tracking t{}; Pose device{}; float view[12]{}; bool arms = false; uint32_t drawn = 0; float feet[3]{}; Stance stance{}; bool aims = false; float aim[6]{}; };   // (aim: from where and which way, in this picture's camera)
/// The player in the world, for first_person's eye and yaw
inline Stance stance_of(const float eye[3], float yaw, const Tracking& t, const Stance::Hand (&hands)[2], bool child) {
    const float half[4] = {0, std::sin(yaw / 2), 0, std::cos(yaw / 2)};
    const auto world = [&](const float* pos, const float* q, Pose& o) {
        rotate(half, pos, o.pos);
        for (int i = 0; i < 3; i++) o.pos[i] += eye[i];
        o.quat[0] = half[3] * q[0] + half[1] * q[2], o.quat[1] = half[3] * q[1] + half[1] * q[3], o.quat[2] = half[3] * q[2] - half[1] * q[0], o.quat[3] = half[3] * q[3] - half[1] * q[1];
    };
    Stance s;
    float mid[3];
    s.age = child ? 0 : 1, middle(t, mid), world(mid, t.q[0], s.head);
    for (int i = 0; i < 2; i++) s.hand[i] = hands[i], world(hands[i].at.pos, hands[i].at.quat, s.hand[i].at);
    return s;
}
/// What Link shoots at from his own eyes: along the knuckles of the hand that holds the bow; or, when the other hand was at it as its trigger went down, from that one
/// over it, as one draws a string; and where the player looks when no hand is followed. In the room for update, in the world for ray
struct Aim {
    bool two = false, down = false;
    uint64_t let_us = 0;
    static float apart(const Stance::Hand (&h)[2], float way[3]) {
        float far = 0;
        for (int i = 0; i < 3; i++) way[i] = h[0].at.pos[i] - h[1].at.pos[i], far += way[i] * way[i];
        return std::sqrt(far);
    }
    void update(const Stance::Hand (&h)[2], uint64_t now_us) {
        const bool pull = h[1].trigger > (down ? .2f : .4f);
        float way[3];
        if (pull && !down) two = h[0].there && h[1].there && apart(h, way) < .28f;
        if (!pull && down) let_us = now_us;
        if (!pull && now_us - std::min(now_us, let_us) > 300000) two = false;   // (the shot leaves a moment after)
        down = pull;
    }
    void ray(const Stance& s, float from[3], float way[3]) const {
        const float knuckles[3] = {0, -1, 0}, ahead[3] = {0, 0, -1};
        const bool hand = s.hand[0].there;
        std::copy(hand ? s.hand[0].at.pos : s.head.pos, (hand ? s.hand[0].at.pos : s.head.pos) + 3, from);
        rotate(hand ? s.hand[0].at.quat : s.head.quat, hand ? knuckles : ahead, way);
        float line[3];
        if (const float far = two && hand && s.hand[1].there ? apart(s.hand, line) : 0; far > .1f) {   // (too near each other they say no direction: gently to it)
            const float how = std::min(1.f, (far - .1f) / .1f);
            float n = 0;
            for (int i = 0; i < 3; i++) way[i] += how * (line[i] / far - way[i]), n += way[i] * way[i];
            for (int i = 0; i < 3; i++) way[i] /= std::sqrt(std::max(n, 1e-6f));
        }
    }
};
/// The stick that brings the game's own aim to the player's, a little at a time: is, want: to the right and up, in radians. An option of the game's turns its
/// directions round: when it goes away from there, so does the stick
struct Steer {
    float sign[2] = {1, 1}, from[2]{};
    uint64_t at_us = 0, since[2]{};
    void step(const float is[2], const float want[2], uint64_t now_us, float out[2]) {
        const bool gap = !at_us || now_us - std::min(now_us, at_us) > 300000;
        at_us = now_us;
        for (int k = 0; k < 2; k++) {
            const float off = std::remainder(want[k] - is[k], 6.2831853f), far = std::fabs(off);
            out[k] = 0;
            if (gap) since[k] = 0;
            if (!(far > (since[k] ? .012f : .03f))) { since[k] = 0; continue; }
            if (!since[k]) since[k] = now_us, from[k] = is[k];
            else if (now_us - since[k] > 300000) {
                if (std::remainder(is[k] - from[k], 6.2831853f) * off < -.02f * far) sign[k] = -sign[k];
                since[k] = now_us, from[k] = is[k];
            }
            out[k] = std::copysign(std::clamp(far * 2.2f, .22f, 1.f), off) * sign[k];
        }
    }
};
constexpr float kSame = .006f;
/// How far a picture's matrices (row major, clip = m * place) are from that view; more than kSame: drawn with another one
inline float drawn_with(const float projection[16], const float view_projection[16], const float view[12]) {
    if (projection[14] != -1.f || !(projection[0] > .1f) || !(projection[5] > .1f)) return 9.f;
    float worst = 0;
    for (const int row : {0, 1, 3})
        for (int k = 0; k < 4; k++) {
            const float* p = projection + row * 4;
            const float want = p[0] * view[k] + p[1] * view[4 + k] + p[2] * view[8 + k] + (k == 3 ? p[3] : 0.f);
            const float d = std::fabs(want - view_projection[row * 4 + k]);
            if (!(d < 9.f)) return 9.f;
            worst = std::max(worst, d);
        }
    return worst;
}

/// The left stick (right and forward are more), turned back by the head's turn: the game moves Link by the picture's camera, which has the
/// head's turn in it (measured, 2026-12-31), and in third person forward is to stay the game camera's
inline void turn_stick(float yaw, float* x, float* y) {
    const float s = std::sin(yaw), c = std::cos(yaw), right = *x, ahead = *y;
    *x = right * c + ahead * s, *y = ahead * c - right * s;
}

/// How the eyes have turned since a picture was drawn, and where each is now: in that picture's own camera (which was in the middle of them)
struct Late { float turned[4], moved[2][4]; };
inline Late late_of(const Tracking& drawn, const Tracking& now) {
    Late l{};
    float was[3];
    middle(drawn, was);
    relative_rotation(drawn.q[0], now.q[0], l.turned);
    for (int e = 0; e < 2; e++) {
        float d[3];
        for (int i = 0; i < 3; i++) d[i] = now.eye[e][i] - was[i];
        unrotate(drawn.q[0], d, l.moved[e]);
    }
    return l;
}

constexpr float kFree = .21f, kFar = .6f;   // (12 degrees the panel stays where it is, 34 it is never further away)
/// Where the HUD's panel hangs: it stays while the head looks around a little, and comes along when it turns further
struct Follow {
    float yaw = 0, pitch = 0;
    bool set = false;
    static float along(float from, float to, float dt) {
        const float d = std::remainder(to - from, 6.28318531f), size = std::fabs(d);
        if (size <= kFree) return from;
        const float left = std::min(kFree + (size - kFree) * std::exp(-6.f * dt), kFar);
        return std::remainder(from + std::copysign(size - left, d), 6.28318531f);
    }
    void update(const float* q, float dt) {
        const float y = yaw_of(q), p = pitch_of(q);
        if (!set) { yaw = y, pitch = p, set = true; return; }
        yaw = along(yaw, y, dt), pitch = along(pitch, p, dt);
    }
    /// Both eyes as seen from the panel: it is straight ahead at the screen's distance (screen_at, screen.comp)
    Tracking seen(const Tracking& t) const {
        const float a = std::sin(yaw / 2), b = std::cos(yaw / 2), c = std::sin(pitch / 2), d = std::cos(pitch / 2);
        const float q[4] = {b * c, a * d, -a * c, b * d};
        Tracking r = t;
        float mid[3];
        middle(t, mid);
        for (int e = 0; e < 2; e++) {
            relative_rotation(q, t.q[e], r.q[e]);
            const float from[3] = {t.eye[e][0] - mid[0], t.eye[e][1] - mid[1], t.eye[e][2] - mid[2]};
            unrotate(q, from, r.eye[e]);
            r.eye[e][3] = 0;
        }
        return r;
    }
};

/// What world.comp's EYES is told: a picture drawn for `drawn` and high / wide its shape, looked at from `now`, the HUD on `panel`; sharp there
/// (Paint, headset.h), and how much sharpened (0 to 1). part: how far between two pictures (between.h). size and render are the caller's
struct Eyes { float panel[4], panel_eye[2][4], turned[4], moved[2][4], tangents[4], screen[4], world[4], look[4], aim[4], aim_way[4]; int32_t size[2], render[2]; };
inline Eyes eyes_of(const Tracking& drawn, const Tracking& now, const Follow& panel, float shape, const float look[4], float sharp, float part = 1) {
    Eyes e{};
    const Tracking seen = panel.seen(now);
    const Late late = late_of(drawn, now);
    const Lens lens = lens_of(drawn.tangents);
    std::copy(seen.q[0], seen.q[0] + 4, e.panel), std::copy(late.turned, late.turned + 4, e.turned), std::copy(look, look + 4, e.look);
    for (int i = 0; i < 2; i++) std::copy(seen.eye[i], seen.eye[i] + 4, e.panel_eye[i]), std::copy(late.moved[i], late.moved[i] + 4, e.moved[i]);
    std::copy(now.tangents, now.tangents + 4, e.tangents);
    e.screen[0] = kScreen.distance, e.screen[1] = kScreen.half_w, e.screen[2] = kScreen.half_w * shape;
    e.world[0] = lens.x, e.world[1] = lens.y, e.world[2] = sharp, e.world[3] = part;
    return e;
}

/// And what the player aims along in it, between two pictures part of the way
inline void aim_seen(const Sample& older, const Sample& newer, float part, Eyes& e) {
    if (!newer.aims) return;
    const float* const was = older.aims ? older.aim : newer.aim;
    float n = 0;
    for (int i = 0; i < 3; i++) e.aim[i] = was[i] + (newer.aim[i] - was[i]) * part, e.aim_way[i] = was[3 + i] + (newer.aim[3 + i] - was[3 + i]) * part, n += e.aim_way[i] * e.aim_way[i];
    if (!(n > .01f)) return;
    for (int i = 0; i < 3; i++) e.aim_way[i] /= std::sqrt(n);
    e.aim[3] = .007f;
}

// ---- the session (session.cpp)
bool find(const float projection[16], const float view_projection[16], Sample* s);   ///< the head position that picture was drawn with

}   // namespace headset
