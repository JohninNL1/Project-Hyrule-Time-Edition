"""The PS VR2: where the head is, the large screen in front of it, the pictures' queue, the headset recognised on USB, and a whole session
with a headset of the test's own: put on, tracking lost, taken off, put on again, the title closed (gpu/headset, third_party/psvr2)."""
from pathlib import Path
import json, os, re, shutil, subprocess, sys, tempfile
ROOT = Path(__file__).resolve().parents[1]
LOGIC = r'''
#include "gpu/headset/headset.h"
#include <cassert>
#include <cmath>
#include <cstdio>
using namespace headset;
static bool near(float a, float b, float e = 1e-3f) { return std::fabs(a - b) < e; }
static Pose turned(float yaw, float pitch, float x, float y, float z) {
    // yaw about up, then pitch about right
    const float a = std::sin(yaw / 2), b = std::cos(yaw / 2), c = std::sin(pitch / 2), d = std::cos(pitch / 2);
    return {{x, y, z}, {b * c, a * d, -a * c, b * d}};
}
static void eyes_of(const Pose& h, Pose e[2]) {
    for (int i = 0; i < 2; i++) {
        const float side[3] = {i ? .032f : -.032f, 0, 0};
        float o[3]; rotate(h.quat, side, o);
        e[i] = h; for (int k = 0; k < 3; k++) e[i].pos[k] += o[k];
    }
}
static bool centred(Centre& c, const Pose& h, Tracking& t) {
    Pose e[2]; eyes_of(h, e); bool good = false;
    for (int i = 0; i < 8; i++) good = c.update(h, e, t);
    return good;
}
int main() {
    const float lens[4] = {1.84f, .95f, 1.33f, 1.33f};
    // put on while looking 40 degrees left and 20 down, at 1.6 m: the screen is straight ahead of that, level, at the eyes' height
    Centre c; Tracking t{}; std::copy(lens, lens + 4, t.tangents);
    const Pose start = turned(.7f, -.35f, .4f, 1.6f, -.2f);
    { Pose e[2]; eyes_of(start, e); assert(!c.update(start, e, t)); }   // (one look is not steady yet)
    assert(centred(c, start, t));
    const Screen s = kScreen;
    // now the head level and straight: the middle of both eyes' forward direction is the middle of the screen
    assert(centred(c, turned(.7f, 0, .4f, 1.6f, -.2f), t));
    for (int e = 0; e < 2; e++) {
        const float fx = e == 0 ? lens[0] / (lens[0] + lens[1]) : lens[1] / (lens[0] + lens[1]);   // (straight ahead in this eye's picture)
        float u, v; assert(screen_at(t, s, e, fx, .5f, &u, &v));
        assert(near(u, .5f + (e ? .032f : -.032f) / (2 * s.half_w)) && near(v, .5f));
        assert(!screen_at(t, s, e, e ? .999f : .001f, .5f, &u, &v));      // (far out to the side: beside the screen)
    }
    // the picture is not mirrored and not upside down: more to the right in the eye is more to the right on the screen
    { float u0, v0, u1, v1; assert(screen_at(t, s, 0, .60f, .45f, &u0, &v0) && screen_at(t, s, 0, .66f, .55f, &u1, &v1)); assert(u1 > u0 && v1 > v0); }
    // the head turned right: the screen stays where it is, so straight ahead is its right part
    assert(centred(c, turned(.7f - .2f, 0, .4f, 1.6f, -.2f), t));
    { float u, v; assert(screen_at(t, s, 0, lens[0] / (lens[0] + lens[1]), .5f, &u, &v)); assert(near(u, .5f + (std::tan(.2f) * s.distance - .032f * std::cos(.2f)) / (2 * s.half_w), .01f)); }
    // looking away from it: nothing of it, also not its mirror image behind the head
    assert(centred(c, turned(.7f + 3.14159f, 0, .4f, 1.6f, -.2f), t));
    for (int e = 0; e < 2; e++) for (int i = 0; i < 9; i++) { float u, v; assert(!screen_at(t, s, e, i / 8.f, .5f, &u, &v)); }
    // a pose that is none
    { Pose bad = start; bad.quat[0] = 3; Pose e[2]; eyes_of(start, e); assert(!c.update(bad, e, t)); }
    // recentred: ahead is where the head looks now
    c.reset(); assert(centred(c, turned(-1.2f, 0, 0, 1.2f, 0), t));
    { float u, v; assert(screen_at(t, s, 1, lens[1] / (lens[0] + lens[1]), .5f, &u, &v)); assert(near(u, .5f + .032f / (2 * s.half_w)) && near(v, .5f)); }

    // the pictures: the newest that is finished is shown, older ones are free at once, the one shown stays until two pictures later
    Queue q; Pose p{{0, 0, 0}, {0, 0, 0, 1}};
    uint64_t marks[kBuffers]{};
    const int a = q.reserve(p), b = q.reserve(p), d = q.reserve(p);
    assert(a > 0 && b > 0 && d > 0 && a != b && b != d && a != d);
    q.publish(a, 11), q.publish(b, 12), q.publish(d, 13);
    assert(q.latest(marks, 1) < 0);
    marks[a] = 11, marks[b] = 12;
    assert(q.latest(marks, 1) == b && q.slots[a].status == Queue::Free);
    q.shown(b, 1); assert(q.latest(marks, 2) < 0 && q.slots[b].status == Queue::Visible);
    marks[d] = 13; assert(q.latest(marks, 2) == d); q.shown(d, 2);
    assert(q.slots[b].status == Queue::Cooling); q.latest(marks, 3); assert(q.slots[b].status == Queue::Cooling);
    q.latest(marks, 4); assert(q.slots[b].status == Queue::Free);
    // a mark left by the picture before in the same place does not count
    const int again = q.reserve(p); q.publish(again, 20); assert(q.latest(marks, 5) < 0);
    // given up, and from before the headset was put on again
    const int gone = q.reserve(p); q.publish(gone, 0); assert(q.slots[gone].status == Queue::Free);
    // what became of them, for the log: finished after so many looks, passed by a newer one that was finished with it, and none free
    { Queue k; uint64_t m[kBuffers]{}; const int i = k.reserve(p), j = k.reserve(p); k.publish(i, 1), k.publish(j, 2); k.latest(m, 1); m[i] = 1, m[j] = 2; assert(k.latest(m, 2) == j);
      assert(k.fate.after[1] == 2 && k.fate.passed == 1 && !k.fate.none); while (k.reserve(p) > 0) {} assert(k.fate.none == 1);
      const int q1 = k.displaying; (void)q1; for (int n = 0; n < 61; n++) k.latest(m, 3 + n); assert(k.stuck() == 0);
      Queue w; const int b1 = w.reserve(p); w.publish(b1, 77); for (int n = 0; n < 61; n++) w.latest(m, n); assert(w.stuck() == 1);   // (its number never came)
      Queue l; const int a1 = l.reserve(p); l.publish(a1, 1), m[a1] = 1; l.latest(m, 1); assert(l.fate.after[0] == 1 && !l.fate.passed); }
    // one that is being read (a test's picture on its way to a file) is not drawn over
    { Queue k; uint64_t m[kBuffers]{}; const int i = k.reserve(p); k.publish(i, 1), m[i] = 1; assert(k.latest(m, 1) == i); k.shown(i, 1), k.kept = i; const int j = k.reserve(p); k.publish(j, 2), m[j] = 2;
      assert(k.latest(m, 2) == j); k.shown(j, 2); k.latest(m, 90); assert(k.slots[i].status == Queue::Cooling); k.kept = 0; k.latest(m, 91); assert(k.slots[i].status == Queue::Free); }
    // the pretended headset keeps its own time: what took too long is time gone by, not frames in a hurry
    { Pace t; assert(t.next(1000) == 1 && t.at == 1000 + 16667); assert(t.next(9000) == 1 && t.at == 1000 + 2 * 16667); assert(t.next(1000 + 5 * 16667 + 5) == 4 && t.at == 1000 + 6 * 16667); }
    q.epoch++; marks[again] = 20; assert(q.latest(marks, 6) < 0 && q.slots[again].status == Queue::Free);
    // no place left: none given, never one that is shown
    Queue full; int n = 0; while (full.reserve(p) > 0) n++; assert(n == kBuffers - 1);

    // USB: Sony's 054c:0cde only
    uint8_t dd[18] = {18, 1, 0, 3, 0, 0, 0, 9, 0x4c, 0x05, 0xde, 0x0c}; assert(usb_is_headset(dd));
    dd[10] = 0xe6; assert(!usb_is_headset(dd)); dd[10] = 0xde, dd[8] = 0x4d; assert(!usb_is_headset(dd));
    std::puts("logic: ok");
}
'''
WORLD = r'''
#include "gpu/headset/world.h"
#include <cassert>
#include <cstdio>
using namespace headset;
static bool near(float a, float b, float e = 1e-3f) { return std::fabs(a - b) < e; }
static Tracking head(float yaw, float pitch, float x, float y, float z) {
    Tracking t{};
    const float a = std::sin(yaw / 2), b = std::cos(yaw / 2), c = std::sin(pitch / 2), d = std::cos(pitch / 2);
    const float q[4] = {b * c, a * d, -a * c, b * d};
    for (int e = 0; e < 2; e++) {
        std::copy(q, q + 4, t.q[e]);
        const float side[3] = {e ? .032f : -.032f, 0, 0}; float o[3]; rotate(q, side, o);
        t.eye[e][0] = x + o[0], t.eye[e][1] = y + o[1], t.eye[e][2] = z + o[2];
    }
    const float lens[4] = {1.84f, .95f, 1.33f, 1.33f}; std::copy(lens, lens + 4, t.tangents);
    return t;
}
// a place in the world as the camera sees it: right, up, towards the player
static void seen(const float m[12], const float p[3], float r[3]) { for (int i = 0; i < 3; i++) r[i] = m[i * 4] * p[0] + m[i * 4 + 1] * p[1] + m[i * 4 + 2] * p[2] + m[i * 4 + 3]; }
static void projection(const Lens& l, float p[16]) {
    std::fill(p, p + 16, 0.f); p[0] = 1 / l.x, p[5] = 1 / l.y, p[2] = .0004f, p[6] = -.0003f, p[10] = -1.0002f, p[11] = -.2f, p[14] = -1;
}
static void times(const float p[16], const float m[12], float r[16]) {
    float v[16]{}; std::copy(m, m + 12, v); v[15] = 1;
    for (int i = 0; i < 4; i++) for (int k = 0; k < 4; k++) { r[i * 4 + k] = 0; for (int j = 0; j < 4; j++) r[i * 4 + k] += p[i * 4 + j] * v[j * 4 + k]; }
}
int main() {
    const float cam[3] = {100, 12, -40}, link[3] = {100, 11, -46};   // (6 m behind Link, 9.5 degrees down)
    float m[12], r[3];
    // looking straight ahead: Link in front, below the middle; the horizon is level
    world_view(cam, link, head(0, 0, 0, 0, 0), m);
    seen(m, link, r); assert(near(r[0], 0) && near(r[1], -1) && near(r[2], -6));
    { const float high[3] = {100, 13, -46}; seen(m, high, r); assert(near(r[0], 0) && near(r[1], 1)); }
    // the head to the left: what is ahead goes to the right. Up: it goes down
    world_view(cam, link, head(.5f, 0, 0, 0, 0), m); seen(m, link, r); assert(near(r[0], 6 * std::sin(.5f)) && near(r[1], -1));
    world_view(cam, link, head(0, .3f, 0, 0, 0), m); seen(m, link, r); assert(near(r[0], 0) && r[1] < -2.5f && r[1] > -3.f);
    // the head moves 20 cm to the right and 10 cm up, 30 cm forward: so does the camera, along where the game's one looks
    world_view(cam, link, head(0, 0, .2f, .1f, -.3f), m); seen(m, link, r); assert(near(r[0], -.2f) && near(r[1], -1.1f) && near(r[2], -5.7f));
    { const float side[3] = {94, 12, -40}; world_view(cam, side, head(0, 0, .2f, 0, 0), m); seen(m, side, r); assert(near(r[0], -.2f) && near(r[2], -6)); }
    // a camera that looks 50 degrees down (from a ledge, or aiming): 30 of them are followed, without a step where that begins
    for (float deg : {-50.f, 50.f, 19.9f, 20.1f}) {
        const float a = deg * .0174533f, at[3] = {cam[0], cam[1] - 5 * std::sin(a), cam[2] - 5 * std::cos(a)};
        world_view(cam, at, head(0, 0, 0, 0, 0), m); seen(m, at, r);
        const float left = std::fabs(deg) > 20 ? 20.f : std::fabs(deg);
        assert(near(std::atan2(-r[1], -r[2]), std::copysign(left, deg) * .0174533f, 2e-3f));
    }
    // straight down there is no direction: nothing is written
    { const float down[3] = {100, 2, -40}; assert(!world_view(cam, down, head(0, 0, 0, 0, 0), m)); }
    // the lens holds all of both eyes' fields, and no more than a little
    const Lens l = lens_of(head(0, 0, 0, 0, 0).tangents);
    assert(l.x >= 1.84f && l.x < 1.9f && l.y >= 1.33f && l.y < 1.38f);
    // which head position a picture was drawn with: found from its own matrices, with the anti-aliasing's offset in them; another one is not
    float p[16], vp[16], other[12]; projection(l, p);
    world_view(cam, link, head(.10f, .02f, 0, 0, 0), m), world_view(cam, link, head(.12f, .02f, 0, 0, 0), other);
    times(p, m, vp);
    assert(drawn_with(p, vp, m) < .002f && drawn_with(p, vp, other) > kSame);
    { float moved[12]; world_view(cam, link, head(.10f, .02f, .05f, 0, 0), moved); assert(drawn_with(p, vp, moved) > kSame); }
    p[14] = 0; assert(drawn_with(p, vp, m) > kSame);   // (not a lens at all: a shadow map's)
    // the stick: forward stays the game camera's forward, wherever the head looks
    // the eyes' turn and place now, in the camera the picture was drawn with
    { const Tracking then = head(.3f, .1f, .1f, 1.2f, .2f); const Late l = late_of(then, then); assert(near(l.turned[3], 1) && near(l.moved[0][0], -.032f) && near(l.moved[1][0], .032f) && near(l.moved[0][1], 0) && near(l.moved[0][2], 0)); }
    { const Tracking then = head(1.5708f, 0, 0, 0, 0), now = head(1.5708f, 0, -.1f, 0, 0); const Late l = late_of(then, now);   // (looking to -x, and moved that way: ahead)
      assert(near(l.moved[0][2], -.1f) && near(l.moved[1][2], -.1f) && near(l.moved[1][0], .032f)); }
    { const Late l = late_of(head(.2f, 0, 0, 0, 0), head(.5f, 0, 0, 0, 0)); assert(near(yaw_of(l.turned), .3f)); }
    // the game walks Link by the picture's camera, which has the head's turn in it (measured on the console, 2026-12-31: 2 to 4 degrees from it, up to 15
    // from its own): what the game does with the turned stick must be the game camera's forward and right, wherever the head looks
    { const Tracking t = head(1.5708f, 0, 0, 0, 0); const float ahead[3] = {0, 0, -1}; float d[3]; rotate(t.q[0], ahead, d); assert(near(d[0], -1) && near(d[2], 0));
      const float side[3] = {1, 0, 0}; float r[3]; rotate(t.q[0], side, r);
      const auto walks = [&](float x, float y, int k) { return x * r[k] + y * d[k]; };   // (the way he goes, in the game camera's own axes)
      float x = 0, y = 1; turn_stick(yaw_of(t.q[0]), &x, &y); assert(near(walks(x, y, 0), 0) && near(walks(x, y, 2), -1));
      x = 1, y = 0; turn_stick(yaw_of(t.q[0]), &x, &y); assert(near(walks(x, y, 0), 1) && near(walks(x, y, 2), 0)); }
    { float x = .3f, y = -.4f; turn_stick(0, &x, &y); assert(near(x, .3f) && near(y, -.4f)); }
    assert(near(yaw_of(head(.5f, .2f, 0, 0, 0).q[0]), .5f) && near(yaw_of(head(-2.f, -.2f, 0, 0, 0).q[0]), -2.f));
    // the HUD's panel: where the head looks at first; small looks leave it alone; it comes along with large ones, and never gets lost
    Follow f; f.update(head(.4f, 0, 0, 0, 0).q[0], .016f); assert(near(f.yaw, .4f));
    for (int i = 0; i < 200; i++) f.update(head(.4f + .15f, .1f, 0, 0, 0).q[0], .016f);
    assert(near(f.yaw, .4f) && near(f.pitch, 0));
    for (int i = 0; i < 300; i++) f.update(head(1.4f, .5f, 0, 0, 0).q[0], .016f);
    assert(near(f.yaw, 1.4f - kFree, .01f) && near(f.pitch, .5f - kFree, .01f));
    f.update(head(-2.f, 0, 0, 0, 0).q[0], .016f); assert(std::fabs(f.yaw + 2.f) <= kFar + 1e-3f);
    f.update(head(3.1f, 0, 0, 0, 0).q[0], .016f); for (int i = 0; i < 300; i++) f.update(head(-3.1f, 0, 0, 0, 0).q[0], .016f);
    assert(std::fabs(std::remainder(f.yaw + 3.1f, 6.2831853f)) <= kFree + .01f);   // (behind the player there is no jump round)
    // the panel straight ahead: the middle of the view is its middle, for both eyes together
    Follow g; const Tracking t = head(.4f, 0, .1f, .2f, .3f); g.update(t.q[0], .016f);
    const Tracking v = g.seen(t); assert(near(v.eye[0][0], -.032f) && near(v.eye[1][0], .032f) && near(v.eye[0][1], 0) && near(v.eye[0][2], 0) && near(v.q[0][3], 1));
    // ---- first person: from Link's eyes, 1.25 m above a child's feet and 1.6 m above an adult's, a hand before his face
    { Link l; l.place[0] = 3, l.place[1] = 10, l.place[2] = -7; float eye[3], at[3];
      first_person(l, 0, eye, at); assert(near(eye[0], 3) && near(eye[1], 11.25f) && near(eye[2], -7 - kFace) && near(at[2], eye[2] - 1) && near(at[0], 3) && near(at[1], eye[1]));
      l.child = false; first_person(l, 1.5707963f, eye, at); assert(near(eye[1], 11.6f) && near(eye[0], 3 - kFace) && near(at[0], eye[0] - 1) && near(at[2], eye[2]));
      // what he shoots at: along the hand that holds the bow; over it from the other one, when that was at it as the trigger went down; without hands where the head looks
      { Stance::Hand h[2]; Aim a; Stance s; float from[3], way[3]; uint64_t t = 1000000; s.head.pos[1] = 1.6f; a.ray(s, from, way); assert(near(from[1], 1.6f) && near(way[2], -1) && near(way[0], 0));
        h[0].there = h[1].there = true; h[0].at.pos[2] = -.5f, h[1].at.pos[0] = .4f; const float q = std::sqrt(.5f); h[0].at.quat[0] = q, h[0].at.quat[3] = q;   // (the thumb up)
        const auto go = [&](float trigger) { h[1].trigger = trigger, t += 100000, a.update(h, t), s.hand[0] = h[0], s.hand[1] = h[1], a.ray(s, from, way); };
        go(0); assert(near(from[2], -.5f) && near(way[0], 0) && near(way[1], 0) && near(way[2], -1)); go(1); assert(near(way[2], -1)); go(0), go(0), go(0), go(0);   // (the other hand far from it: one hand aims)
        h[1].at.pos[0] = .02f, h[1].at.pos[2] = -.45f; go(1); assert(near(way[2], -1)); h[1].at.pos[0] = .3f, h[1].at.pos[2] = -.1f; go(1); assert(near(way[0], -.6f) && near(way[2], -.8f)); go(0); assert(near(way[0], -.6f)); go(0), go(0), go(0), go(0); assert(near(way[0], 0));   // (let go: as it was for the shot, then again the one)
        h[0].there = false; go(0); assert(near(from[1], 1.6f)); }
      // the game's own aim follows by its stick: to the right and up is more, none when it is there; where it goes the other way (an option of the game's), so does the stick
      for (const float other : {1.f, -1.f}) { Steer s; uint64_t t = 1; float is[2] = {3.f, .2f}, out[2]; const float want[2] = {-2.9f, -.3f};
        for (int i = 0; i < 200; i++) { s.step(is, want, t += 16667, out); if (!i) assert(out[0] > 0 && out[1] < 0); is[0] += out[0] * .03f, is[1] += other * out[1] * .03f; } assert(std::fabs(std::remainder(is[0] - want[0], 6.2831853f)) < .04f && std::fabs(is[1] - want[1]) < .04f && !out[0] && !out[1]); }
      float v[12]; assert(world_view(eye, at, head(0, 0, 0, 0, 0), v)); const float ahead[3] = {eye[0] - 5, eye[1], eye[2]}; seen(v, ahead, r); assert(near(r[0], 0) && near(r[1], 0) && near(r[2], -5)); }
    // his face, eyes and hair hang before the eyes there: known by how many bytes of points they have, and by standing where he does
    assert(head_points(2912496) && head_points(1577752) && head_points(229440) && head_points(207360) && !head_points(0) && !head_points(207361));
    // which way he goes, as a direction to look in (0: to -z, to the left is more), for a test's log
    { Walk w; float yaw = 9, a[3] = {5, 1, 5}; assert(!w.step(a, 1000000, &yaw)); a[2] -= .1f; assert(!w.step(a, 1100000, &yaw)); a[2] -= .5f; assert(w.step(a, 1300000, &yaw) && near(yaw, 0));
      a[0] -= .6f; assert(w.step(a, 1600000, &yaw) && near(yaw, 1.5707963f)); a[1] += 1; assert(!w.step(a, 1900000, &yaw)); a[0] += 40; assert(!w.step(a, 2200000, &yaw)); }   // (stands, or was put elsewhere)
    // which way the room is turned: as the game's camera at the start; not after it when it swings; a step for each push of the stick; as the camera again after a gap
    { Heading h; uint64_t us = 5000000; const float step = .5235988f; const auto go = [&](float camera, float stick, bool lock = false, int n = 1, float by = .5235988f, float speed = 2.0943951f) { while (n--) h.update(camera, us += 16667, stick, lock, by, speed); return h.yaw; };
      assert(near(go(1.f, 0), 1.f)); assert(near(go(2.f, 0, false, 60), 1.f));
      assert(near(go(2.f, .9f, false, 30), 1.f - step) && near(go(2.f, .4f, false, 5), 1.f - step) && near(go(2.f, 0), 1.f - step) && near(go(2.f, -.9f), 1.f) && near(go(2.f, 0), 1.f));   // (right is less; held: once)
      us += 600000; assert(near(go(-1.f, .9f), -1.f)); assert(near(go(-1.f, .9f, false, 5), -1.f)); go(-1.f, 0);          // (a load: afresh, and a stick held through it turns nothing)
      const float was = go(-1.f, 0); go(-1.f, 1.f, false, 30, 0.f); assert(h.yaw < was - .9f && h.yaw > was - 1.2f);       // (no steps: as long as it is held, 120 degrees a second)
      // smoothly, at the speed asked for: a second of it, half a push slower than a whole one, a stick at rest not at all; and no step when steps are chosen with the stick still held
      for (const float speed : {.8726646f, 2.0943951f}) { h = {}; go(0.f, 0); assert(near(go(0.f, -1.f, false, 60, 0.f, speed), speed, .01f)); go(0.f, 1.f, false, 60, 0.f, speed); assert(near(h.yaw, 0, .01f)); }
      { h = {}; go(0.f, 0); const float half = go(0.f, -.575f, false, 30, 0.f), rest = go(0.f, .1f, false, 60, 0.f); assert(near(half, .5235988f, .01f) && near(rest, half)); }
      h = {}; go(0.f, 0); { const float there = go(0.f, .9f, false, 10, 0.f); assert(near(go(0.f, .9f, false, 10), there) && near(go(0.f, 0), there) && near(go(0.f, .9f), there - step)); }
      h = {}; go(3.f, 0); assert(near(go(-3.f, 0, true, 120), -3.f, .02f));                                               // (ZL held: to where the game looks, the short way round)
      h = {}; go(0.f, 0); const float turned = go(3.f, 0, true, 6); assert(turned > 0 && turned <= 2.f * 6 * .0167f + 1e-3f); }   // (and never in a jerk)
    puts("test_headset world: PASS");
}
'''
BETWEEN = r'''
#include "gpu/headset/between.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <vector>
using namespace headset;
static bool near(float a, float b, float e = 1e-3f) { return std::fabs(a - b) < e; }
struct Game { std::vector<Shown> all; };   // (what it draws, and when each is there for the eyes)
struct Seen { int steps = 0, real = 0, made = 0, held = 0, back = 0, wrong = 0; double least = 1e9, most = 0, lag = 0; };
// the eyes' thread: 59.94 times a second, from second a to second b
static Seen watch(const Game& g, double a, double b) {
    Seen r; Flow f; double last = 0;
    for (double now = 0; now < b * 1e6; now += 1e6 / 59.94) {
        Shown s[3]; int n = 0;
        for (size_t i = g.all.size(); i-- > 0 && n < 3;) if (g.all[i].arrived <= uint64_t(now)) s[n] = g.all[i], s[n].set = int(i), n++;
        const Pair p = f.choose(s, n, uint64_t(now));
        if (p.to < 0) { assert(!n); continue; }
        const double at = double(p.at);
        if (p.from >= 0) {   // (only between two that follow each other, and really between them)
            const Shown &x = g.all[size_t(p.from)], &y = g.all[size_t(p.to)];
            r.wrong += p.from != p.to - 1 || !y.follows || !(p.part > 0 && p.part < 1) || std::fabs(double(x.at) + p.part * double(y.at - x.at) - at) > 2;
        } else r.wrong += p.part != 1 || p.at != g.all[size_t(p.to)].at;
        if (now >= a * 1e6) {
            const double step = (at - last) / 1000;
            r.back += step < 0, r.held += step < .5, r.steps++, (p.from < 0 ? r.real : r.made)++;
            if (step >= .5) r.least = std::min(r.least, step), r.most = std::max(r.most, step);
            r.lag = std::max(r.lag, (now - at) / 1000);
        }
        last = at;
    }
    return r;
}
static uint32_t dice = 1;
static double chance() { dice = dice * 1664525 + 1013904223; return double(dice >> 8) / double(1 << 24); }
// a picture each `every` ms, more or less by `uneven`, there `late` ms after its world, more or less by `jitter`
static Game game(double every, double uneven, double late, double jitter, double seconds) {
    Game g; double t = 1e5;
    while (t < seconds * 1e6) {
        const uint64_t at = uint64_t(t), arrived = uint64_t(t + (late + jitter * (2 * chance() - 1)) * 1000);
        g.all.push_back({0, at, g.all.empty() ? arrived : std::max(arrived, g.all.back().arrived + 1000), !g.all.empty()});
        t += (every + uneven * (2 * chance() - 1)) * 1000;
    }
    return g;
}
int main() {
    const auto say = [](const char* what, const Seen& r) { printf("%-34s %d shown: %d real, %d made, %d held; steps of %.1f to %.1f ms, %.0f ms behind\n", what, r.steps, r.real, r.made, r.held, r.least, r.most, r.lag); };
    // a game held at 40: every one of the 60 is new, evenly spaced, and no more than one of its pictures later than it has to be
    { const Seen r = watch(game(25, 0, 50, 0, 12), 2, 11); say("40 a second", r);
      assert(!r.wrong && !r.back && !r.held && r.made > r.steps / 2 && r.least > 14 && r.most < 19.5 && r.lag < 50 + 25 + 2); }
    { const Seen r = watch(game(25, 1, 50, 5, 12), 2, 11); say("40, unevenly there", r);
      assert(!r.wrong && !r.back && r.held <= r.steps / 100 && r.least > 12 && r.most < 21 && r.lag < 50 + 25 + 14); }
    // the market: 38 and uneven; 30; and one that is as fast as the headset
    { const Seen r = watch(game(26.3, 4, 55, 5, 12), 2, 11); say("38, uneven", r); assert(!r.wrong && !r.back && r.held <= r.steps / 50 && r.lag < 55 + 27 + 20); }
    { const Seen r = watch(game(33.3, .5, 60, 2, 12), 2, 11); say("30 a second", r); assert(!r.wrong && !r.back && r.held <= r.steps / 100 && r.least > 13 && r.most < 20); }
    { const Seen r = watch(game(16.7, .2, 40, 1, 12), 2, 11); say("60 a second", r); assert(!r.wrong && !r.back && r.held <= r.steps / 50 && r.lag < 40 + 17 + 6); }
    // it stands still for a while: the last picture stays, nothing is made across the gap, and it goes on at once, not later than before
    { Game g = game(25, 0, 50, 0, 5); const Game more = game(25, 0, 50, 0, 6);
      for (Shown s : more.all) { s.at += 5200000, s.arrived += 5200000; g.all.push_back(s); }
      Flow f; int across = 0; double lag = 0;
      for (double now = 2e6; now < 11e6; now += 1e6 / 59.94) {
          Shown s[3]; int n = 0; for (size_t i = g.all.size(); i-- > 0 && n < 3;) if (g.all[i].arrived <= uint64_t(now)) s[n] = g.all[i], s[n].set = int(i), n++;
          const Pair p = f.choose(s, n, uint64_t(now));
          if (p.from >= 0 && g.all[size_t(p.to)].at - g.all[size_t(p.from)].at > 60000) across++;
          if (now > 6e6) lag = std::max(lag, (now - double(p.at)) / 1000);
      }
      assert(!across && lag < 50 + 25 + 2); }
    // another place from one picture to the next: the one before, then the new one
    { Game g = game(25, 0, 50, 0, 5); g.all[100].follows = false; const Seen r = watch(g, 1, 4); say("a cut", r); assert(!r.wrong && !r.back && r.held <= 2); }
    // nothing yet, one alone, times that make no sense
    { Flow f; Shown s[3]; assert(f.choose(s, 0, 5).to < 0); s[0] = {4, 1000, 2000, true}; const Pair p = f.choose(s, 1, 60000); assert(p.to == 4 && p.from < 0 && p.part == 1);
      s[1] = s[0], s[1].set = 5, s[1].at = 9000000; const Pair q = f.choose(s, 2, 70000); assert(q.from < 0 && (q.to == 4 || q.to == 5)); }
    // the head between two pictures: the short way round, and still a turn
    { Tracking a{}, b{}; const float half = .1f;
      for (int e = 0; e < 2; e++) a.q[e][1] = -std::sin(half), a.q[e][3] = -std::cos(half), b.q[e][1] = -std::sin(half), b.q[e][3] = std::cos(half), a.eye[e][0] = 1, b.eye[e][0] = 2, a.eye[e][3] = b.eye[e][3] = 0;
      a.tangents[0] = b.tangents[0] = 1.8f;
      const Tracking m = mixed(a, b, .5f); assert(near(std::fabs(m.q[0][3]), 1) && near(m.q[0][1], 0) && near(m.eye[1][0], 1.5f) && near(m.tangents[0], 1.8f));
      const Tracking n = mixed(a, b, 1), o = mixed(a, b, .25f); assert(near(n.q[0][1], b.q[0][1]) && near(n.eye[0][0], 2)); float l = 0; for (float v : o.q[1]) l += v * v; assert(near(l, 1)); }
    puts("test_headset between: PASS");
}
'''
SESSION = r'''
#include "gpu/headset/headset.h"
#include "gpu/headset/world.h"
#include "gpu/headset/hands.h"
#include "host/headset_hands.h"
#include "psvr2.h"
#include <atomic>
#include <mutex>
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <thread>
using namespace std::chrono_literals;
// ---- the headset of this test
static std::atomic<int> plugged{0}, worn{0}, seen{1}, calls{0}, opened{0}, output{0}, outputs{0}, shutdowns{0}, submits{0}, blacks{0}, last{0}, fail_output{0}, eyes_seen{0};
static uint64_t marks_mem[headset::kBuffers];
static std::atomic<float> yaw{0}, shown_yaw{9};
extern "C" void hos_headset_sticks(int both);
extern "C" int hos_headset_world(const float eye[3], const float at[3], float view[12]);
extern "C" float hos_headset_lens(float* angle);
extern "C" void hos_headset_stick(float* x, float* y, int lock);
extern "C" int hos_headset_first(void);
extern "C" void hos_headset_link(const float place[3], int child, int aims);
extern "C" void hos_headset_look(float* x, float* y, int lock);
extern "C" int hos_headset_hands(struct headset_hands* h);
namespace headset { bool first_arms(); bool arms_load(const char*) { return true; } void arms_report() {} }
extern "C" void hos_headset_doing(uint32_t state, uint32_t drawn);
extern "C" uint32_t hos_headset_gear(void);
extern "C" int hos_headset_eyes(void);
extern "C" int hos_headset_hold(int side, struct headset_hold* h);
extern "C" int hos_headset_aim(float from[3], float way[3]);
extern "C" void hos_headset_buzz(int side);
extern "C" void hos_headset_rumble(float how);
static psvr2_controller sense[2]; static std::mutex sense_lock; static std::atomic<int> polls{0}, recentre{0}; static std::atomic<float> shaken[2];
static void holds(int side, uint32_t buttons, float x, float y, float z, int sight = 9) {   // (from the head, the way the player looked ahead: .1 to the left)
    std::lock_guard g(sense_lock); psvr2_controller& c = sense[side]; c = {}; c.connected = c.tracked = c.source = 1, c.sight = sight, c.buttons = buttons, c.pose.quat[1] = std::sin(.05f), c.pose.quat[3] = std::cos(.05f);
    c.pose.pos[0] = x * std::cos(.1f) + z * std::sin(.1f), c.pose.pos[1] = 1.5f + y, c.pose.pos[2] = z * std::cos(.1f) - x * std::sin(.1f);
}
static void off(int side) { std::lock_guard g(sense_lock); sense[side] = {}; }
extern "C" {
void psvr2_poll(void) { assert(output); polls++; }
void psvr2_get_controller(int side, uint64_t, psvr2_controller* c) { assert(output); std::lock_guard g(sense_lock); *c = sense[side]; }
int psvr2_haptic(int side, float how, float) { assert(output); shaken[side] = how; return 0; }
int psvr2_take_recenter(void) { return recentre.exchange(0); }
uint64_t psvr2_now_us(void) { return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
int psvr2_wear_sensor(void) { calls++; assert(plugged || opened); opened = 1; return worn; }
void psvr2_set_dualsense(int) {}
int psvr2_init_output(void) { calls++; return 0; }
void psvr2_set_mirror(int) {}
int psvr2_output_start(uint32_t w, uint32_t h, void* const* b, int n, int mode) { assert(w == 1920 && h == 2160 && w * h * 8ull * headset::kBuffers < 210ull << 20 && n == headset::kBuffers && b[n - 1] && mode == PSVR2_MODE_120_HALF); outputs++; if (fail_output) return -1; output = 1; return 0; }
int psvr2_output_mode(void) { return PSVR2_MODE_120_HALF; }
void psvr2_output_stop(void) { output = 0; }
void psvr2_shutdown(void) { if (opened) shutdowns++; opened = 0; }
void psvr2_get_info(psvr2_info* i) { memset(i, 0, sizeof *i); i->fov[0] = 1.84f, i->fov[1] = .95f, i->fov[2] = i->fov[3] = 1.33f; }
int psvr2_exit_requested(void) { return 0; }
int psvr2_begin_frame(uint64_t, uint64_t* t) { std::this_thread::sleep_for(2ms); *t = psvr2_now_us() + 20000; return 0; }
int psvr2_head(uint64_t, psvr2_pose* d, psvr2_pose e[2], float*, float*) { const float a = yaw; *d = {{0, 1.5f, 0}, {0, std::sin(a / 2), 0, std::cos(a / 2)}}; for (int i = 0; i < 2; i++) { const float s = i ? .032f : -.032f; e[i] = *d, e[i].pos[0] = s * std::cos(a), e[i].pos[2] = -s * std::sin(a); } return seen; }
int psvr2_submit(int b, uint64_t, uint64_t, const psvr2_pose* p, const float l[4], const float r[4]) { assert(output && b >= 0 && b < headset::kBuffers && p->quat[3] > .9f && l[0] == r[1] && l[1] == r[0]); submits++, shown_yaw = 2 * std::asin(p->quat[1]); if (!b) blacks++; last = b; return 0; }
void psvr2_repeat_frame(uint64_t) {}
int psvr2_gaze_tan(float t[2], uint64_t) { calls++; assert(opened && output); if (!eyes_seen) return 0; t[0] = .3f, t[1] = -.2f; return 1; }
}
int headset_test_connected() { return plugged; }
template <class F> static bool soon(F f) { for (int i = 0; i < 1500; i++) { if (f()) return true; std::this_thread::sleep_for(2ms); } return false; }
static headset::Tracking t0;
static float turned = 9;   // (how far the last picture's head was turned from ahead)
// the presenter: a picture for the headset when it is asked for one, finished by the "GPU" a little later
static bool given;
static int draw(bool finish = true) {
    if (headset::wants_buffers()) { static uint32_t mem[headset::kBuffers]; void* a[headset::kBuffers]; for (int i = 0; i < headset::kBuffers; i++) a[i] = &mem[i]; headset::give_buffers(a, marks_mem); given = true; }
    headset::Tracking t; const int s = headset::acquire(&t);
    if (s < 0) return s;
    assert(s > 0 && s != last && t.tangents[0] == 1.84f); turned = 2 * std::asin(t.q[0][1]), t0 = t;
    const uint64_t n = headset::next_number(); headset::publish(s, n); if (finish) __atomic_store_n(&marks_mem[s], n, __ATOMIC_RELEASE);
    return s;
}
// the world's eyes, made on the headset's thread whenever there is a world
static std::atomic<bool> world{false};
static std::atomic<int> painted{0}, asked{0};
static std::atomic<float> painted_yaw{9}, look_x{9}, look_y{9}, look_size{9};
static uint64_t paint(int slot, const headset::Tracking& now, const float look[4]) {
    asked++; assert(slot > 0 && slot != last && now.tangents[0] == 1.84f);
    if (!world) return 0;
    painted_yaw = 2 * std::asin(now.q[0][1]), look_x = look[0] / look[2], look_y = look[1] / look[2];
    look_size = std::acos(std::min(1.f, (look[3] + 1) / std::sqrt(look[0] * look[0] + look[1] * look[1] + look[2] * look[2]))) * 57.29578f;
    const uint64_t n = headset::next_number(); __atomic_store_n(&marks_mem[slot], n, __ATOMIC_RELEASE); painted++;
    return n;
}
int main(int argc, char**) {
    headset::paint_with(paint); headset::start(); headset::start();
    // no headset: the library is not called at all, nothing is made, the TV goes on
    std::this_thread::sleep_for(150ms); assert(!calls && !headset::wants_buffers() && draw() < 0 && !headset::active());
    // connected, on the table
    plugged = 1; assert(soon([] { return calls > 2; })); assert(!outputs && !headset::wants_buffers() && draw() < 0);
    // put on: buffers once, then black until the first picture, then pictures
    worn = 1; assert(soon([] { draw(); return last > 0; })); assert(given && outputs == 1 && blacks > 0 && headset::active());
    for (int i = 0; i < 60; i++) { draw(); std::this_thread::sleep_for(1ms); }
    assert(last > 0);
    // no new pictures (a loading of the game): black after a few, not the same one for ever; and back
    { const int b = blacks; assert(soon([b] { return blacks > b; })); } assert(soon([] { draw(); return last > 0; }));
    // the cameras do not see it: black, and the pictures come back
    seen = 0; assert(soon([] { return last == 0; })); assert(soon([] { return draw() < 0; })); seen = 1; assert(soon([] { draw(); return last > 0; }));
    // both sticks pressed: the screen comes in front again, once for each press
    yaw = .4f; assert(soon([] { draw(); return std::fabs(turned - .4f) < .01f; }));
    hos_headset_sticks(0), hos_headset_sticks(1); assert(soon([] { draw(); return std::fabs(turned) < .01f; }));
    yaw = .1f, hos_headset_sticks(1); assert(soon([] { draw(); return std::fabs(turned + .3f) < .01f; })); for (int i = 0; i < 40; i++) draw(), hos_headset_sticks(1), std::this_thread::sleep_for(2ms); assert(std::fabs(turned + .3f) < .01f);
    hos_headset_sticks(0), hos_headset_sticks(1); assert(soon([] { draw(); return std::fabs(turned) < .01f && last > 0; }));
    // both held for most of a second: the other view, once for each time; a short press is not that
    assert(!headset::view_asked());
    hos_headset_sticks(0), hos_headset_sticks(1); { int n = 0; for (int i = 0; i < 80; i++) { draw(), hos_headset_sticks(1), std::this_thread::sleep_for(20ms); if (i == 15) assert(!headset::view_asked()); n += headset::view_asked(); } assert(n == 1); }
    hos_headset_sticks(0); assert(soon([] { draw(); return std::fabs(turned) < .01f && last > 0; }));
    // the world round the player: the game's camera is written with the head in it, and its picture is found again and shown for that head
    {
        const float cam[3] = {5, 2, 6}, link[3] = {5, 2, 0}; float a[12], b[12], fov = 0, x = 0, y = 1;
        yaw = .5f; /* (ahead is at .1 here) */ assert(soon([] { draw(); return std::fabs(turned - .4f) < .01f; }));
        assert(hos_headset_world(cam, link, a));
        const float shape = hos_headset_lens(&fov); assert(shape > 1.3f && shape < 1.45f && fov > 1.8f && fov < 1.95f);
        hos_headset_stick(&x, &y, 0); assert(std::fabs(x - std::sin(.4f)) < .01f && std::fabs(y - std::cos(.4f)) < .01f);   // (the head is to the left)
        yaw = .1f; assert(soon([] { draw(); return std::fabs(turned) < .01f; }));
        assert(hos_headset_world(cam, link, b));
        const headset::Lens l = headset::lens_of(t0.tangents);
        float p[16]{}, vp[16]{}; p[0] = 1 / l.x, p[5] = 1 / l.y, p[10] = -1.0002f, p[11] = -.2f, p[14] = -1;
        for (int i = 0; i < 4; i++) for (int k = 0; k < 4; k++) for (int j = 0; j < 4; j++) vp[i * 4 + k] += p[i * 4 + j] * (j < 3 ? a[j * 4 + k] : float(k == 3));
        static float P[16]; std::copy(p, p + 16, P);
        headset::Sample s; assert(headset::find(p, vp, &s) && std::fabs(2 * std::asin(s.t.q[0][1]) - .4f) < .01f && s.at_us);
        // first person: the camera is at Link's eyes, turned by the right stick, which the game does not get then; forward is where the player looks
        {
            const float feet[3] = {50, 20, 30}; float m[12], sx = .9f, sy = .5f; const auto at = [&](int k) { return -(m[k] * m[3] + m[4 + k] * m[7] + m[8 + k] * m[11]); };
            hos_headset_look(&sx, &sy, 0); assert(sx == .9f && sy == .5f && !hos_headset_first());
            headset::first_person(true); assert(hos_headset_first());
            assert(hos_headset_world(cam, link, m) && std::fabs(at(0) - 5) < .1f);                 // (Link not seen yet: the game's own place)
            hos_headset_link(feet, 1, 0); assert(hos_headset_world(cam, link, m));
            { const float his[3] = {feet[0] + .4f, feet[1] + .9f, feet[2]}, other[3] = {feet[0] + 3, feet[1], feet[2]}, none[3] = {NAN, 0, 0};
              assert(headset::own_eyes() && headset::is_link(his) && !headset::is_link(other) && !headset::is_link(none)); }
            assert(std::fabs(at(0) - 50) < .1f && std::fabs(at(1) - 21.25f) < .1f && std::fabs(at(2) - 30 + headset::kFace) < .1f && std::fabs(m[8]) < .02f && m[10] > .99f);
            hos_headset_look(&sx, &sy, 0); assert(sx == 0 && sy == 0);
            hos_headset_link(feet, 1, 0); assert(hos_headset_world(cam, link, m) && std::fabs(m[8] + .5f) < .02f);   // (30 degrees to the right)
            x = .3f, y = 1; hos_headset_stick(&x, &y, 0); assert(x == .3f && y == 1);
            {   // (turning smoothly: a little at each of the game's pictures, for as long as the stick is held; then in steps again)
                const auto way = [&] { return std::atan2(m[8], m[10]); }; const auto go = [&](float stick) { sx = stick, sy = 0; hos_headset_look(&sx, &sy, 0); hos_headset_link(feet, 1, 0); assert(hos_headset_world(cam, link, m)); };
                go(0); const float from = way(); headset::turning(90); float most = 0, last = from;
                const auto t0 = std::chrono::steady_clock::now();
                for (int i = 0; i < 30; i++) { std::this_thread::sleep_for(10ms); go(-1); most = std::max(most, std::fabs(way() - last)), last = way(); }
                const float took = std::chrono::duration<float>(std::chrono::steady_clock::now() - t0).count();
                assert(last > from + .3f && last < from + 1.5707963f * took + .03f && most < .09f);
                go(0); const float there = way(); headset::turning(0); go(0), go(.9f); assert(std::fabs(there - way() - .5235988f) < .02f);
                go(0), go(-.9f), go(0);
            }
            // aiming: still from Link's eyes. The game's own aim is steered to where the player aims (no hand here: where they look), and their stick turns them as before
            {
                const auto way = [&] { return std::atan2(m[8], m[10]); }; const auto aim = [&](float stick) { sx = stick, sy = 0; hos_headset_look(&sx, &sy, 0); hos_headset_link(feet, 1, 1); assert(hos_headset_world(cam, link, m)); };
                aim(0), aim(0); assert(std::fabs(at(0) - 50) < .1f && headset::own_eyes() && hos_headset_eyes()); const float there = way();
                aim(.9f), aim(0); assert(std::fabs(there - way() - .5235988f) < .02f && sx > .2f && std::fabs(sy) < .01f);   // (the game looks to 0: to the right of that)
                float from[3], to[3]; assert(hos_headset_aim(from, to) && std::fabs(from[0] - 50) < .2f && std::fabs(from[1] - 21.25f) < .1f && std::fabs(std::atan2(-to[0], -to[2]) - way()) < .02f && std::fabs(to[1]) < .02f);
                headset_hold h; assert(!hos_headset_hold(0, &h));
                aim(0), aim(-.9f), aim(0), aim(-.9f), aim(0); assert(sx < -.2f);
                aim(.9f), aim(0);
            }
            headset::first_person(false); hos_headset_link(feet, 1, 0); { float from[3], to[3]; assert(hos_headset_world(cam, link, m) && !hos_headset_aim(from, to) && !hos_headset_eyes()); } sx = .9f; hos_headset_look(&sx, &sy, 0); assert(sx == .9f);
            hos_headset_link(feet, 1, 0); assert(!hos_headset_first() && hos_headset_world(cam, link, m) && std::fabs(at(0) - 5) < .1f);
        }
        // the Sense controllers: the game's pad, and what the player's hands do
        {
            headset_hands p{}; float m[12]; const float feet[3] = {50, 20, 30}; assert(polls > 0 && !hos_headset_hands(&p) && !hos_headset_first());   // (none is switched on)
            const auto play = [&](uint32_t state, uint32_t drawn, auto f) { return soon([&] { draw(); hos_headset_link(feet, 1, 0), hos_headset_doing(state, drawn); assert(hos_headset_world(cam, link, m)); return hos_headset_hands(&p) && f(); }); };
            holds(1, PSVR2_BTN_A, .25f, -.5f, -.3f); assert(soon([&] { return hos_headset_hands(&p) && p.buttons == headset::kPadCross; }));
            assert(hos_headset_first());   // (what Link does is asked for in third person too, for the hands)
            holds(1, PSVR2_BTN_GRIP, .25f, -.5f, -.1f); assert(soon([&] { return hos_headset_hands(&p) && p.buttons == headset::kPadR1; }));   // (no world: R1)
            // behind the back the left hand takes the sword and puts it back, the right one the shield; in front the shield's hand raises it
            const auto hold = [&](int side, uint32_t buttons, bool back, uint32_t drawn) { const float x = side ? 1.f : -1.f; if (back) holds(side, buttons, .2f * x, -.08f, .12f); else holds(side, buttons, .25f * x, -.5f, -.3f); for (int i = 0; i < 20; i++) play(0, drawn, [] { return true; }), std::this_thread::sleep_for(4ms); };
            for (int side = 0; side < 2; side++) for (uint32_t drawn : {0u, 0x11u}) {
                hold(1 - side, 0, false, drawn), hold(side, 0, true, drawn); hos_headset_gear(); holds(side, PSVR2_BTN_GRIP, side ? .2f : -.2f, -.08f, .12f, 3); uint32_t got = 0;
                assert(play(0, drawn, [&] { got |= hos_headset_gear(); return got && shaken[side] > 0; })); assert(got == (side ? drawn ? 8u : 4u : drawn ? 2u : 1u)); if (side && !drawn) for (int i = 0; i < 70; i++) play(0, drawn, [] { return true; }), std::this_thread::sleep_for(4ms);   // (out of sight for a while)
                hold(side, PSVR2_BTN_GRIP, true, drawn); assert(!hos_headset_gear() && !p.buttons); hold(side, 0, true, drawn);
            }
            hold(0, 0, false, 0x11), hold(1, 0, false, 0x11); holds(1, PSVR2_BTN_GRIP, .25f, -.5f, -.3f); assert(play(0x410, 0x11, [&] { return p.buttons == headset::kPadL2 && p.l2 == 1; }));
            headset::hands(false, false); assert(play(0x410, 0x11, [&] { return p.buttons == headset::kPadR1 && p.l2 == 0; })); headset::hands(true, false); hold(1, 0, false, 0x11);   // (gestures off: a pad)
            // the ocarina waits for its notes: L1 and R1 are two of them, whatever a hand does
            const auto a_while = [&](uint32_t drawn) { for (int i = 0; i < 20; i++) play(0, drawn, [] { return true; }), std::this_thread::sleep_for(4ms); };
            constexpr uint32_t notes = 1u << 31;
            holds(0, 0, -.25f, -.5f, -.3f); a_while(notes); assert(play(0, notes, [&] { return !p.buttons; }));
            holds(0, PSVR2_BTN_GRIP, -.25f, -.5f, -.3f); assert(play(0, notes, [&] { return p.buttons == headset::kPadL1 && p.l2 == 0; })); holds(1, PSVR2_BTN_GRIP, .25f, -.5f, -.3f); assert(play(0, notes, [&] { return p.buttons == (headset::kPadL1 | headset::kPadR1); }));
            holds(0, 0, -.25f, -.5f, -.3f), holds(1, 0, .25f, -.5f, -.3f); a_while(notes), a_while(0); assert(play(0, 0, [&] { return !p.buttons; }));
            holds(0, 0, -.25f, -.5f, -.3f); { std::lock_guard g(sense_lock); sense[0].stick[1] = 1; } headset::hands(true, true); assert(soon([&] { return hos_headset_hands(&p) && p.buttons == headset::kPadUp; })); headset::hands(true, false);
            // the game's rumble is felt in both hands, and ends; and the held Options button puts the picture in front again
            hos_headset_rumble(.5f); assert(soon([] { return shaken[0] == .5f && shaken[1] == .5f; })); hos_headset_rumble(0); assert(soon([] { return shaken[0] == 0 && shaken[1] == 0; }));
            yaw = .3f, recentre = 1; assert(soon([] { draw(); return std::fabs(turned) < .01f; })); yaw = .1f, recentre = 1; assert(soon([] { draw(); return std::fabs(turned) < .01f; }));
            // from Link's eyes the player's hands are in the world with the picture's camera, each at its grip, also while he aims; behind Link they are not
            {
                holds(1, 0, .25f, -.5f, -.3f), holds(0, 0, -.25f, -.5f, -.3f); headset::Sample s; const auto newest = [&] { float cam_m[12]; assert(hos_headset_world(cam, link, cam_m)); float vp[16]{}; for (int i = 0; i < 4; i++) for (int k = 0; k < 4; k++) for (int j = 0; j < 4; j++) vp[i * 4 + k] += P[i * 4 + j] * (j < 3 ? cam_m[j * 4 + k] : float(k == 3)); return headset::find(P, vp, &s); };
                assert(play(0x408, 0x11, [&] { return newest() && s.id; })); assert(!s.arms && !headset::first_arms());
                headset::first_person(true); assert(play(0x408, 0x11, [&] { return newest() && s.arms && s.stance.hand[0].there && s.stance.hand[1].there; })); assert(headset::first_arms() && s.drawn == 0x11 && s.stance.age == 0 && s.feet[0] == 50);
                const float* head = s.stance.head.pos; const float* r = s.stance.hand[1].at.pos; float e[3]; for (int k = 0; k < 3; k++) e[k] = -(s.view[k] * s.view[3] + s.view[4 + k] * s.view[7] + s.view[8 + k] * s.view[11]);
                for (int k = 0; k < 3; k++) assert(std::fabs(head[k] - e[k]) < 1e-3f); float in[3]{}; for (int row = 0; row < 3; row++) for (int k = 0; k < 3; k++) in[row] += s.view[row * 4 + k] * (r[k] - e[k]); assert(std::fabs(in[0] - .25f) < .06f && std::fabs(in[1] + .5f) < .02f && std::fabs(in[2] + .3f) < .06f);
                const float front[3] = {0, 0, -1}; float d[3]; headset::rotate(s.stance.hand[1].at.quat, front, d); assert(std::fabs(d[1] - .53f) < .01f);
                // what the game's side gets of a hand: where it is in the world and in the room, and whether the shield is raised; and its aim: along the knuckles of the left one, forward with the thumb up
                headset_hold g; assert(hos_headset_hold(1, &g) && !g.guard && std::fabs(g.pos[0] - r[0]) < .05f && std::fabs(g.pos[1] - r[1]) < .05f && std::fabs(g.room_pos[0] - .25f) < .06f && std::fabs(g.room_pos[2] + .3f) < .06f);
                holds(1, PSVR2_BTN_GRIP, .25f, -.5f, -.3f); assert(play(0x410, 0x11, [&] { return newest() && hos_headset_hold(1, &g) && g.guard; })); holds(1, 0, .25f, -.5f, -.3f);
                float from[3], way[3]; const float knuckles[3] = {0, -1, 0}; assert(hos_headset_aim(from, way) && hos_headset_hold(0, &g)); headset::rotate(g.quat, knuckles, d); for (int k = 0; k < 3; k++) assert(std::fabs(way[k] - d[k]) < .02f && std::fabs(from[k] - g.pos[k]) < .02f);
                hos_headset_buzz(0); assert(soon([] { return shaken[0] > .5f; }) && shaken[1] == 0); assert(soon([] { return shaken[0] == 0; }));
                hos_headset_link(feet, 1, 1); float cam_m[12]; assert(hos_headset_world(cam, link, cam_m) && newest() && s.arms && headset::first_arms() && s.stance.age == 0 && !s.aims);
                // while he aims with something the picture's sample has the aim, in its own camera: for the dots
                hos_headset_doing(0x2000446, 8); hos_headset_link(feet, 1, 1); assert(hos_headset_world(cam, link, cam_m) && newest() && s.aims && hos_headset_aim(from, way));
                for (int row = 0; row < 3; row++) { float a = s.view[row * 4 + 3], b = 0; for (int k = 0; k < 3; k++) a += s.view[row * 4 + k] * from[k], b += s.view[row * 4 + k] * way[k]; assert(std::fabs(s.aim[row] - a) < .03f && std::fabs(s.aim[3 + row] - b) < .03f); }
                hos_headset_doing(0x408, 0x11); hos_headset_link(feet, 1, 1); assert(hos_headset_world(cam, link, cam_m) && newest() && !s.aims); hos_headset_link(feet, 0, 0); assert(newest() && s.arms && s.stance.age == 1);
                // no controller is switched on: his own forearms, and nothing else of him
                off(0), off(1); assert(soon([&] { hos_headset_link(feet, 1, 0); return newest() && s.arms && !s.stance.hand[0].there && !s.stance.hand[1].there; })); assert(!hos_headset_hold(0, &g)); headset::first_person(false); assert(soon([] { return !headset::first_arms(); })); holds(1, 0, .25f, -.5f, -.3f); assert(soon([&] { return hos_headset_hands(&p) != 0; }));
            }
            off(0), off(1); assert(soon([&] { return !hos_headset_hands(&p); }) && !hos_headset_first());
            holds(1, PSVR2_BTN_A, .25f, -.5f, -.3f); assert(soon([&] { return hos_headset_hands(&p) != 0; }));   // (and it stays on, for the headset taken off below)
        }
        // the game stands still (a stall, a slow place): the eyes go on, each picture for where the head is then
        world = true; const int dark = blacks, n = submits; assert(soon([] { return painted > 3 && last > 0; }));
        for (int i = 0; i < 20; i++) { yaw = .1f + .02f * i; std::this_thread::sleep_for(20ms); }
        assert(blacks == dark && submits - n > 60 && soon([] { return std::fabs(painted_yaw - .38f) < .01f && std::fabs(shown_yaw - .48f) < .01f; }));   // (the headset is told the head each was made for)
        // sharp where the eyes look; in the middle, and a wider place, when nothing knows where that is
        assert(std::fabs(look_x) < .01f && std::fabs(look_y) < .01f && look_size > 17 && look_size < 19);
        eyes_seen = 1; assert(soon([] { return std::fabs(look_x - .3f) < .01f && std::fabs(look_y + .2f) < .01f && look_size > 9.5f && look_size < 10.5f; }));
        eyes_seen = 0; assert(soon([] { return std::fabs(look_x) < .01f && std::fabs(look_y) < .01f && look_size > 17; }));
        // no world any more (a menu, a cutscene): the presenter's flat pictures, at once
        world = false; const int made = painted; assert(soon([] { const int s = draw(); return s > 0 && soon([s] { return last == s; }); })); assert(painted == made); yaw = .1f;
        for (float& v : vp) v = 0;
        assert(!headset::find(p, vp, &s));                                                  // (a menu, a cutscene: the screen)
        std::this_thread::sleep_for(150ms); x = 0, y = 1; yaw = .5f; std::this_thread::sleep_for(20ms); hos_headset_stick(&x, &y, 0); assert(x == 0 && y == 1);   // (no world is drawn: the stick as it is)
        yaw = .1f; assert(soon([] { draw(); return std::fabs(turned) < .01f && last > 0; }));
    }
    // taken off: the TV alone; put on again: the same buffers
    given = false; worn = 0; assert(soon([] { return !output && !headset::active(); })); assert(draw() < 0); { headset_hands p; assert(!hos_headset_hands(&p)); } { const int a = asked; std::this_thread::sleep_for(50ms); assert(asked == a); }
    worn = 1; assert(soon([] { draw(); return last > 0 && output; })); assert(!given && outputs == 2);
    // unplugged while worn
    worn = -1, plugged = 0; assert(soon([] { return !output && !opened; })); { const int c = calls; std::this_thread::sleep_for(150ms); assert(calls == c); }
    // an output that does not start: tried again later, not in a hurry, and the TV goes on
    plugged = 1, worn = 1, fail_output = 1; const int o = outputs; assert(soon([o] { return outputs > o; })); std::this_thread::sleep_for(100ms); assert(outputs == o + 1 && draw() < 0); fail_output = 0;
    assert(soon([] { draw(); return last > 0 && output; }));
    // the title closes: the headset is let go before the end, and the game has its own camera and lens
    headset::stop(); assert(!output && !opened && shutdowns >= 2); assert(draw() < 0);
    { const float cam[3] = {5, 2, 6}, link[3] = {5, 2, 0}; float m[12], fov; assert(!hos_headset_world(cam, link, m) && hos_headset_lens(&fov) == 0); }
    std::puts("session: ok");
}
'''
def run(cxx, code, *more, defines=(), env=None):
    with tempfile.TemporaryDirectory() as d:
        s = Path(d) / 't.cpp'; s.write_text(code); exe = Path(d) / 't'
        subprocess.run([cxx, '-std=c++20', '-O1', '-g', '-Wall', '-pthread', *(['-fsanitize=address,undefined'] if sys.platform != 'win32' else []), *defines,
                        '-iquote', str(ROOT), '-iquote', str(ROOT / 'third_party/psvr2'), str(s), *map(str, more), '-o', str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60, env=dict(os.environ, **(env or {})))
        assert not r.returncode, r.stdout + r.stderr[-3000:]
        print(r.stdout.strip())
        return r.stderr
FOLDER = r'''
#include "host/ps5/game_folder.h"
#include <cassert>
#include <cstdio>
#include <set>
#include <string>
static std::set<std::string> disk;
static int there(const char* p) { return disk.count(p) != 0; }
int main() {
    // the game's own title: its folder, whatever else is installed
    disk = {"/app0/image.bin", "/data/homebrew/PPSA93339/image.bin"}; assert(hos_ps5_pick_exe(there) == std::string("/app0/eboot.bin"));
    // the headset title beside it has no game files: those of the installed game
    disk = {"/data/homebrew/PPSA93339/image.bin"}; assert(hos_ps5_pick_exe(there) == std::string("/data/homebrew/PPSA93339/eboot.bin"));
    // no game anywhere: the title's own folder, for the message that names what is missing
    disk = {}; assert(hos_ps5_pick_exe(there) == std::string("/app0/eboot.bin"));
    std::puts("folder: ok");
}
'''
# the game's side: its camera, its lens and the shape of it, against a small memory laid out as the game's
HOST = r'''
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t x[31]; uint64_t vreg[32][2]; } Ctx;
static uint8_t memory[0x4000];
#define BASE 0x84c00000ULL
static uint8_t *at_(uint64_t a) {   /* (the game's fixed places, and a few pages of its heap from 0x1000) */
    if (a == 0x84ca6bc0ULL) return memory + 0x10;
    if (a == 0x84c9e090ULL) return memory + 0x18;
    assert(a >= 0x1000 && a < sizeof memory); return memory + a;
}
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, at_(a), 8); return v; }
static uint32_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, at_(a), 4); return v; }
static void recomp_store32(Ctx *c, uint64_t a, uint32_t v) { (void)c; memcpy(at_(a), &v, 4); }
static void a64_vset64(uint64_t *r, uint64_t v) { r[0] = v, r[1] = 0; }
#define HOS_OPT_FOV 7
static int percent = 100;
int rx_option(int id, int otherwise) { return id == HOS_OPT_FOV ? percent : otherwise; }
static void put64(uint64_t a, uint64_t v) { memcpy(at_(a), &v, 8); }
static void putf(uint64_t a, float v) { memcpy(at_(a), &v, 4); }
static float getf(uint64_t a) { float v; memcpy(&v, at_(a), 4); return v; }
/* the headset */
static int worn, world = 1; static float seen[6];
int hos_headset_world(const float eye[3], const float at[3], float view[12]) {
    if (!worn || !world) return 0;
    memcpy(seen, eye, 12), memcpy(seen + 3, at, 12);
    for (int i = 0; i < 12; i++) view[i] = 100.0f + i;
    return 1;
}
float hos_headset_lens(float *angle) { if (!worn) return 0; *angle = 1.8f; return 1.38f; }
@SOURCE@
enum { SINGLE = 0x1000, MANAGER = 0x1100, LIST = 0x1200, CAMERA = 0x1300, OTHER = 0x1600, VIEWS = 0x1900, VIEW = 0x1a00, VIEW2 = 0x1b00, VIEWS2 = 0x1c00, EVENTS = 0x1d00, EVENTS1 = 0x1e00 };
static float lens(Ctx *c, uint64_t camera, float angle) {
    float out; memcpy(c->vreg[0], &angle, 4); hos_oot_fov(c, camera); memcpy(&out, c->vreg[0], 4); return out;
}
int main(void) {
    static Ctx c;
    put64(0x84ca6bc0ULL, SINGLE), put64(SINGLE, MANAGER), put64(MANAGER + 32, 1), put64(MANAGER + 40, LIST), put64(LIST, CAMERA), put64(CAMERA + 120, VIEW);
    put64(CAMERA + 0x18, VIEWS), put64(VIEWS + 8, VIEW), put64(VIEW, 0x84c18a88ULL), put64(OTHER + 0x18, VIEWS2), put64(VIEWS2 + 8, VIEW2), put64(VIEW2, 0x84c18a88ULL);
    put64(0x84c9e090ULL, EVENTS), put64(EVENTS, EVENTS1), put64(EVENTS1 + 104, 0);
    const float shape = 16.0f / 9.0f;
    putf(CAMERA + 0x140, shape), putf(OTHER + 0x140, shape);
    for (int i = 0; i < 3; i++) putf(VIEW + 0x38 + 4 * i, 10.0f + i), putf(VIEW + 0x44 + 4 * i, 20.0f + i);
    for (int i = 0; i < 12; i++) putf(VIEW + 8 + 4 * i, -1.0f), putf(VIEW2 + 8 + 4 * i, -1.0f);
    /* no headset: everything the game's own */
    assert(lens(&c, CAMERA, 0.9f) == 0.9f && getf(CAMERA + 0x140) == shape);
    assert(!oot_headset_view(&c, VIEW) && getf(VIEW + 8) == -1.0f);
    percent = 120, assert(fabsf(lens(&c, CAMERA, 0.9f) - 1.08f) < 1e-5f), percent = 100;
    /* worn: the gameplay camera has the headset's lens and shape, whatever the menu's field of view; no other camera has */
    worn = 1, percent = 120;
    assert(lens(&c, CAMERA, 0.9f) == 1.8f && getf(CAMERA + 0x140) == 1.38f);
    assert(lens(&c, OTHER, 0.9f) == 0.9f && getf(OTHER + 0x140) == shape);
    percent = 100;
    assert(oot_headset_view(&c, VIEW));
    for (int i = 0; i < 12; i++) assert(getf(VIEW + 8 + 4 * i) == 100.0f + i);
    for (int i = 0; i < 3; i++) assert(seen[i] == 10.0f + i && seen[3 + i] == 20.0f + i);
    /* a frame with nothing to draw for the head: the game's own view stays */
    world = 0, putf(VIEW + 8, -1.0f); assert(!oot_headset_view(&c, VIEW) && getf(VIEW + 8) == -1.0f); world = 1;
    /* an event: its own view, lens and shape, and the headset's again after it */
    put64(EVENTS1 + 104, 1), putf(VIEW + 8, -1.0f);
    assert(!oot_headset_view(&c, VIEW) && getf(VIEW + 8) == -1.0f);
    assert(lens(&c, CAMERA, 0.7f) == 0.7f && getf(CAMERA + 0x140) == shape);
    put64(EVENTS1 + 104, 0);
    assert(lens(&c, CAMERA, 0.9f) == 1.8f && getf(CAMERA + 0x140) == 1.38f);
    /* the game gives its camera another shape meanwhile: that one is put back, not an old one */
    putf(CAMERA + 0x140, 2.0f); assert(lens(&c, CAMERA, 0.9f) == 1.8f && getf(CAMERA + 0x140) == 1.38f);
    worn = 0; assert(lens(&c, CAMERA, 0.9f) == 0.9f && getf(CAMERA + 0x140) == 2.0f);
    /* taken off, and another object at the camera's old place: not touched */
    worn = 1, lens(&c, CAMERA, 0.9f), worn = 0, putf(CAMERA + 0x140, 0.25f); lens(&c, CAMERA, 0.9f); assert(getf(CAMERA + 0x140) == 0.25f);
    puts("host: ok");
}
'''
def between(text, start, end):
    i = text.index(start); return text[i:text.index(end, i) + len(end)]
def host(cxx):
    """host/oot_fov.c as it is, and of hos_main.c the two functions the view needs, compiled as the console's"""
    main_c = (ROOT / 'host/hos_main.c').read_text()
    fov = re.sub(r'(?m)^#include "(hos|\.\./gpu/vk/vk_api)\.h".*$|^int rx_option\(.*$', '', (ROOT / 'host/oot_fov.c').read_text())
    event = '#define OOT_EVENTMGR_SLOT 0x84c9e090ULL\nstatic uint64_t oot_singleton(Ctx *c, uint64_t slot) { const uint64_t s = recomp_load64(c, slot); return s ? recomp_load64(c, s) : 0; }\n'
    source = fov + event + between(main_c, 'static int oot_event_playing(Ctx *c) {', '\n}\n') + between(main_c, 'static uint64_t oot_gameplay_view(Ctx *c) {', '\n}\n') \
        + between(main_c, 'static int oot_headset_view(Ctx *c, uint64_t view) {', '\n}\n')
    with tempfile.TemporaryDirectory() as d:
        s = Path(d) / 'host.c'; s.write_text(HOST.replace('@SOURCE@', source)); exe = Path(d) / 'host'
        subprocess.run([shutil.which('clang') or shutil.which('gcc'), '-std=gnu11', '-g', '-Wall', '-Wno-unused-function', '-Wno-pointer-bool-conversion', '-D__PROSPERO__', '-iquote', str(ROOT / 'host'), str(s), '-lm', '-o', str(exe)], check=True)
        print(subprocess.run([str(exe)], check=True, capture_output=True, text=True, timeout=60).stdout.strip())
    # the hook asks for it before the free camera; the jitter's rule knows the lens; the stick is turned before it is kept
    body = between(main_c, 'void hos_oot_free_view(Ctx *c, uint64_t view) {', '\n}\n')
    assert body.index('oot_gameplay_view(c) != view') < body.index('oot_headset_view(c, view)') < body.index('oot_build_free_view')
    assert 'headset_shape(hos_wide_ratio)' in between((ROOT / 'host/rx_backend.c').read_text(), 'int hos_dlss_jitter_clip(', '\n}\n')
    poll = between((ROOT / 'host/ps5/platform.c').read_text(), '\npad_poll(struct pad *pad)', '\n}\n')
    assert poll.index('pad_turn_sticks(') < poll.index('state->taken[state->taken_count++]')
    assert 'headset_link(' in between(main_c, 'void hos_oot_lift_player(Ctx *c, uint64_t actor) {', '\n}\n')
def renderer():
    # each place that has the picture before its HUD gives it to both: frame generation and the headset (one was missed: the PS5's own)
    text = (ROOT / 'gpu/vk/vk_draw.cpp').read_text()
    assert text.count('    framegen_hud_before(') == 1 and text.count('    hud_comes(cmd, ') == 2 and text.count('return hud_comes(cmd, ') == 1
    assert 'hud_comes(cmd, scene, 0)' in between(text, 'bool upscale_stub(VkCommandBuffer cmd', '\n}\n')
def one_build():
    # one title: on the TV as ever; with the headset on and the world in it, the TV gets no picture and no made frames (the work is the headset's), but the
    # picture is copied for all that is on the large screen in the headset. And no other picture mode for it than the TV's
    text = (ROOT / 'gpu/vk/vk_replay.cpp').read_text(); shown = between(text, '\nbool present_image(', '\n}\n')
    assert text.count('!loading_ui::state.visible() && framegen_on() && !headset_wanted() && tex') == 2 and 'framegen_on() && tex' not in text
    dark = shown.index('const bool dark = src && headset_world_next();'); assert dark < shown.index('framegen_scale(f.cmd, view') < shown.index('headset_record(f.cmd, dst')
    assert 'src && view && !dark ? framegen_scale(' in shown and 'if (dark) {' in shown[:shown.index('if (hdr_image) {')]
    # the Picture mode is the TV's: for the headset the start changes the size alone
    start = (ROOT / 'host/ps5/picture_mode.c').read_text(); assert 'HOS_FPS_MAX' not in start and 'RX_VK_FRAMEGEN' not in start and start.count('put("HOS_OUTPUT_RES", vr_output())') == 1
def pictures(cxx):
    # the four VR pictures, by the menu's own code: what each draws in a run of its size, that one of the other size waits, and that the TV keeps its lines
    text = (ROOT / 'gpu/vk/vk_menu.cpp').read_text()
    code = text[text.index('int whole_height() {'):text.index('bool vr_worn() {')]
    for size in ('3840x2160', '2560x1440'): run(cxx, r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "gpu/vk/upscaler_rows.h"
#include "host/ps5_picture_mode.h"
#include "host/ps5_vr_picture.h"
namespace ur = mkwvk::upscaler_rows;
static int vr_picture = HOS_VR_PICTURE_DEFAULT;
''' + code + r'''
static int lines() { return ur::percent(vr_share()) * whole_height() / 100; }
static bool near(int a, int b) { return std::abs(a - b) <= 10; }
int main() {
    const bool large = whole_height() == 2160;
    vr_picture = large ? 3 : 0; assert(vr_picture_now() == vr_picture && near(lines(), large ? 1080 : 720));
    vr_picture = large ? 2 : 1; assert(vr_picture_now() == vr_picture && near(lines(), 720) && hos_vr_pictures[vr_picture_now()].held == (large ? 40 : 60));
    const int was = vr_picture; vr_picture = large ? 1 : 3; assert(vr_picture_now() == was && near(lines(), 720));
    const hos_picture_mode& tv = hos_picture_modes[HOS_PICTURE_4K60_FG];
    assert(mode_resized(tv) == !large && near(ur::percent(mode_share(tv, tv.share)) * whole_height() / 100, 1080));
    std::puts("pictures: ok");
}
''', env={'HOS_OUTPUT_RES': size})
def between_two():
    # what the eyes are made from may not be written again: a set is free when it is neither on its way nor one of the newest shown; and the passes that make
    # the world between two of them wait for each other
    text = (ROOT / 'gpu/headset/world.cpp').read_text(); scene = between(text, '\nvoid headset_scene(', '\n}\n'); eyes = between(text, '\nbool headset_world_eyes(', '\n}\n')
    assert 'w.sets[i].sent || is_shown(w.shown, i)' in scene and scene.index('w.frames++') < scene.index('w.missed++')
    show = between(text, '\nvoid headset_world_show(', '\n}\n'); assert show.index('arrived = clock_us()') < show.index('w.shown = one') < show.index('.sent = false')
    order = [eyes.index(x) for x in ('w.wipe', 'w.move', 'w.land', 'w.tiles', 'w.eyes')]; assert order == sorted(order)
    for a, b in zip(order[:-1], order[1:]): assert 'then();' in eyes[a:b]
def own_head():
    # in first person the picture has no face or hair of Link's: only in the game's own picture (his shadow keeps them), before a row of draws takes it up
    text = (ROOT / 'gpu/vk/vk_draw.cpp').read_text(); check = between(text, 'static bool own_head(', '\n}\n'); draw = between(text, '\nvoid draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {', '\n}\n')
    assert check.index('headset::own_eyes()') < check.index('headset::head_points(') < check.index('temporal_scene_size(') < check.index('headset::is_link(')
    assert draw.index('own_head(s, d)') < draw.index('draw_run_next(') and 'run_of_thread().on = false' in draw[:draw.index('draw_run_next(')]
def own_arms():
    # with the player's hands in it: Link's arms get bone matrices of their own in the scene's passes alone, for the picture and for its motion, and no draw after one takes them over
    text = (ROOT / 'gpu/vk/vk_draw.cpp').read_text(); ask = between(text, 'static int own_arms(', '\n}\n'); draw = between(text, '\nvoid draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {', '\n}\n'); bank = between(text, '\nVkDescriptorBufferInfo uniform_range(', '\n}\n')
    assert ask.index('headset::arms_may(') < ask.index('temporal_scene_size(') < ask.index('headset::is_link(') < ask.index('headset::arms_piece(')
    assert draw.index('own_head(s, d)') < draw.index('own.begin(s, d, cb)') < draw.index('draw_run_next(') and 'if (own.gone) return;' in draw and re.search(r'if \(DrawRun& draw_run = run_of_thread\(\); !own\.ours && \(draw_run\.on', draw)
    assert re.search(r'if \(!own\.ours && !d\.mesh && !d\.indirect [^\n]*\{\n(?:[^\n]*\n){1,3}?\s+draw_run_begin\(', draw) and draw.index('own.ours && own_piece().piece.kept') < draw.index('bind_index(cmd, ib.buffer, ib.offset, itype);', draw.index('} else if (d.indexed) {'))
    # without the player's hands his own forearms are drawn, as the game moves them, and never the whole of him; a piece of his that is not taken is told, with why
    assert re.search(r'Piece::Part\) \{ o\.palette = 0; return 2; \}', ask) and ask.count('own_arms_not(') == 4
    scope = between(text, 'struct OwnDraw {', '\n};\n'); ends = scope[scope.index('~OwnDraw()'):]; assert 'ub_alter(0, nullptr, 0)' in ends and 'desc.valid = false' in ends and 'desc.valid = false' in scope[:scope.index('~OwnDraw()')] + scope[scope.index('void begin('):]
    assert bank.index('own_pieces_now.load(') < bank.index('ub_overlay(u.addr') and 'motion_thread_now && !here &&' in between(text, 'static bool motion_later(', '\n}\n')
    read = between((ROOT / 'gpu/vk/vk_replay.cpp').read_text(), '\nbool ub_read(', '\n}\n'); assert read.index('ub_altered_now.load(') < read.index('ub_word_hit(')
    assert '"arms.cpp"' in (ROOT / 'ps5/build.py').read_text() and 'headset::arms_load((game_folder_path() + "hyrule_arms.bin").c_str())' in (ROOT / 'gpu/headset/present.cpp').read_text()
def first_in_line():
    # the headset's thread is before the game's hundred: a late picture is felt, and it sleeps nearly all the time
    text = (ROOT / 'gpu/headset/session.cpp').read_text(); start = between(text, '\nvoid start() {', '\n}\n')
    assert start.index('before_the_game()') < start.index('pretend(s)') and 'scePthreadSetprio(pthread_self(), std::max(256, was - 64))' in between(text, 'void before_the_game() {', '\n}\n')
def menu():
    # a row wherever the program has the headset's part, applied at once; its list of rows is a header the prepared shaders are bound to, so the row is let through beside it
    text = (ROOT / 'gpu/vk/vk_menu.cpp').read_text(); table = between(text, '\nRow rows[] = {', '\n};')
    assert re.search(r'\{TAB_GAMEPLAY, "VR view", &vr_view, 0, 1, 1, tx_vr_view,(?:[^{}]|\n)*?,\s+nullptr, false, true\}', table)
    assert '!vr_row(rows[k].value)' in between(text, 'void ps5_rows_find() {', '\n}\n') and '(!vr_row(v) || headset_title())' in between(text, 'bool row_shown(int i) {', '\n}\n')
    present = (ROOT / 'gpu/headset/present.cpp').read_text()
    assert re.search(r'\{TAB_GAMEPLAY, "VR picture", &vr_picture, 0, HOS_VR_PICTURE_N - 1, 1, tx_vr_picture,', table)
    # the VR picture is in force while it is worn, and only then: the 3D's size, the game's rate, the pictures between
    assert 'if (vr_worn()) return vr_share();' in between(text, 'int render_value() {', '\n}\n')
    assert 'headset_fps()' in (ROOT / 'host/nn_vi.c').read_text() and 'menu_vr_held()' in present
    assert 'menu_vr_held() < 60' in between((ROOT / 'gpu/headset/world.cpp').read_text(), 'bool between_on() {', '\n}\n')
    # how the right stick turns the player at Link's eyes: in steps, unless the player chose smoothly; then the Camera speed row has the speed
    assert re.search(r'\{TAB_GAMEPLAY, "VR turning", &vr_turning, 0, 1, 1, tx_vr_turning,(?:[^{}]|\n)*?,\s+nullptr, false, true\}', table) and 'int vr_turning = 0;' in text
    assert 'v == &vr_turning' in between(text, 'bool vr_row(const int* v) {', '}\n') and 'return vr_turning ? opts.camera_speed : 0;' in between(text, 'int menu_vr_turning() {', '}\n')
    # the Sense controllers' gestures: on unless the player turns them off; our own menu has no use for a stick, so the hands are told when it is open
    assert re.search(r'\{TAB_GAMEPLAY, "VR gestures", &vr_gestures, 0, 1, 1, tx_onoff,(?:[^{}]|\n)*?,\s+nullptr, false, true\}', table) and 'int vr_gestures = 1;' in text
    assert 'v == &vr_gestures' in between(text, 'bool vr_row(const int* v) {', '}\n') and 'return vr_gestures != 0;' in between(text, 'bool menu_vr_gestures() {', '}\n')
    record = between(present, 'void headset_record(', '\n}\n')
    assert 'headset::hands(menu_vr_gestures(), menu_is_open());' in record
    assert 'headset::turning(float(menu_vr_turning()));' in record
    assert record.index('menu_vr_tick();') < record.index('if (!o.ok')
    assert record.index('if (headset::view_asked()) menu_vr_view_next();') < record.index('headset::first_person(menu_vr_view() != 0)')
    assert 'vr_view = !vr_view' in between(text, 'void menu_vr_view_next() {', '\n}\n') and 'save();' in between(text, 'void menu_vr_view_next() {', '\n}\n')
def files():
    # playing on the TV stays normal: the title says it can use a headset (0x400), not that it needs one (0x800)
    param = json.loads((ROOT / 'ps5/sce_sys/param.json').read_text())
    assert param['attribute3'] & 0x400 and not param['attribute3'] & 0x800 and param['attribute'] == 0x62000000
    assert param['attribute3'] & 0x8540040 == 0x8540040   # (what it said before)
    # the shader's words are those of its source
    words = (ROOT / 'gpu/headset/screen_comp_spv.h').read_text()
    tool = shutil.which('glslangValidator')
    if tool:
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 's.spv'
            subprocess.run([tool, '-V', '--target-env', 'vulkan1.3', '-S', 'comp', str(ROOT / 'gpu/headset/screen.comp'), '-o', str(out)], check=True, capture_output=True)
            raw = out.read_bytes(); have = [int(x, 16) for x in re.findall(r'0x[0-9a-f]{8}', words)]
            made = [int.from_bytes(raw[i:i + 4], 'little') for i in range(0, len(raw), 4)]
            if made[2] == have[2]: assert made == have, 'gpu/headset/screen_comp_spv.h is not made of screen.comp'
    # the close of the title lets the headset go first
    text = (ROOT / 'host/ps5/win32_ps5.c').read_text()
    body = text[text.index('void hos_ps5_exit(int code) {'):]; assert body.index('hos_headset_stop') < body.index('sceSystemServiceLoadExec')
def main():
    cxx = shutil.which('clang++') or shutil.which('g++')
    run(cxx, LOGIC)
    run(cxx, WORLD)
    run(cxx, BETWEEN)
    run(cxx, FOLDER)
    host(cxx)
    said = run(cxx, SESSION, ROOT / 'gpu/headset/session.cpp', defines=('-DHYRULE_HEADSET', '-DHEADSET_TEST_USB'), env={'HEADSET_LOG': '1'})
    # what the hands did is in the log, for a play test: where a hand was as its button closed and what came of it, and how long the cameras did not see one
    for how in (r'left hand closed 0\.\d\d beside, -0\.0\d up, 0\.\d\d behind the eyes \(sight 3, Link 0, drawn 0\): takes the sword', r'left hand closed .*drawn 0x11\): puts the sword back', r'right hand closed .*drawn 0\): takes the shield',
                r'right hand closed .*drawn 0x11\): puts the shield back', r'right hand closed .*: the shield is up'):
        assert re.search(how, said), (how, said[-3000:])
    assert not re.search(r'right hand closed .* the sword', said) and not re.search(r'left hand closed .* the shield', said), said[-3000:]
    assert re.search(r'right hand out of sight for \d+\.\d s from 0\.\d+ beside', said), said[-3000:]
    renderer()
    one_build()
    pictures(cxx)
    between_two()
    own_head()
    own_arms()
    first_in_line()
    menu()
    files()
    # a slot is free once its number is there: that is the last thing its commands do
    text = (ROOT / 'gpu/headset/present.cpp').read_text(); paint = text[text.index('uint64_t paint(int slot'):]; paint = paint[:paint.index('vkEndCommandBuffer(')]
    assert paint.rindex('mark(s.cmd, slot)') > paint.rindex('vkCmdWriteTimestamp2('), 'a time stamp is written after the slot was given back'
    print('PASS: the PS VR2: the large screen, the pictures, and a session from putting it on to closing the title')
if __name__ == '__main__':
    main()
