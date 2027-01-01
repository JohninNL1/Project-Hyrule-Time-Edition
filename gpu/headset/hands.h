// SPDX-License-Identifier: GPL-3.0-or-later
// The PS VR2's Sense controllers, as a DualSense the game knows (docs/headset.md "The Sense controllers"): which of their buttons is which, and
// what the player's hands do that presses one. Nothing in the game is changed for it: a strike is its Square, taking hold its Cross. Here: all of it that
// a PC can test (tests/test_headset_hands.py); session.cpp reads the hands and host/ps5/platform.c gives the result to the game.
//
// After OcarinaVR's gestures (GPL-3.0-or-later, the ReTraced project: the strike and its rest, taking hold, throwing), LongshotVR (GPL-3.0: what the
// game's word for Link's state says, the blade's speed, putting away by the game's own call) and Longshot (GPL-3.0: a controller's aim as a gyroscope).
//
// Places as in headset.h: metres, x right, y up, z towards the player, from where the player looked ahead.
#pragma once
#include "headset.h"

namespace headset {

// A hand's buttons (third_party/psvr2/psvr2.h PSVR2_BTN_*)
constexpr uint32_t kTrigger = 1u << 0, kGrip = 1u << 1, kA = 1u << 2, kB = 1u << 3, kX = 1u << 4, kY = 1u << 5, kMenu = 1u << 6, kStick = 1u << 7, kMenuHeld = 1u << 8;
// The pad's (host/ps5/platform.h PAD_*)
constexpr uint32_t kPadL3 = 0x2, kPadR3 = 0x4, kPadOptions = 0x8, kPadUp = 0x10, kPadRight = 0x20, kPadDown = 0x40, kPadLeft = 0x80, kPadL1 = 0x400, kPadR1 = 0x800,
                   kPadTriangle = 0x1000, kPadCircle = 0x2000, kPadCross = 0x4000, kPadSquare = 0x8000, kPadTouch = 0x100000, kPadL2 = 0x100, kPadR2 = 0x200;
// What Link has drawn: the places of his equipment, a bit each
constexpr uint32_t kSword = 1u << 0, kHeld = 1u << 1, kShield = 1u << 4;

/// One controller. there: switched on; tracked: it has a place; seen: that is where it is now, and not where the cameras lost it
struct Hand { bool there = false, tracked = false, seen = false; Pose at{{0, 0, 0}, {0, 0, 0, 1}}; uint32_t buttons = 0; float trigger = 0, stick[2]{}; };
/// The fist as games know it, with -z along what it holds, out of it beside the thumb: a Sense controller's own front is 32 degrees lower (measured for Ghost-VR, GPL-3.0)
constexpr float kGripSin = .52991926f, kGripCos = .84804810f, kGripHalfSin = .27563736f, kGripHalfCos = .96126170f;
inline Pose grip_of(const Pose& p) {
    const float* q = p.quat;
    return {{p.pos[0], p.pos[1], p.pos[2]},
            {q[0] * kGripHalfCos + q[3] * kGripHalfSin, q[1] * kGripHalfCos + q[2] * kGripHalfSin, q[2] * kGripHalfCos - q[1] * kGripHalfSin, q[3] * kGripHalfCos - q[0] * kGripHalfSin}};
}
/// What the game does: whether the player is in its world, what Link does there (state: the game's own word), and whether our own settings menu is open
/// notes: the ocarina waits for its five notes, which are L1, R1, Cross, Square and Triangle: the controllers are a pad then
struct Doing { bool playing = false, aims = false, carries = false, menu = false, gestures = true, notes = false; uint32_t state = 0, drawn = 0; };
inline constexpr uint32_t kNotes = 1u << 31;   // (said with what he has drawn: host/headset_hooks.h HEADSET_NOTES)
inline Doing doing_of(uint32_t state, uint32_t drawn) {
    Doing d;
    d.carries = (state & 0x6000000u) == 0x6000000u, d.aims = (state & 0x2000000u) && !d.carries, d.state = state, d.drawn = drawn & ~kNotes, d.notes = drawn & kNotes;
    return d;
}
/// What the pad is then. accel in g and gyro in radians a second, both in a pad's axes; feel: how much each hand is to shake now; put_away: once
struct HandsPad { bool present = false, motion = false, put_away = false; uint32_t buttons = 0; float left[2]{}, right[2]{}, l2 = 0, r2 = 0, accel[3]{}, gyro[3]{}, feel[2]{}; };

class Hands {
public:
    /// The hand the sword is in: that which took it, the right one before any did
    int sword() const { return sword_; }
    /// For the log: where a hand was seen last (to its own side's right, up and behind, from the eyes), how many strikes it has made, and the blade's speed at the last one
    struct Seen { float place[3]; unsigned strikes; float fast; };
    Seen seen(int i) const { const Side& s = side_[i]; return {{s.place[0], s.place[1], s.place[2]}, s.strikes, s.fast}; }
    HandsPad update(const Hand (&h)[2], const Pose& head, const Doing& d, uint64_t now) {
        HandsPad o;
        o.present = h[0].there || h[1].there;
        if (!o.present) return *this = Hands{}, o;
        step_ = before_ && now > before_ && now - before_ < 100000 ? float(now - before_) * 1e-6f : 0;
        before_ = now;
        for (int i = 0; i < 2; i++) {
            const uint32_t b = h[i].there ? h[i].buttons : 0;
            pressed_[i] = b & ~down_[i], down_[i] = b;
            // (a grip or a stick's click that began in play is none in the menu that comes then, where L1 and R1 turn pages; and the other way round)
            if (d.playing != playing_) kept_[i] |= b & (kGrip | kStick);
            kept_[i] &= b;
        }
        playing_ = d.playing;
        faces(h, o), small_buttons(d, now, o), clicks(h, d, now, o);
        ahead(head);
        for (int i = 0; i < 2; i++) follow(i, h[i], head, now);
        for (int i = 0; i < 2; i++)
            if (d.playing && d.gestures) gesture(i, d, now, o);
            else {
                side_[i].reached = side_[i].carried = false;
                if (down_[i] & ~kept_[i] & kGrip) o.buttons |= i ? kPadR1 : kPadL1;
            }
        if (d.playing && now < strike_until_) o.buttons |= kPadSquare;
        if (d.playing && now >= act_from_ && now < act_until_) o.buttons |= kPadCross;
        if (d.playing && now < push_until_) o.left[0] = push_[0], o.left[1] = push_[1];   // (the game throws when Link walks, and puts down when he stands)
        aim(h[1], d, o);
        for (int i = 0; i < 2; i++) o.feel[i] = now < side_[i].feel_until ? side_[i].feel : 0;
        return o;
    }

private:
    struct Side {
        bool known = false, moved = false, at_back = false, used = false, reached = false, carried = false;
        float place[3]{};                     // (right, up and behind, from the head, the way it is turned: where it was seen last)
        float last[3]{}, tip[3]{}, hand = 0, blade = 0, way[3]{}, peak = 0, peak_way[3]{}, feel = 0;
        uint64_t peak_at = 0, reached_at = 0, feel_until = 0;
        unsigned strikes = 0;
        float fast = 0;
    } side_[2];
    enum class Click { None, Wait, Items, Quick, Both, Over } click_ = Click::None;
    uint32_t down_[2]{}, pressed_[2]{}, kept_[2]{}, silent_ = 0;
    uint64_t before_ = 0, small_until_ = 0, settings_until_ = 0, clicked_ = 0, pushed_ = 0, arrow_from_ = 0, sprint_until_ = 0, struck_ = 0, strike_until_ = 0, act_from_ = 0, act_until_ = 0, push_until_ = 0;
    float step_ = 0, fwd_[2]{0, -1}, push_[2]{}, aimed_[4]{}, rate_[3]{};
    bool playing_ = false, latched_ = false, chose_ = false, walks_ = false, arrows_ = false, armed_ = false, aiming_ = false;
    uint32_t arrow_ = 0, way_ = 0;
    int sword_ = 1;

    /// Cross, Circle, Square, Triangle, L2 and R2, each where it is printed
    void faces(const Hand (&h)[2], HandsPad& o) {
        silent_ &= down_[1];
        const uint32_t r = down_[1] & ~silent_;
        o.buttons |= (r & kA ? kPadCross : 0) | (r & kB ? kPadCircle : 0) | (down_[0] & kX ? kPadSquare : 0) | (down_[0] & kY ? kPadTriangle : 0);
        if (down_[0] & kTrigger) o.buttons |= kPadL2;
        if (down_[1] & kTrigger) o.buttons |= kPadR2;
        if (h[0].there) o.l2 = h[0].trigger, o.left[0] = h[0].stick[0], o.left[1] = h[0].stick[1];
        if (h[1].there) o.r2 = h[1].trigger, o.right[0] = h[1].stick[0], o.right[1] = h[1].stick[1];
    }
    /// Options: pause, or the map while the left stick is held down (clicks); held for a second: our settings menu. The left one's small button, Create, is the
    /// console's own for its pictures and films: no game gets to use it
    void small_buttons(const Doing& d, uint64_t now, HandsPad& o) {
        const bool map = d.playing && click_ == Click::Items && (down_[0] & kStick);
        if ((pressed_[1] & kMenu) && !map) small_until_ = now + 100000;
        if (pressed_[1] & kMenuHeld) settings_until_ = now + 150000;
        if (now < small_until_) o.buttons |= kPadOptions;
        if (now < settings_until_) o.buttons |= kPadL1 | kPadR1 | kPadTouch;
    }
    void close(bool held) { click_ = held ? Click::Over : Click::None, latched_ = chose_ = arrows_ = false; }
    /// The sticks' clicks. In play the left one is the row of items (the game's R, turned with the left stick) and the right one the quick menu (its L, pointed
    /// at with the right stick): while it is held, or after a short click until the choice is made. Both together are L3 and R3. The left one clicked while Link
    /// walks is L3 by itself, the DualSense's sprint: the row would take that stick from him
    void clicks(const Hand (&h)[2], const Doing& d, uint64_t now, HandsPad& o) {
        const bool l = down_[0] & kStick, r = down_[1] & kStick;
        if (d.playing && now < sprint_until_) o.buttons |= kPadL3;
        if (click_ == Click::None) {
            if (d.menu) {   // (it has no stick: the arrows)
                const float x = o.left[0], y = o.left[1];
                const auto how = [&](uint32_t a) { return a == kPadUp ? y : a == kPadDown ? -y : a == kPadRight ? x : a == kPadLeft ? -x : 0.f; };
                if (how(way_) < .4f) way_ = std::max(std::fabs(x), std::fabs(y)) < .6f ? 0 : std::fabs(x) > std::fabs(y) ? (x > 0 ? kPadRight : kPadLeft) : y > 0 ? kPadUp : kPadDown;
                o.buttons |= way_, o.left[0] = o.left[1] = 0;
            } else way_ = 0;
            if (!d.playing || d.menu) {
                o.buttons |= (l && !(kept_[0] & kStick) ? kPadL3 : 0) | (r && !(kept_[1] & kStick) ? kPadR3 : 0);
                return;
            }
            if (!((pressed_[0] | pressed_[1]) & kStick)) return;
            click_ = Click::Wait, clicked_ = now, first_ = (pressed_[0] & kStick) ? 0 : 1;
            walks_ = !first_ && std::max(std::fabs(o.left[0]), std::fabs(o.left[1])) > .5f;
        }
        const bool own = first_ ? r : l, other = first_ ? l : r;
        if (click_ != Click::Over && click_ != Click::Both && own && other) close(false), click_ = Click::Both;
        if (click_ == Click::Both) {
            if (l && r) o.buttons |= kPadL3 | kPadR3;
            else close(l || r);
            return;
        }
        if (click_ == Click::Over) {
            if (!l && !r) click_ = Click::None;
            return;
        }
        if (click_ == Click::Wait) {
            if (own && now - clicked_ < (walks_ ? 250000u : 70000u)) return;   // (the other one may be on its way; or it is let go in time)
            if (walks_ && !own) return sprint_until_ = now + 100000, close(false);
            click_ = first_ ? Click::Quick : Click::Items, pushed_ = now;
        }
        const float* stick = first_ ? o.right : o.left;
        if (std::max(std::fabs(stick[0]), std::fabs(stick[1])) > .5f) chose_ = true, pushed_ = now;
        if (click_ == Click::Items) {   // (the right stick then: up the mask or the Lens of Truth, down the boots, which the game has on two arrows)
            const float y = o.right[1];
            o.right[0] = o.right[1] = 0;
            if (!arrow_ && own && (pressed_[1] & kMenu)) arrow_ = kPadTouch, arrow_from_ = now + 50000, arrows_ = true;   // (and Options: the map)
            if (!arrow_ && std::fabs(y) > .7f) arrow_ = y > 0 ? kPadUp : kPadDown, arrow_from_ = now + 50000, arrows_ = true;   // (the row is let go first)
            if (arrow_ && now >= arrow_from_ && now < arrow_from_ + 100000) o.buttons |= arrow_;
            if (arrow_ && now >= arrow_from_ + 100000 && std::fabs(y) < .3f) arrow_ = 0;
            if (arrows_) {
                if (!own && !arrow_) close(false);
                return;
            }
        }
        if (!latched_ && !own) {
            if (chose_ || now - clicked_ > 250000) return close(false);
            latched_ = true;
        } else if (latched_) {
            const uint32_t done = pressed_[1] & (kA | kB);
            silent_ |= done, o.buttons &= ~((done & kA ? kPadCross : 0) | (done & kB ? kPadCircle : 0));
            if (done || own || now - pushed_ > (chose_ ? 1000000u : 5000000u)) return close(own);
        }
        o.buttons |= first_ ? kPadL1 : kPadR1;
    }
    int first_ = 0;

    void ahead(const Pose& head) {
        const float front[3] = {0, 0, -1};
        float f[3];
        rotate(head.quat, front, f);
        const float n = std::sqrt(f[0] * f[0] + f[2] * f[2]);
        if (n > .2f) fwd_[0] = f[0] / n, fwd_[1] = f[2] / n;   // (looking straight up or down: as before)
    }
    /// Where the hand is, and how fast it and the middle of a blade in it go
    void follow(int i, const Hand& h, const Pose& head, uint64_t now) {
        Side& s = side_[i];
        if (!h.there) return void(s = Side{});
        if (!h.tracked || !h.seen) {
            s.moved = false, s.hand = s.blade = s.peak = 0;
            if (i == sword_) armed_ = false;
            // (behind the head the cameras see nothing: it went out of sight beside the shoulder, and its button says the rest)
            s.at_back = s.known && s.place[2] > -.25f && s.place[1] > -.35f && s.place[1] < .40f && std::fabs(s.place[0]) > .05f && std::fabs(s.place[0]) < .60f;
            return;
        }
        float d[3], blade[3], t[3];
        for (int k = 0; k < 3; k++) d[k] = h.at.pos[k] - head.pos[k];
        s.place[0] = -d[0] * fwd_[1] + d[2] * fwd_[0], s.place[1] = d[1], s.place[2] = -(d[0] * fwd_[0] + d[2] * fwd_[1]), s.known = true;
        s.at_back = s.place[2] > (s.at_back ? -.08f : .02f) && s.place[1] > -.42f && s.place[1] < .30f && std::fabs(s.place[0]) < .50f;
        const float out[3] = {0, .35f * kGripSin, -.35f * kGripCos};   // (where a sword in the fist points: grip_of)
        rotate(h.at.quat, out, blade);
        for (int k = 0; k < 3; k++) t[k] = h.at.pos[k] + blade[k];
        float v[3], w[3];
        for (int k = 0; k < 3; k++) v[k] = h.at.pos[k] - s.last[k], w[k] = t[k] - s.tip[k];
        if (s.moved && step_ > 0 && dot(v, v) < .35f * .35f) {   // (further in one picture: the tracking jumped)
            const float a = step_ / (step_ + .03f);
            s.hand += a * (std::sqrt(dot(v, v)) / step_ - s.hand), s.blade += a * (std::sqrt(dot(w, w)) / step_ - s.blade);
            for (int k = 0; k < 3; k++) s.way[k] += a * (v[k] / step_ - s.way[k]);
        } else s.hand = s.blade = s.way[0] = s.way[1] = s.way[2] = 0;
        s.moved = true;
        std::copy(h.at.pos, h.at.pos + 3, s.last), std::copy(t, t + 3, s.tip);
        if (s.hand > s.peak || now - s.peak_at > 150000) s.peak = s.hand, s.peak_at = now, std::copy(s.way, s.way + 3, s.peak_way);
        if (i == sword_ && s.blade < 1.6f) armed_ = true;
    }
    void shake(Side& s, float how, uint64_t until) { s.feel = how, s.feel_until = until; }
    void gesture(int i, const Doing& d, uint64_t now, HandsPad& o) {
        Side& s = side_[i];
        const bool grip = down_[i] & ~kept_[i] & kGrip, closes = grip && (pressed_[i] & kGrip);
        const uint32_t stance = d.state & 0xfffu;
        const bool blade = (d.drawn & kSword) || ((d.drawn & kHeld) && (stance == 0x408 || stance == 0x410));   // (the Deku Stick and the hammer are struck with too, a bow is not)
        const bool armed = blade || (d.drawn & kShield);
        // the grip lets go: what was carried is thrown the way the hand goes, or put down
        if (!grip) {
            if (s.carried && d.carries) {
                act_from_ = now, act_until_ = now + 100000;
                if (s.peak > 1.3f) {
                    const float x = -s.peak_way[0] * fwd_[1] + s.peak_way[2] * fwd_[0], y = s.peak_way[0] * fwd_[0] + s.peak_way[2] * fwd_[1], n = std::sqrt(x * x + y * y);
                    push_[0] = n > .3f ? x / n : 0, push_[1] = n > .3f ? y / n : 1;
                    push_until_ = now + 260000, act_from_ = now + 90000, act_until_ = now + 190000;
                }
            }
            s.used = s.reached = s.carried = false;
        }
        if (d.carries && grip && !s.used) s.carried = true, s.reached = false;   // (also a bomb taken out with its button: held by the hand that closes then)
        else if (!d.carries) s.carried = false;
        if (closes && !d.carries) {
            if (s.at_back && (!d.drawn || i == sword_ || !armed)) {   // over the shoulder: the sword, taken or put away
                s.used = true, shake(s, .35f, now + 90000);
                if (d.drawn) o.put_away = true;
                else sword_ = i, strike_until_ = now + 100000, struck_ = now, armed_ = false;
            } else if (!d.drawn && !d.aims && s.known && (s.place[1] < -.25f || s.place[2] < -.25f) && s.hand < 1)   // low, or in front: what is there is taken hold of
                s.reached = true, act_from_ = now, act_until_ = now + 100000;
        }
        // the other hand, closed: the shield
        if (grip && !s.used && armed && i != sword_ && !d.aims && !d.carries) o.buttons |= kPadL2, o.l2 = 1;
        // a strike: fast, and after it has been slow. From the arm or from the wrist
        if (i == sword_ && blade && armed_ && !d.aims && !d.carries && !s.at_back && (s.hand > 2.2f || s.blade > 4) && now - struck_ > 220000)
            strike_until_ = now + 100000, struck_ = now, armed_ = false, s.strikes++, s.fast = s.blade, shake(s, .55f, now + 80000);
    }
    /// The right hand as a pad's gyroscope, for the game's own aiming by motion. Smoothed: less the faster it turns
    void aim(const Hand& h, const Doing& d, HandsPad& o) {
        o.motion = h.there;
        o.accel[1] = 1;
        if (!h.there || !h.tracked) { aiming_ = false; return; }
        const float up[3] = {0, 1, 0};
        unrotate(h.at.quat, up, o.accel);
        if (!d.aims || !aiming_ || !(step_ > 0)) {
            aiming_ = d.aims, rate_[0] = rate_[1] = rate_[2] = 0;
            std::copy(h.at.quat, h.at.quat + 4, aimed_);
            return;
        }
        float q[4];
        relative_rotation(aimed_, h.at.quat, q);
        std::copy(h.at.quat, h.at.quat + 4, aimed_);
        const float n = std::sqrt(dot(q, q)), k = n > 1e-7f ? 2 * std::atan2(n, std::fabs(q[3])) / (n * step_) * (q[3] < 0 ? -1.f : 1.f) : 0;
        const float a = step_ / (step_ + 1 / (6.2831853f * (2 + 8 * std::sqrt(dot(rate_, rate_)))));
        for (int i = 0; i < 3; i++) o.gyro[i] = rate_[i] += a * (q[i] * k - rate_[i]);
    }
};

}   // namespace headset
