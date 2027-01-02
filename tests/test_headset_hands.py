"""The PS VR2's Sense controllers: what the player's hands and their buttons are to the game (gpu/headset/hands.h), with hands of the
test's own, and that the numbers of the buttons are the console's."""
from pathlib import Path
import re, shutil, subprocess, sys, tempfile
ROOT = Path(__file__).resolve().parents[1]
CODE = r'''
#include "gpu/headset/hands.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <map>
using namespace headset;
constexpr int L = 0, R = 1;
struct Sim {
    Hands hands; Hand h[2]; Pose head{{0, 0, 0}, {0, 0, 0, 1}}; Doing d; uint64_t t = 5000000; HandsPad out; std::map<uint32_t, int> rises; uint32_t asked = 0; int asks = 0; uint32_t was = 0;
    Sim() { for (int i = 0; i < 2; i++) h[i].there = h[i].tracked = h[i].seen = true, place(i, i ? .25f : -.25f, -.5f, -.3f); d.playing = true; step(5); forget(); }
    void place(int side, float x, float y, float z) { h[side].at.pos[0] = x, h[side].at.pos[1] = y, h[side].at.pos[2] = z; }
    void forget() { rises.clear(), asked = 0, asks = 0; }
    void step(int n = 1) {
        for (int i = 0; i < n; i++) {
            t += 16667; out = hands.update(h, head, d, t); asked |= out.gear, asks += out.gear != 0;
            for (uint32_t b = 1; b; b <<= 1) if (out.buttons & ~was & b) rises[b]++;
            was = out.buttons;
        }
    }
    void wait(float s) { step(int(s * 60 + .5f)); }
    void press(int side, uint32_t b) { h[side].buttons |= b; }
    void let_go(int side, uint32_t b) { h[side].buttons &= ~b; }
    void tap(int side, uint32_t b, int frames = 5) { press(side, b), step(frames), let_go(side, b), step(1); }
    void move(int side, float x, float y, float z, float seconds) {   // (begins and ends at rest, as an arm does)
        const float from[3] = {h[side].at.pos[0], h[side].at.pos[1], h[side].at.pos[2]}, to[3] = {x, y, z}; const int n = int(seconds * 60 + .5f);
        for (int i = 1; i <= n; i++) { const float k = .5f - .5f * std::cos(3.14159265f * i / n); for (int j = 0; j < 3; j++) h[side].at.pos[j] = from[j] + k * (to[j] - from[j]); step(); }
    }
    void turn(int side, float yaw, float pitch) { const float a = std::sin(yaw / 2), b = std::cos(yaw / 2), c = std::sin(pitch / 2), e = std::cos(pitch / 2); float* q = h[side].at.quat; q[0] = b * c, q[1] = a * e, q[2] = -a * c, q[3] = b * e; }
    bool has(uint32_t b) const { return (out.buttons & b) == b; }
    bool only(uint32_t b) const { return out.buttons == b; }
};
static void swing(Sim& s, int side) { s.move(side, side ? -.3f : .3f, -.35f, -.45f, .25f), s.move(side, side ? .3f : -.3f, -.1f, -.35f, .6f); }

static void menus() {   // the game's menus, its texts and cutscenes: each button is the DualSense's of the same name
    Sim s; s.d.playing = false; s.step(); assert(s.only(0) && s.out.present);
    const struct { int side; uint32_t b, pad; } same[] = {{R, kA, kPadCross}, {R, kB, kPadCircle}, {L, kX, kPadSquare}, {L, kY, kPadTriangle}, {L, kGrip, kPadL1}, {R, kGrip, kPadR1}, {L, kStick, kPadL3}, {R, kStick, kPadR3}};
    for (const auto& x : same) { s.press(x.side, x.b), s.step(); assert(s.only(x.pad)); s.let_go(x.side, x.b), s.step(); assert(s.only(0)); }
    s.press(L, kTrigger), s.h[L].trigger = .8f, s.step(); assert(s.only(kPadL2) && s.out.l2 == .8f && !s.out.r2); s.let_go(L, kTrigger), s.h[L].trigger = 0;
    s.h[L].stick[0] = .5f, s.h[L].stick[1] = -1, s.h[R].stick[1] = .25f, s.step(); assert(s.out.left[0] == .5f && s.out.left[1] == -1 && s.out.right[0] == 0 && s.out.right[1] == .25f && s.only(0));
    // in our own settings menu, which has no stick, the left one is the arrows
    s.d.menu = true, s.h[L].stick[0] = 0, s.step(); assert(s.only(kPadDown) && s.out.left[1] == 0); s.h[L].stick[1] = -.5f, s.step(); assert(s.only(kPadDown)); s.h[L].stick[1] = 0, s.step(); assert(s.only(0));
    s.h[L].stick[0] = .9f, s.h[L].stick[1] = .3f, s.step(); assert(s.only(kPadRight));
}
static void small_buttons() {   // Options: pause; held for a second: our settings menu (L1, R1 and the touchpad on a DualSense). The left one has none: Create is the console's
    for (int playing = 0; playing < 2; playing++) {
        Sim s; s.d.playing = playing;
        s.tap(R, kMenu, 9), s.wait(.5f); assert(s.rises[kPadOptions] == 1 && s.rises.size() == 1 && s.only(0)); s.forget();
        s.tap(L, kMenu, 9), s.tap(L, kMenuHeld, 9), s.wait(.5f); assert(s.rises.empty() && s.only(0)); s.forget();
        s.press(R, kMenuHeld); bool all = false; for (int i = 0; i < 30; i++) { if (i == 9) s.let_go(R, kMenuHeld); s.step(); all |= s.has(kPadL1 | kPadR1 | kPadTouch); assert(!s.has(kPadTouch) || s.has(kPadL1 | kPadR1)); }
        assert(all && !s.rises.count(kPadOptions) && s.rises[kPadTouch] == 1 && s.only(0));
    }
    Sim s;   // the map: Options with the left stick held down, as the mask and the boots are; the row of items is let go for it
    s.press(L, kStick), s.wait(.3f); assert(s.only(kPadR1)); s.tap(R, kMenu, 9), s.wait(.4f); assert(s.only(0) && s.rises[kPadTouch] == 1 && !s.rises.count(kPadOptions) && s.rises[kPadR1] == 1);
    s.tap(R, kMenu, 9), s.wait(.4f); assert(s.rises[kPadTouch] == 2 && !s.rises.count(kPadOptions)); s.let_go(L, kStick), s.wait(.3f); assert(s.only(0) && !s.rises.count(kPadL3)); s.forget();
    s.tap(R, kMenu, 9), s.wait(.3f); assert(s.rises[kPadOptions] == 1 && s.rises.size() == 1);   // (and pause again after it)
}
static void items() {   // the left stick's click: the row of items (the game's R), chosen with that stick. The right one's: the quick menu (L), with the right stick
    Sim s;
    s.press(L, kStick), s.wait(.2f); assert(s.only(kPadR1)); s.h[L].stick[0] = 1, s.wait(.3f); assert(s.only(kPadR1) && s.out.left[0] == 1); s.h[L].stick[0] = 0, s.let_go(L, kStick), s.step(2); assert(s.only(0));
    assert(s.rises[kPadR1] == 1 && !s.rises.count(kPadL3)); s.forget();
    // a short click keeps it open: until the next click, Cross or Circle (which the game does not get), or a second after the stick's last push
    s.tap(L, kStick), s.wait(.5f); assert(s.only(kPadR1)); s.tap(L, kStick), s.wait(.1f); assert(s.only(0)); s.wait(.3f); assert(s.only(0) && s.rises[kPadR1] == 1); s.forget();
    s.tap(L, kStick), s.wait(.2f), s.press(R, kA), s.wait(.2f); assert(s.only(0)); s.let_go(R, kA), s.wait(.1f); assert(s.rises.size() == 1); s.forget();
    s.tap(L, kStick); for (int i = 0; i < 3; i++) s.h[L].stick[0] = 1, s.wait(.15f), s.h[L].stick[0] = 0, s.wait(.6f); assert(s.only(kPadR1) && s.rises[kPadR1] == 1); s.wait(.6f); assert(s.only(0)); s.forget();
    s.tap(L, kStick), s.wait(5.5f); assert(s.only(0)); s.forget();   // (and not for ever)
    // clicked while Link walks it is the DualSense's L3, his sprint, once and without the row; held it is the row then too, and both sticks are both
    s.h[L].stick[1] = 1, s.wait(.2f), s.tap(L, kStick), s.wait(.4f); assert(s.rises[kPadL3] == 1 && s.rises.size() == 1 && s.only(0) && s.out.left[1] == 1); s.tap(L, kStick), s.wait(.4f); assert(s.rises[kPadL3] == 2 && s.rises.size() == 1); s.forget();
    s.press(L, kStick), s.wait(.17f), s.let_go(L, kStick), s.wait(.3f); assert(s.only(0) && s.rises[kPadL3] == 1 && s.rises.size() == 1); s.forget();   // (a slow click is one)
    s.press(L, kStick), s.wait(.5f); assert(s.only(kPadR1)); s.let_go(L, kStick), s.wait(.3f); assert(s.only(0) && s.rises[kPadR1] == 1 && s.rises.size() == 1); s.forget();
    s.press(L, kStick), s.step(2), s.press(R, kStick), s.wait(.4f); assert(s.only(kPadL3 | kPadR3)); s.let_go(L, kStick), s.step(), s.let_go(R, kStick), s.wait(.3f); assert(s.only(0) && !s.rises.count(kPadR1) && s.rises[kPadL3] == 1); s.forget();
    s.tap(R, kStick), s.wait(.5f); assert(s.only(kPadL1) && s.rises.size() == 1); s.tap(R, kStick), s.wait(.3f); assert(s.only(0) && s.rises[kPadL1] == 1); s.h[L].stick[1] = 0, s.wait(.2f); s.forget();   // (the right one opens the quick menu while he walks)
    s.press(R, kStick), s.h[R].stick[1] = 1, s.wait(.3f); assert(s.only(kPadL1) && s.out.right[1] == 1); s.h[R].stick[1] = 0, s.let_go(R, kStick), s.step(2); assert(s.only(0)); s.forget();
    // the game stands still while it is open: that is no end of it
    s.press(L, kStick), s.wait(.2f), s.d.playing = false, s.wait(.3f); assert(s.only(kPadR1)); s.let_go(L, kStick), s.step(2); assert(s.only(0)); s.d.playing = true, s.wait(.2f); s.forget();
    // both clicks: the screen in front again and the other view, as on a DualSense, and neither menu
    s.press(L, kStick), s.step(2), s.press(R, kStick), s.wait(.4f); assert(s.only(kPadL3 | kPadR3)); s.let_go(L, kStick), s.step(), s.let_go(R, kStick), s.wait(.3f); assert(s.only(0) && !s.rises.count(kPadR1) && !s.rises.count(kPadL1)); s.forget();
    // with the left one held, the right stick up is the mask or the Lens of Truth, down the boots: the two arrows that the game uses
    s.press(L, kStick), s.wait(.2f), s.h[R].stick[1] = 1, s.wait(.4f); assert(s.only(0) && s.rises[kPadUp] == 1 && s.out.right[1] == 0); s.h[R].stick[1] = 0, s.wait(.1f), s.h[R].stick[1] = -1, s.wait(.4f); assert(s.rises[kPadDown] == 1 && s.rises[kPadR1] == 1);
    s.h[R].stick[1] = 0, s.let_go(L, kStick), s.wait(.3f); assert(s.only(0));
}
static void back() {   // behind the back: the left grip (L1) has the sword, the right one (R1) the shield. Each is taken there, and put back there
    const struct { uint32_t drawn, take, stow; } own[2] = {{kSword, kTakeSword, kStowSword}, {kShield, kTakeShield, kStowShield}};
    for (int side = 0; side < 2; side++) for (int hidden = 0; hidden < 2; hidden++) for (int other = 0; other < 2; other++) {
        Sim s; const float x = side ? .2f : -.2f; const uint32_t rest = other ? own[!side].drawn : 0; s.d.drawn = rest;   // (whatever the other hand has)
        s.move(side, x, -.08f, hidden ? -.12f : .12f, .5f); if (hidden) s.h[side].seen = false, s.wait(.5f);   // (the cameras lose it beside the head)
        assert(s.only(0) && !s.asked); s.press(side, kGrip), s.step(); assert(s.out.gear == own[side].take && s.only(0) && s.out.feel[side] > 0 && !s.out.feel[!side]); s.wait(.5f); assert(s.asks == 1 && s.only(0) && s.rises.empty());
        s.d.drawn |= own[side].drawn, s.h[side].seen = true, s.move(side, x, -.3f, -.4f, .5f); assert(s.only(0)); s.let_go(side, kGrip), s.step(3); assert(s.asks == 1); s.forget();
        // back again: that one thing, and not the other hand's
        s.move(side, x, -.08f, hidden ? -.12f : .12f, .5f); if (hidden) s.h[side].seen = false, s.wait(.3f); s.press(side, kGrip), s.wait(.5f); assert(s.asked == own[side].stow && s.asks == 1 && s.rises.empty()); s.let_go(side, kGrip), s.step();
    }
    // where the player's hands were on 2 January, beside, above and behind the eyes: these were meant
    const struct { int side; float at[3]; bool meant; } was[] = {{L, {.23f, .08f, .07f}, true}, {L, {.19f, .05f, .11f}, true}, {L, {.21f, .03f, .05f}, true}, {R, {.08f, .07f, .28f}, true}, {R, {.13f, .07f, .14f}, true}, {L, {.15f, 0, -.14f}, true}, {R, {.26f, 0, -.14f}, true},
        {L, {.29f, -.35f, .02f}, false}, {R, {-.05f, -.37f, -.16f}, false}};   // (and these two were not: at the hip, and in front of the chest)
    for (const auto& w : was) { Sim s; s.move(w.side, w.side ? w.at[0] : -w.at[0], w.at[1], w.at[2], .5f), s.press(w.side, kGrip), s.step(2); assert((s.asked != 0) == w.meant); }
    // not there: at the hip, in front of the chest or the face, far out to the side, over the other shoulder; seen or not
    const float places[6][3] = {{.25f, -.7f, .1f}, {.1f, -.2f, -.45f}, {.8f, -.1f, .1f}, {.2f, .6f, .1f}, {.2f, -.2f, -.33f}, {-.3f, 0, .1f}};
    for (const auto& p : places) for (int side = 0; side < 2; side++) for (int hidden = 0; hidden < 2; hidden++) { Sim s; s.d.drawn = kSword | kShield; s.move(side, side ? p[0] : -p[0], p[1], p[2], .6f); s.h[side].seen = !hidden, s.wait(.3f), s.press(side, kGrip), s.wait(.3f); assert(!s.asked); }
    {   // it went out of sight there, and the head turns then: it is where it went
        Sim s; s.move(R, .2f, -.08f, .05f, .5f); s.h[R].seen = false, s.step(5); s.head.quat[1] = std::sin(.6f), s.head.quat[3] = std::cos(.6f), s.step(5), s.press(R, kGrip), s.step(); assert(s.asked == kTakeShield);
    }
    {   // the player stands turned round, and elsewhere: the shoulder goes with them
        Sim s; s.head.quat[1] = 1, s.head.quat[3] = 0, s.head.pos[0] = 1; s.place(R, .8f, -.08f, -.12f), s.step(20), s.press(R, kGrip), s.step(); assert(s.asked == kTakeShield);
        Sim b; b.head.quat[1] = 1, b.head.quat[3] = 0, b.head.pos[0] = 1; b.place(R, .8f, -.08f, .22f), b.step(20), b.press(R, kGrip), b.step(); assert(!b.asked);
        Sim c; c.head.quat[1] = c.head.quat[3] = std::sqrt(.5f); c.place(R, .12f, -.08f, -.8f), c.step(20), c.press(R, kGrip), c.step(); assert(!c.asked);   // (looking to the left: far out at the right)
        Sim e; e.head = c.head; e.place(R, .12f, -.08f, -.2f), e.step(20), e.press(R, kGrip), e.step(); assert(e.asked == kTakeShield);
    }
    {   // a slingshot, a bow or a stick in the left hand goes back first, and the shield stays; nothing while he aims or carries
        for (const uint32_t thing : {kHeld, kRanged}) { Sim s; s.d.drawn = thing | kShield; s.move(L, -.2f, -.08f, .12f, .5f), s.press(L, kGrip), s.step(); assert(s.asked == kStowThing); }
        for (int k = 0; k < 2; k++) for (int side = 0; side < 2; side++) { Sim s; (k ? s.d.aims : s.d.carries) = true, s.d.drawn = kRanged; s.move(side, side ? .2f : -.2f, -.08f, .12f, .5f), s.press(side, kGrip), s.wait(.2f); assert(!s.asked); }
    }
    {   // Circle puts all of it away, as on a DualSense (host/oot_blade.h holds him to it otherwise); not where it ends the choice of an item, or with nothing drawn
        Sim s; s.tap(R, kB), s.wait(.1f); assert(!s.asked && s.rises[kPadCircle] == 1); s.d.drawn = kShield; s.tap(R, kB), s.wait(.1f); assert(s.asked == kStowAll && s.asks == 1 && s.rises[kPadCircle] == 2); s.forget();
        s.tap(L, kStick), s.wait(.2f), s.tap(R, kB), s.wait(.3f); assert(!s.asked); s.d.playing = false, s.tap(R, kB), s.wait(.1f); assert(!s.asked);
    }
    {   // the shield in the hand: held in front with R1 it is up, for as long as that is held. L1 does nothing of the kind, nor R1 without it
        Sim s; s.d.drawn = kSword; s.press(R, kGrip), s.wait(.2f); assert(s.rises.empty()); s.let_go(R, kGrip), s.step(); s.d.drawn = kSword | kShield; s.press(L, kGrip), s.wait(.2f); assert(s.rises.empty() && !s.asked); s.let_go(L, kGrip), s.step();
        s.press(R, kGrip), s.step(2); assert(s.only(kPadL2) && s.out.l2 == 1); s.wait(1); assert(s.only(kPadL2)); s.let_go(R, kGrip), s.step(2); assert(s.only(0) && s.out.l2 == 0 && !s.asked);
        s.press(R, kGrip), s.step(2), s.move(R, .2f, -.05f, .1f, .5f), s.wait(.2f); assert(s.only(kPadL2) && !s.asked);   // (held up and then moved back: it is not put away by that)
    }
}
static void strikes() {
    Sim s; swing(s, L), s.wait(.3f); assert(!s.rises[kPadSquare]);   // (nothing in the hand)
    s.d.drawn = kSword; s.step(); swing(s, L); assert(s.rises[kPadSquare] == 1 && s.out.feel[R] == 0); { const Hands::Seen a = s.hands.seen(L), b = s.hands.seen(R); assert(a.strikes == 1 && !b.strikes && a.fast > 2 && a.fast < 9 && std::fabs(b.place[0] - .25f) < .01f && std::fabs(b.place[2] + .3f) < .01f && !b.fast); } s.wait(.3f); s.forget();
    s.move(L, .3f, -.35f, -.45f, .9f), s.move(L, -.3f, -.1f, -.35f, .9f); assert(!s.rises[kPadSquare]);   // (an arm that is only moved)
    s.move(L, .3f, -.35f, -.45f, .25f), s.move(L, -.3f, -.1f, -.35f, .25f), s.move(L, .3f, -.35f, -.45f, .25f); assert(s.rises[kPadSquare] == 3); s.wait(.4f); s.forget();   // (to and fro)
    for (int i = 1; i <= 12; i++) s.turn(L, 2.2f * (.5f - .5f * std::cos(3.14159265f * i / 12)), 0), s.step(); assert(s.rises[kPadSquare] == 1); s.wait(.5f); s.forget();   // (from the wrist)
    // one strike for as long as the hand stays fast, and two never closer than a fifth of a second
    for (int i = 0; i <= 90; i++) { const float a = .1f * std::min(float(i), 90.f - i) ; s.place(L, .5f * std::cos(a), -.3f, -.8f + .5f * std::sin(a)), s.step(); } assert(s.rises[kPadSquare] == 1); s.wait(.5f); s.forget();
    s.move(L, 0, -.3f, -.4f, .5f); { int last = -100, n = 0; for (int i = 0; i < 60; i++) { const bool was = s.has(kPadSquare); s.place(L, .17f * std::sin(6.2831853f * i / 14), -.3f, -.4f), s.step(); if (s.has(kPadSquare) && !was) assert(i - last >= 13), last = i, n++; } assert(n >= 2); } s.wait(.5f); s.forget();
    s.place(L, .6f, -.3f, -.4f), s.wait(.3f), s.place(L, .1f, -.3f, -.8f), s.wait(.3f); assert(!s.rises[kPadSquare]);   // (the tracking jumped while it was in sight)
    // no strike: while he aims or carries something, out of the cameras' sight, by a jump of the tracking, and with a bow in the hands
    s.d.aims = true, swing(s, L), s.d.aims = false, s.wait(.3f), s.d.carries = true, swing(s, L), s.d.carries = false, s.wait(.3f); assert(!s.rises[kPadSquare]);
    s.h[L].seen = false, swing(s, L), s.h[L].seen = true, s.place(L, -.4f, -.2f, -.5f), s.wait(.3f); assert(!s.rises[kPadSquare]);
    s.h[L].tracked = false, s.step(3), s.h[L].tracked = true, s.place(L, .4f, .1f, -.3f), s.wait(.3f); assert(!s.rises[kPadSquare]);
    s.d.drawn = kHeld, s.d.state = 0x441, swing(s, L), s.wait(.3f); assert(!s.rises[kPadSquare]); s.d.state = 0x410, swing(s, L); assert(s.rises[kPadSquare] == 1);   // (a Deku Stick, the hammer)
    s.wait(.3f), s.forget(), s.d.drawn = kSword | kShield, swing(s, R), s.wait(.3f); assert(!s.rises[kPadSquare]);   // (the right hand has the shield)
    // from Link's eyes the sword is in the player's hand and hits by itself: the game's own swing would take it away. A stick or the hammer is still swung by him
    const unsigned made = s.hands.seen(L).strikes; s.d.free = true, swing(s, L), s.wait(.3f); assert(!s.rises[kPadSquare] && s.hands.seen(L).strikes == made + 1); s.d.drawn = kHeld, s.d.state = 0x410, swing(s, L); assert(s.rises[kPadSquare] == 1); s.d.free = false;
    s.wait(.3f), s.forget(), s.d.drawn = kSword, s.d.playing = false, swing(s, L), s.wait(.3f); assert(!s.rises[kPadSquare]);
}
static void things() {   // the grip closes low or in front: taken; let go: put down, or thrown the way the hand goes
    Sim s; s.move(R, .1f, -.5f, -.45f, .5f), s.press(R, kGrip), s.step(); assert(s.only(kPadCross)); s.wait(.3f); assert(s.only(0) && s.rises[kPadCross] == 1); s.forget();
    s.d.carries = true, s.wait(1), s.let_go(R, kGrip), s.step(); assert(s.only(kPadCross) && s.out.left[1] == 0 && s.out.left[0] == 0); s.wait(.5f); assert(s.rises[kPadCross] == 1 && s.out.left[0] == 0 && s.out.left[1] == 0); s.d.carries = false, s.wait(.2f); s.forget();
    s.press(R, kGrip), s.wait(.2f), s.d.carries = true, s.wait(.5f); s.forget();
    { Sim& k = s; k.move(R, .1f, -.1f, -.05f, .5f); const float from = -.05f; bool pushed = false; for (int i = 1; i <= 40; i++) { const float z = from - .6f * std::min(1.f, i / 12.f); k.place(R, .1f, -.1f, z); if (i == 10) k.let_go(R, kGrip); k.step(); if (k.out.left[1] > .95f && std::fabs(k.out.left[0]) < .2f) pushed = true; if (k.has(kPadCross)) { assert(k.out.left[1] > .95f); k.d.carries = false; } } assert(pushed && k.rises[kPadCross] == 1 && k.out.left[1] == 0); }
    s.forget(), s.wait(.5f);
    // a bomb taken out with its button is thrown from the hand that closes then
    s.d.carries = true, s.press(L, kGrip), s.wait(.3f); assert(s.rises.empty()); s.let_go(L, kGrip), s.wait(.3f); assert(s.rises[kPadCross] == 1); s.d.carries = false; s.forget();
    s.move(L, -.25f, -.5f, -.1f, .5f), s.press(L, kGrip), s.wait(.2f), s.let_go(L, kGrip), s.wait(.2f); assert(s.rises[kPadCross] == 1); s.forget();   // (low beside the player)
    // held high and near, or moved fast past something, or with the sword out: nothing is taken
    s.move(R, .1f, -.1f, -.15f, .5f), s.press(R, kGrip), s.wait(.3f), s.let_go(R, kGrip), s.wait(.1f); assert(s.rises.empty());
    s.place(R, -.4f, -.5f, -.45f), s.step(5); for (int i = 0; i < 20; i++) { s.place(R, -.4f + .04f * i, -.5f, -.45f); if (i == 10) s.press(R, kGrip); s.step(); } s.let_go(R, kGrip), s.wait(.3f); assert(s.rises.empty());
    s.d.drawn = kSword, s.move(R, .1f, -.5f, -.45f, .8f), s.press(R, kGrip), s.wait(.3f), s.let_go(R, kGrip), s.wait(.1f); assert(s.rises.empty());
}
static void aiming() {   // while he aims, the right hand's turning is a controller's with a gyroscope (the axes are a pad's: right, up, to the player)
    Sim s; const auto near = [](float a, float b) { return std::fabs(a - b) < .05f; };
    s.turn(R, .5f, 0), s.step(), s.turn(R, .7f, 0), s.step(); assert(s.out.gyro[0] == 0 && s.out.gyro[1] == 0 && s.out.gyro[2] == 0 && near(s.out.accel[1], 1));
    s.d.aims = true, s.step(30); assert(s.out.motion && near(s.out.gyro[1], 0));
    for (int i = 0; i < 30; i++) s.turn(R, .7f + .02f * (i + 1), 0), s.step(); assert(near(s.out.gyro[1], 1.2f) && near(s.out.gyro[0], 0) && near(s.out.accel[1], 1)); s.step(60);
    for (int i = 0; i < 30; i++) s.turn(R, 1.3f, .01f * (i + 1)), s.step(); assert(near(s.out.gyro[0], .6f) && near(s.out.gyro[1], 0) && near(s.out.accel[1], std::cos(.3f)) && near(std::fabs(s.out.accel[2]), std::sin(.3f)));
    s.h[R].tracked = false, s.step(3); assert(s.out.gyro[0] == 0 && s.out.gyro[1] == 0); s.h[R].tracked = true, s.turn(R, -1, 0), s.step(2); assert(near(s.out.gyro[1], 0));   // (found again somewhere else: no flick)
    s.press(R, kTrigger), s.h[R].trigger = 1, s.step(); assert(s.only(kPadR2) && s.out.r2 == 1);
    s.d.free = true; for (int i = 0; i < 30; i++) s.turn(R, -1 + .02f * (i + 1), 0), s.step(); assert(s.out.gyro[1] == 0 && s.out.motion);   // (from his eyes the hand itself aims: host/oot_aim.h)
}
static void between() {
    // what Link does, from the game's own word for it and what he has drawn
    { const Doing bow = doing_of(0x2000041, kHeld), pot = doing_of(0x6000001, 0), rest = doing_of(0x410, kSword); assert(bow.aims && !bow.carries && pot.carries && !pot.aims && !rest.aims && !rest.carries && rest.drawn == kSword); }
    // a grip held when a text or a menu comes is not L1 or R1 there, which turn pages; let go and pressed again it is
    Sim s; s.d.drawn = kShield; s.press(R, kGrip), s.wait(.2f); assert(s.only(kPadL2)); s.d.playing = false, s.wait(.2f); assert(s.only(0)); s.let_go(R, kGrip), s.step(), s.press(R, kGrip), s.step(); assert(s.only(kPadR1));
    s.d.playing = true, s.wait(.2f); assert(s.only(0)); s.let_go(R, kGrip), s.step(2); s.forget();
    // gestures off: the grips are L1 and R1 in play too, and the hands do nothing of themselves
    s.d.gestures = false; s.press(R, kGrip), s.step(2); assert(s.only(kPadR1)); s.let_go(R, kGrip), s.step(); s.forget(); swing(s, R), s.wait(.3f); assert(s.rises.empty());
    // one of them alone, and none
    Sim o; o.h[L] = Hand{}; o.press(R, kA), o.step(); assert(o.only(kPadCross) && o.out.present); o.h[R] = Hand{}; o.step(); assert(o.only(0) && !o.out.present && !o.out.motion);
}
int main() {
    menus(), small_buttons(), items(), back(), strikes(), things(), aiming(), between();
    {   // the fist round a handle: 32 degrees up from where the controller's own front points (Ghost-VR's measure)
        Pose p{{1, 2, 3}, {0, 0, 0, 1}}; const float ahead[3] = {0, 0, -1}; float d[3]; const Pose g = grip_of(p); rotate(g.quat, ahead, d); assert(g.pos[1] == 2 && std::fabs(d[1] - .5299f) < 1e-3f && std::fabs(d[2] + .8480f) < 1e-3f);
        p.quat[1] = p.quat[3] = .70710678f; rotate(grip_of(p).quat, ahead, d); assert(std::fabs(d[0] + .8480f) < 1e-3f && std::fabs(d[1] - .5299f) < 1e-3f && std::fabs(d[2]) < 1e-3f);
    }
    std::puts("hands: ok");
}
'''
GEAR = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t x[32]; } Ctx;
typedef void (*A64Fn)(Ctx *c);
static uint8_t memory[0x8000];
#define HOS_HEAP_BASE 0x1000ULL
static void *hos_guest_range(uint64_t a, uint64_t n) { return a + n <= sizeof memory ? memory + a : NULL; }
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; assert(a >= 0x1000 && a + 8 <= sizeof memory); memcpy(&v, memory + a, 8); return v; }
static uint32_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; assert(a >= 0x1000 && a + 4 <= sizeof memory); memcpy(&v, memory + a, 4); return v; }
static uint8_t recomp_load8(Ctx *c, uint64_t a) { (void)c; assert(a >= 0x1000 && a < sizeof memory); return memory[a]; }
static int calls; static uint64_t called_for, called_place, called, looked;
static void any(Ctx *c) { calls++, called = looked, called_for = c->x[0], called_place = c->x[1], assert(!(c->x[31] & 15) && c->x[31] < 0x7777), memset(c, 0xee, sizeof *c); }
static A64Fn a64_lookup(uint64_t a) { return a == 0x804c8690ULL || a == 0x806d6820ULL || a == 0x80e54c70ULL ? looked = a, any : NULL; }
#define __PROSPERO__
#include "host/headset_hooks.h"
static void hos_log(const char *f, ...) { (void)f; }
#include "host/oot_gear.h"
static void put64(uint64_t a, uint64_t v) { memcpy(memory + a, &v, 8); }
static void put32(uint64_t a, uint32_t v) { memcpy(memory + a, &v, 4); }
enum { PARTS = 0x1000, USER = 0x1400 };
/* a thing in one of the places of Link's equipment, as the game has it */
static uint64_t thing(int place, uint32_t state) {
    const uint64_t entry = 0x3000 + 0x800 * place, actor = entry + 0x80, parts = entry + 0x300, equipment = entry + 0x500, handle = USER + 0x20 + 0x18 * place;
    put64(handle + 8, entry), put32(handle + 0x10, 7 + place), put32(entry + 0x48, 7 + place), put64(entry + 0x40, actor), put64(actor + 0x270, parts), put64(parts + 0x1d8, equipment);
    memory[equipment + 0x98] = 1, put32(equipment + 0x9c, state); return equipment;
}
int main(void) {
    static Ctx c, was;
    for (int i = 0; i < 8; i++) put32(USER + 0x20 + 0x18 * i + 0x10, UINT32_MAX);   /* (nothing there) */
    assert(oot_gear_drawn(&c, PARTS) == 0); put64(PARTS + 0x200, USER); assert(oot_gear_drawn(&c, PARTS) == 0);
    const uint64_t sword = thing(0, 1), shield = thing(4, 1); assert(oot_gear_drawn(&c, PARTS) == 0x11);
    put32(sword + 0x9c, 2), put32(shield + 0x9c, 0); assert(oot_gear_drawn(&c, PARTS) == 0);                      /* (on his back) */
    put32(sword + 0x9c, 1), memory[sword + 0x98] = 0; assert(oot_gear_drawn(&c, PARTS) == 0); memory[sword + 0x98] = 1;
    thing(1, 1); assert(oot_gear_drawn(&c, PARTS) == 3);
    put32(USER + 0x20 + 0x10, 99); assert(oot_gear_drawn(&c, PARTS) == 2);                                        /* (the place has had another thing since) */
    put64(USER + 0x20 + 0x18 + 8, 0x7ffffff0), put64(USER + 0x20 + 0x18 * 4 + 8, 0x3001); assert(oot_gear_drawn(&c, PARTS) == 0);   /* (no memory of the game's) */
    /* what the hands ask for: one place by the game's own call for it, everything by the one for an event; all of the thread is as it was after it */
    for (int i = 0; i < 32; i++) c.x[i] = 0x7000 + i; c.x[31] = 0x7777; was = c;
    put32(USER + 0x20 + 0x10, 7), put64(USER + 0x20 + 0x18 * 4 + 8, 0x3000 + 0x800 * 4), put32(shield + 0x9c, 0), put32(sword + 0x9c, 0);
    oot_gear_ask(&c, 0x5550, PARTS, 0); assert(!calls);
    oot_gear_ask(&c, 0x5550, PARTS, HEADSET_TAKE_SWORD); assert(calls == 1 && called == 0x806d6820 && called_for == USER && called_place == 0 && !memcmp(&c, &was, sizeof c));
    oot_gear_ask(&c, 0x5550, PARTS, HEADSET_TAKE_SHIELD); assert(calls == 2 && called == 0x806d6820 && called_place == 4);
    oot_gear_ask(&c, 0x5550, PARTS, HEADSET_STOW_SHIELD | HEADSET_TAKE_SWORD); assert(calls == 4 && called == 0x806d6820 && called_place == 0);
    oot_gear_ask(&c, 0x5550, PARTS, HEADSET_STOW_SWORD); assert(calls == 5 && called == 0x80e54c70 && called_for == USER && called_place == 0);
    oot_gear_ask(&c, 0x5550, PARTS, HEADSET_STOW_THING); assert(calls == 7 && called == 0x80e54c70 && called_place == 3);   /* (what his hands hold is in one of two places) */
    oot_gear_ask(&c, 0x5550, PARTS, HEADSET_STOW_ALL); assert(calls == 8 && called == 0x804c8690 && called_for == 0x5550 && !memcmp(&c, &was, sizeof c));
    put64(PARTS + 0x200, 0), oot_gear_ask(&c, 0x5550, PARTS, HEADSET_TAKE_SWORD | HEADSET_STOW_SHIELD); assert(calls == 8);   /* (no equipment: nothing to call it with) */
    puts("gear: ok"); return 0;
}
'''
PAD = r'''
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "host/headset_hands.h"
enum { PAD_L3 = 2, PAD_R3 = 4, PAD_L1 = 0x400, PAD_R1 = 0x800, PAD_CROSS = 0x4000, PAD_SQUARE = 0x8000 };
struct pad_sample { uint32_t buttons; uint8_t left_x, left_y, right_x, right_y, l2, r2; float accel[3], gyro[3]; };
static int walked, looked; static float stick_x;
void hos_headset_stick(float *x, float *y, int lock) { (void)lock; walked++; const float t = *x; *x = -*y, *y = t; }   /* (the head is turned a quarter) */
void hos_headset_look(float *x, float *y, int lock) { (void)lock; looked++; stick_x = *x; *x = *y = 0; }
@SOURCE@
int main(void) {
    const struct pad_sample rest = {.left_x = 128, .left_y = 128, .right_x = 128, .right_y = 128};
    struct headset_hands h = {.buttons = PAD_SQUARE, .left = {1, 0}, .right = {0, -.5f}, .l2 = 1};
    /* beside a DualSense: the buttons of both, of each stick and trigger the one that is pushed further */
    struct pad_sample s = rest; s.buttons = PAD_CROSS, s.left_x = 100, s.right_x = 255, s.r2 = 90; pad_add_hands(&s, &h);
    assert(s.buttons == (PAD_CROSS | PAD_SQUARE) && s.left_x == 255 && s.left_y == 128 && s.right_x == 255 && s.right_y == 128 && s.l2 == 255 && s.r2 == 90);
    s = rest, pad_add_hands(&s, &h); assert(s.right_x == 128 && s.right_y > 185 && s.right_y < 197);   /* (down is more in the pad's numbers) */
    h = (struct headset_hands){.left = {NAN, 7}, .l2 = -3, .r2 = NAN}; s = rest, pad_add_hands(&s, &h); assert(s.left_x == 128 && s.left_y == 0 && s.l2 == 0 && s.r2 == 0 && s.buttons == 0);
    /* forward is where the player looks, and the right stick turns them, but not in the game's two item menus: L1's is pointed at with the right stick, R1's turned with the left */
    s = rest, s.left_y = 0, s.right_x = 255, pad_turn_sticks(&s); assert(walked == 1 && looked == 1 && s.left_x == 0 && s.left_y > 125 && s.right_x == 128);
    s = rest, s.buttons = PAD_L1, s.left_y = 0, s.right_x = 255, pad_turn_sticks(&s); assert(walked == 2 && s.right_x == 255 && stick_x == 0);   /* (the player does not go on turning meanwhile) */
    s = rest, s.buttons = PAD_R1, s.left_y = 0, s.left_x = 200, pad_turn_sticks(&s); assert(walked == 2 && s.left_x == 200 && s.left_y == 0);
    puts("pad: ok"); return 0;
}
'''
def between(text, start, end):
    i = text.index(start); return text[i:text.index(end, i) + len(end)]
def c_test(code):
    with tempfile.TemporaryDirectory() as d:
        s = Path(d) / 't.c'; s.write_text(code); exe = Path(d) / 't'
        subprocess.run([shutil.which('clang') or shutil.which('gcc'), '-std=gnu11', '-g', '-Wall', '-Wno-unused-function', '-Wno-misleading-indentation', '-Wno-pointer-bool-conversion', '-Wno-address', '-iquote', str(ROOT), str(s), '-lm', '-o', str(exe)], check=True)
        print(subprocess.run([str(exe)], check=True, capture_output=True, text=True, timeout=60).stdout.strip())
def main():
    c_test(GEAR)
    platform = (ROOT / 'host/ps5/platform.c').read_text()
    c_test(PAD.replace('@SOURCE@', ''.join(between(platform, f'\nstatic void\n{name}(', '\n}\n') for name in ('pad_turned', 'pad_turn_sticks', 'pad_add_hands'))))
    # the hands are read before the DualSense and added after it; with the headset taken off the pad is the DualSense alone again
    poll = between(platform, '\npad_poll(struct pad *pad)', '\n}\n')
    assert poll.index('hos_headset_hands(') < poll.index('scePadRead(') < poll.index('pad_add_hands(') < poll.index('(void)pad_player(0, pad);')
    main_c = between((ROOT / 'host/hos_main.c').read_text(), 'void hos_oot_lift_player(Ctx *c, uint64_t actor) {', '\n}\n')
    assert main_c.index('headset_link(') < main_c.index('headset_doing(') < main_c.index('oot_gear_ask(c, actor, components, oot_blade_link(c, actor, components, headset_gear(), drawn, hands && !oot_event_playing(c)));')
    # what the hands ask for has the same numbers on both sides
    names = {'TAKE_SWORD': 'kTakeSword', 'STOW_SWORD': 'kStowSword', 'TAKE_SHIELD': 'kTakeShield', 'STOW_SHIELD': 'kStowShield', 'STOW_THING': 'kStowThing', 'STOW_ALL': 'kStowAll'}
    hook_text, hand_text = ((ROOT / p).read_text() for p in ('host/headset_hooks.h', 'gpu/headset/hands.h'))
    for a, b in names.items(): assert re.search(rf'#define HEADSET_{a} (\d+)u', hook_text).group(1) == re.search(rf'\b{b} = (\d+)', hand_text).group(1), a
    # the ocarina waits for its notes, two of which are L1 and R1: said with what he has drawn, by the same bit on both sides
    assert 'const uint32_t drawn = oot_gear_drawn(c, components);' in main_c and 'headset_doing(state, drawn | (hos_oc_wait == 1 ? HEADSET_NOTES : 0u));' in main_c
    assert '#define HEADSET_NOTES 0x80000000u' in (ROOT / 'host/headset_hooks.h').read_text() and 'kNotes = 1u << 31' in (ROOT / 'gpu/headset/hands.h').read_text()
    cxx = shutil.which('clang++') or shutil.which('g++')
    with tempfile.TemporaryDirectory() as d:
        s = Path(d) / 't.cpp'; s.write_text(CODE); exe = Path(d) / 't'
        subprocess.run([cxx, '-std=c++20', '-O1', '-g', '-Wall', '-Wno-misleading-indentation', *(['-fsanitize=address,undefined'] if sys.platform != 'win32' else []), '-iquote', str(ROOT), str(s), '-o', str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        assert not r.returncode, r.stdout + r.stderr[-3000:]
        print(r.stdout.strip())
    # the library's own reading of a controller (third_party/psvr2/psvr2.c): Options short and held are two things, and Create is nothing, whatever the console lets through
    c = (ROOT / 'third_party/psvr2/psvr2.c').read_text()
    def part(start, end='\n}\n'): i = c.index(start); return c[i:c.index(end, i) + len(end)]
    code = '#include <assert.h>\n#include <pthread.h>\n#include <stdio.h>\n#include <stdint.h>\n#include <string.h>\n#define XRLOG(...) ((void)0)\nstatic pthread_mutex_t pad_lock = PTHREAD_MUTEX_INITIALIZER;\n' + re.search(r'enum \{\s*PSVR2_BTN_TRIGGER.*?\};', (ROOT / 'third_party/psvr2/psvr2.h').read_text(), re.S).group(0) + \
        part('enum {\n    PAD_L3', '};\n') + 'typedef struct { float v[7]; } xr_glide; typedef struct { uint32_t buttons; } psvr2_controller; typedef struct { uint32_t b; } pad_data_t;\n' + \
        part('static struct {\n    int init;\n    /* Sense: pad handles', '.wheel_peek = -1};\n') + part('enum { MENU_HOLD_US', '};\n') + \
        'static uint64_t clock_us = 5000000; static uint64_t psvr2_now_us(void) { return clock_us; }\nstatic uint32_t pressed; static int scePadVrControllerReadState(int h, uint8_t *raw) { (void)h; memcpy(raw, &pressed, 4); raw[4] = raw[5] = 128; raw[0x40] = 1; return 0; }\n' + \
        'static void log_bytes_changed(const char *w, int s, const uint8_t *n, uint8_t *l, size_t c) { (void)w, (void)s, (void)n, (void)l, (void)c; }\n' + \
        part('static int menu_hold(') + part('static float stick_axis(') + part('static uint32_t pad_bits_to_btn(') + 'static uint32_t sense_touch[2];\n' + part('static float sense_trigger(') + part('static void sense_read(') + part('int psvr2_take_recenter(void)') + \
        '''
static uint32_t seen; static void hold(int side, uint32_t b, int ms) { seen = 0; for (int i = 0; i < ms; i += 8) { pressed = b, clock_us += 8000, sense_read(side); seen |= P.sense_buttons[side]; } for (int i = 0; i < 400; i += 8) { pressed = 0, clock_us += 8000, sense_read(side); seen |= P.sense_buttons[side]; } assert(!P.sense_buttons[side]); }
int main(void) {
    hold(1, PAD_OPTIONS, 200); assert(seen == PSVR2_BTN_MENU && !psvr2_take_recenter());
    hold(1, PAD_OPTIONS, 1500); assert(seen == PSVR2_BTN_MENU_HELD && !psvr2_take_recenter());
    for (int side = 0; side < 2; side++) for (int ms = 200; ms < 2000; ms += 1300) { hold(side, PAD_CREATE, ms); assert(!seen && !psvr2_take_recenter()); }
    hold(1, PAD_OPTIONS | PAD_CREATE, 200); assert(seen == PSVR2_BTN_MENU);
    for (int ms = 0; ms < 1500; ms += 8) menu_hold(2, 1, clock_us += 8000); assert(psvr2_take_recenter());   /* (a DualSense's Options, held: straight ahead) */
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as d:
        s = Path(d) / 't.c'; s.write_text(code); exe = Path(d) / 't'
        subprocess.run([shutil.which('clang') or 'gcc', '-std=gnu11', '-O1', '-Wno-unused', str(s), '-o', str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60); assert not r.returncode, r.stdout + r.stderr[-3000:]
    # the buttons' numbers are the console's (host/ps5/platform.h), and the hands' those of the library
    hands, pad, lib = ((ROOT / p).read_text() for p in ('gpu/headset/hands.h', 'host/ps5/platform.h', 'third_party/psvr2/psvr2.h'))
    ours = {k.upper(): int(v, 16) for k, v in re.findall(r'\bkPad(\w+) = (0x[0-9a-f]+)', hands)}
    theirs = {k: int(v, 16) for k, v in re.findall(r'\bPAD_(\w+) = (0x[0-9A-Fa-f]+)', pad)}
    theirs['TOUCH'] = theirs.pop('TOUCH_PAD')
    for k in ('L2', 'R2'): theirs[k] = int(re.search(rf'\bPAD_{k}\b\D*(0x[0-9A-Fa-f]+)', (ROOT / 'third_party/psvr2/psvr2.c').read_text()).group(1), 16)
    assert len(ours) == 16 and all(theirs[k] == v for k, v in ours.items()), (ours, theirs)
    for name, theirs in (('Trigger', 'TRIGGER'), ('Grip', 'GRIP'), ('A', 'A'), ('B', 'B'), ('X', 'X'), ('Y', 'Y'), ('Menu', 'MENU'), ('MenuHeld', 'MENU_HELD'), ('Stick', 'STICK')):
        assert re.search(rf'\bk{name} = 1u << (\d)', hands).group(1) == re.search(rf'PSVR2_BTN_{theirs} = 1u << (\d)', lib).group(1), name
    print('PASS: the Sense controllers: their buttons, the sword over the shoulder, strikes, the shield, things taken and thrown, aiming')
if __name__ == '__main__':
    main()
