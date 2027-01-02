"""Both eyes made from one picture and its depth (gpu/headset/world.comp), its passes compiled as C++ and run on a small scene whose picture from
each eye is known: a box before a wall, a floor, a thin post, and a HUD half see-through over it. Checked against those pictures: things are where
each eye sees them, what the box hid is filled with the wall and never with the box, and the HUD hangs on its panel without the scene behind it.
clang only (its vector types have GLSL's swizzles). Also that world_comp_spv.h was made of this source (--write: makes it)."""
import argparse, hashlib, re, runpy, shutil, subprocess, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SHADER, HEADER = ROOT / "gpu/headset/world.comp", ROOT / "gpu/headset/world_comp_spv.h"
PASSES = ("NEAR", "TILES", "HUD", "WIPE", "MOVE", "LAND", "EYES")
SHIM = runpy.run_path(str(ROOT / "tests/test_fg_motion_shader.py"), run_name="shim")["SHIM"] + r'''
struct bvec3 { bool x, y, z; };
static vec3 mk_vec3(float a, float b, float c) { return (vec3){a, b, c}; }
static vec3 mk_vec3(vec2 a, float b) { return (vec3){a.x, a.y, b}; }
static vec2 mk_vec2(uvec2 a) { return (vec2){(float)a.x, (float)a.y}; }
static vec2 abs(vec2 a) { return (vec2){fabsf(a.x), fabsf(a.y)}; }
static vec2 max(vec2 a, vec2 b) { return (vec2){std::max(a.x, b.x), std::max(a.y, b.y)}; }
static vec2 clamp(vec2 v, vec2 a, vec2 b) { return (vec2){clamp(v.x, a.x, b.x), clamp(v.y, a.y, b.y)}; }
static ivec2 min(ivec2 a, ivec2 b) { return (ivec2){std::min(a.x, b.x), std::min(a.y, b.y)}; }
static int min(int a, int b) { return std::min(a, b); }
static int max(int a, int b) { return std::max(a, b); }
static float dot(vec3 a, vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static vec3 cross(vec3 a, vec3 b) { return (vec3){a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
static vec3 max(vec3 a, vec3 b) { return (vec3){max(a.x, b.x), max(a.y, b.y), max(a.z, b.z)}; }
static vec3 min(vec3 a, vec3 b) { return (vec3){std::min(a.x, b.x), std::min(a.y, b.y), std::min(a.z, b.z)}; }
static vec3 clamp(vec3 v, float a, float b) { return (vec3){clamp(v.x, a, b), clamp(v.y, a, b), clamp(v.z, a, b)}; }
static vec3 sqrt(vec3 v) { return (vec3){sqrtf(v.x), sqrtf(v.y), sqrtf(v.z)}; }
static bvec3 lessThanEqual(vec3 a, vec3 b) { return {a.x <= b.x, a.y <= b.y, a.z <= b.z}; }
static bvec3 greaterThan(vec3 a, vec3 b) { return {a.x > b.x, a.y > b.y, a.z > b.z}; }
static bvec3 equal(vec3 a, vec3 b) { return {a.x == b.x, a.y == b.y, a.z == b.z}; }
static bvec2 lessThanEqual(vec2 a, vec2 b) { return {a.x <= b.x, a.y <= b.y}; }
static bool all(bvec3 a) { return a.x && a.y && a.z; }
static bool any(bvec3 a) { return a.x || a.y || a.z; }
static ivec2 textureSize(const image2D& i, int) { return {i.w, i.h}; }
static vec2 mix(vec2 a, vec2 b, float t) { return a + (b - a) * t; }
static ivec2 mk_ivec2(uint a, uint b) { return (ivec2){(int)a, (int)b}; }
static vec4 mk_vec4(vec2 a, vec2 b) { return (vec4){a.x, a.y, b.x, b.y}; }
static uvec4 texelFetch(const uimage2D& i, ivec2 p, int) { return imageLoad(i, p); }
static void imageStore(uimage2D& i, ivec2 p, uvec4 v) { if (i.in(p)) i.at[(size_t)p.y * i.w + p.x] = v; }
static bvec2 greaterThan(ivec2 a, ivec2 b) { return {a.x > b.x, a.y > b.y}; }
static vec2 min(vec2 a, vec2 b) { return (vec2){std::min(a.x, b.x), std::min(a.y, b.y)}; }
static uint half_of(float v) {   // (a half float's bits)
    int e; const float m = frexpf(fabsf(v), &e);
    const uint bits = v == 0 ? 0 : e < -13 ? (uint)lrintf(ldexpf(fabsf(v), 24)) : (uint)((e + 13) << 10) + (uint)lrintf(ldexpf(m, 11)) ;
    return bits | (v < 0 ? 0x8000u : 0u);
}
static float length(vec3 v) { return sqrtf(dot(v, v)); }
static uint packHalf2x16(vec2 v) { return half_of(v.x) | half_of(v.y) << 16; }
static long reads = 0;   // (what a pass looks up)
template <class I> static auto read_texelFetch(const I& i, ivec2 p, int l) { reads++; return texelFetch(i, p, l); }
template <class I> static vec4 read_textureLod(const I& i, vec2 p, float l) { reads++; return textureLod(i, p, l); }
'''
FIXTURE = r'''
#include "gpu/headset/world.h"
#include "third_party/psvr2/gaze.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
constexpr int RW = 640, RH = 360, PW = 1280, PH = 720, EW = 720, EH = 810;   // (half of what the console draws, each way)
constexpr float kHalfEyes = .032f;
static const float kOut = 1.84f, kIn = .95f, kUp = 1.33f;
enum { BOX = 1, FLOOR = 2, POST = 4 };
struct Hit { float z; vec3 c; bool box; vec3 at; };
static float box_z = 2, box_x = 0;
static vec3 cam = {0, 0, 0};   // (where the game's camera is, and the box, at the time that is looked at)
static float fine = 0;   // (fine stripes on it, 4.5 pixels of the picture wide 8 m away)
static vec3 wall(float x, float y) { return fine * sinf(x * 60) + (vec3){.10f + .06f * sinf(x * .9f), .35f + .15f * sinf(y * .8f + 1), .45f + .15f * sinf((x + y) * .5f)}; }
// what somebody at o sees in direction d: z, how far away it is straight ahead of the place the picture was drawn from
static Hit look(int what, vec3 o, vec3 d) {
    const auto plate = [&](float z) { const float k = (-z - o.z) / d.z; return (vec3)(o + d * k); };
    vec3 p = plate(8);
    Hit h{8, wall(p.x, p.y), false, p};
    if ((what & FLOOR) && d.y < 0) { const vec3 q = o + d * ((-1.5f - o.y) / d.y); if (-q.z < h.z && -q.z > .2f) h = {-q.z, wall(q.x * 2, -q.z * 2) * .8f, false, q}; }
    if (what & BOX) { const vec3 q = plate(box_z); if (fabsf(q.x - .1f - box_x) <= .175f * box_z && fabsf(q.y) <= .2f * box_z && box_z < h.z) h = {box_z, (vec3){.9f, .05f + .03f * sinf(q.y / box_z * 30), .05f}, true, q}; }
    if (what & POST) { const vec3 q = plate(1.2f); if (fabsf(q.x + .5f) <= .012f) h = {1.2f, (vec3){.9f, .05f, .05f}, true, q}; }
    return h;
}
// the eyes: where they look and are now, in the place the picture was drawn from
static headset::Tracking now_(float yaw = 0, float pitch = 0, float x = 0, float y = 0, float z = 0) {
    headset::Tracking t{};
    const float q[4] = {sinf(pitch / 2) * cosf(yaw / 2), cosf(pitch / 2) * sinf(yaw / 2), -sinf(pitch / 2) * sinf(yaw / 2), cosf(pitch / 2) * cosf(yaw / 2)};
    for (int e = 0; e < 2; e++) {
        const float side[3] = {e ? kHalfEyes : -kHalfEyes, 0, 0}; float turned[3];
        headset::rotate(q, side, turned);
        for (int i = 0; i < 4; i++) t.q[e][i] = q[i];
        t.eye[e][0] = turned[0] + x, t.eye[e][1] = turned[1] + y, t.eye[e][2] = turned[2] + z;
    }
    t.tangents[0] = kOut, t.tangents[1] = kIn, t.tangents[2] = t.tangents[3] = kUp;
    return t;
}
static headset::Tracking at_now = now_();
static vec3 eye_at(int e) { return cam + (vec3){at_now.eye[e][0], at_now.eye[e][1], at_now.eye[e][2]}; }
static vec3 toward(vec2 t) { const float v[3] = {t.x, t.y, -1}; float d[3]; headset::rotate(at_now.q[0], v, d); return (vec3){d[0], d[1], d[2]}; }
struct Images { image2D depth, motion, nearness, moves, tiles, before[2], after[2], fit, layer, eyes, moved, near_[2], moves_[2]; uimage2D keys; } g;
static headset::Lens lens;
static headset::Sample aimed;   // (what the player aims along)
static float look_at[4] = {0, 0, 0, -1}, sharp = 0;   // (sharp everywhere, and not sharpened)
static float encode(float v) { return v <= .0031308f ? 12.92f * v : 1.055f * powf(v, 1 / 2.4f) - .055f; }
static void picture(int what, int k, float moved = 0) {
    lens = headset::lens_of((const float[4]){kOut, kIn, kUp, kUp});
    g.depth.make(RW, RH, mk_vec4(0.0f)), g.before[k].make(PW, PH, mk_vec4(0.0f));
    const float a = 1.0001f, b = -.1f;   // (the game's depth: 0 at 10 cm, 1 far away)
    for (int y = 0; y < RH; y++) for (int x = 0; x < RW; x++)
        g.depth(x, y).x = a + b / look(what, (vec3){moved, 0, 0}, (vec3){((x + .5f) / RW * 2 - 1) * lens.x, (1 - (y + .5f) / RH * 2) * lens.y, -1}).z;
    for (int y = 0; y < PH; y++) for (int x = 0; x < PW; x++)
        g.before[k](x, y) = mk_vec4(look(what, (vec3){moved, 0, 0}, (vec3){((x + .5f) / PW * 2 - 1) * lens.x, (1 - (y + .5f) / PH * 2) * lens.y, -1}).c, 1);
    g.after[k] = g.before[k];
}
static void eyes(int k) {
    g.nearness.make(RW, RH, mk_vec4(-1.0f)), g.tiles.make((RW + 31) / 32, (RH + 7) / 8, mk_vec4(-1.0f));
    g.moves.make(RW, RH, mk_vec4(-1.0f));
    NEAR::pc = {{RW, RH}, {1.0001f, 1 / -.1f}, 0}, NEAR::depth_in = &g.depth, NEAR::motion_in = &g.depth, NEAR::nearness = &g.nearness, NEAR::motion = &g.moves;
    run(RW, RH, [] { NEAR::main_(); });
    TILES::pc = {{RW, RH}}, TILES::nearness = &g.nearness, TILES::tiles = &g.tiles;
    run(g.tiles.w, g.tiles.h, [] { TILES::main_(); });
    if (!g.layer.w) g.layer.make(PW, PH, mk_vec4(0.0f, 0.0f, 0.0f, 1.0f));
    g.eyes.make(2 * EW, EH, mk_vec4(-1.0f));
    headset::Eyes e = headset::eyes_of(now_(), at_now, headset::Follow{}, float(PH) / PW, look_at, sharp);
    headset::aim_seen(aimed, aimed, 1, e);
    e.size[0] = EW, e.size[1] = EH, e.render[0] = RW, e.render[1] = RH;
    static_assert(sizeof e == sizeof EYES::pc); memcpy(&EYES::pc, &e, sizeof e);
    EYES::scene = &g.before[k], EYES::nearness = &g.nearness, EYES::tiles = &g.tiles, EYES::layer = &g.layer, EYES::before = &g.before[k], EYES::between = &g.moves, EYES::eyes = &g.eyes;
    reads = 0, run(EW, EH / 2, [] { EYES::main_(); });   // (2x2 pixels at a time)
}
static vec2 direction(int e, int x, int y) {
    const float left = e ? kIn : kOut;
    return (vec2){-left + (x + .5f) / EW * (kIn + kOut), kUp - (y + .5f) / EH * 2 * kUp};
}
// ---- a picture between two of the game's
struct Time { vec3 cam; float box; };
static vec2 on_picture(vec3 p, vec3 from) { const vec3 r = p - from; return (vec2){(r.x / -r.z / lens.x * .5f + .5f) * RW, (.5f - r.y / -r.z / lens.y * .5f) * RH}; }
// picture k, of time t, with its depth and its motion to where everything was at time `was`
static void draw(int what, int k, Time t, Time was) {
    lens = headset::lens_of((const float[4]){kOut, kIn, kUp, kUp});
    g.depth.make(RW, RH, mk_vec4(0.0f)), g.motion.make(RW, RH, mk_vec4(0.0f)), g.before[k].make(PW, PH, mk_vec4(0.0f));
    box_x = t.box;
    for (int y = 0; y < RH; y++) for (int x = 0; x < RW; x++) {
        const Hit h = look(what, t.cam, (vec3){((x + .5f) / RW * 2 - 1) * lens.x, (1 - (y + .5f) / RH * 2) * lens.y, -1});
        const float z = -(h.at.z - t.cam.z);
        g.depth(x, y).x = 1.0001f - .1f / z;
        const vec2 m = on_picture(h.box ? h.at - (vec3){t.box - was.box, 0, 0} : h.at, was.cam) - mk_vec2(x + .5f, y + .5f);
        g.motion(x, y) = mk_vec4(m.x, m.y, 0, 0);
    }
    for (int y = 0; y < PH; y++) for (int x = 0; x < PW; x++) g.before[k](x, y) = mk_vec4(look(what, t.cam, (vec3){((x + .5f) / PW * 2 - 1) * lens.x, (1 - (y + .5f) / PH * 2) * lens.y, -1}).c, 1);
    g.near_[k].make(RW, RH, mk_vec4(-1.0f)), g.moves_[k].make(RW, RH, mk_vec4(-1.0f));
    NEAR::pc = {{RW, RH}, {1.0001f, 1 / -.1f}, 1}, NEAR::depth_in = &g.depth, NEAR::motion_in = &g.motion, NEAR::nearness = &g.near_[k], NEAR::motion = &g.moves_[k];
    run(RW, RH, [] { NEAR::main_(); });
}
// both eyes at `part` of the way from picture 0 to picture 1. before_too: picture 0's own motion is known as well
static void between(float part, bool before_too = true) {
    g.keys.make(RW, RH, mk_uvec4(77u)), g.nearness.make(RW, RH, mk_vec4(-1.0f)), g.moved.make(RW, RH, mk_vec4(-1.0f)), g.tiles.make((RW + 31) / 32, (RH + 7) / 8, mk_vec4(-1.0f));
    WIPE::pc = {{RW, RH}}, WIPE::keys = &g.keys, run(RW, RH, [] { WIPE::main_(); });
    MOVE::keys = &g.keys, MOVE::pc = {{RW, RH}, 1 - part, 1}, MOVE::nearness = &g.near_[1], MOVE::motion = &g.moves_[1], run(RW, RH, [] { MOVE::main_(); });
    if (before_too) MOVE::pc = {{RW, RH}, -part, 0}, MOVE::nearness = &g.near_[0], MOVE::motion = &g.moves_[0], run(RW, RH, [] { MOVE::main_(); });
    LAND::pc = {{RW, RH}, part}, LAND::nearness = &g.near_[1], LAND::motion = &g.moves_[1], LAND::nearness0 = &g.near_[0], LAND::motion0 = &g.moves_[0], LAND::keys = &g.keys, LAND::near_then = &g.nearness, LAND::between = &g.moved;
    run(RW, RH, [] { LAND::main_(); });
    TILES::pc = {{RW, RH}}, TILES::nearness = &g.nearness, TILES::tiles = &g.tiles;
    run(g.tiles.w, g.tiles.h, [] { TILES::main_(); });
    g.layer.make(PW, PH, mk_vec4(0.0f, 0.0f, 0.0f, 1.0f)), g.eyes.make(2 * EW, EH, mk_vec4(-1.0f));
    headset::Eyes e = headset::eyes_of(now_(), at_now, headset::Follow{}, float(PH) / PW, look_at, sharp, part);
    e.size[0] = EW, e.size[1] = EH, e.render[0] = RW, e.render[1] = RH;
    memcpy(&EYES::pc, &e, sizeof e);
    EYES::scene = &g.before[1], EYES::before = &g.before[0], EYES::between = &g.moved, EYES::nearness = &g.nearness, EYES::tiles = &g.tiles, EYES::layer = &g.layer, EYES::eyes = &g.eyes;
    reads = 0, run(EW, EH / 2, [] { EYES::main_(); });
}
static Time then(Time a, Time b, float part) { return {a.cam + (b.cam - a.cam) * part, a.box + (b.box - a.box) * part}; }
struct Result { double seen = 0, hidden = 0; int n = 0, holes = 0, box_in_holes = 0, box_there = 0, box = 0, wrong_box = 0; };
static Result compare(int what, int only = -1) {
    Result r;
    for (int e = 0; e < 2; e++) for (int y = 8; y < EH - 8; y++) for (int x = 8; x < EW - 8; x++) {
        if (only >= 0 && only != e) continue;
        const vec2 t = direction(e, x, y);
        const Hit h = look(what, eye_at(e), toward(t));
        // (what a turned head sees beside the picture is not in it)
        const vec3 rel = h.at - cam, back = rel / -rel.z;
        if (fabsf(back.x) > lens.x * .985f || fabsf(back.y) > lens.y * .985f) continue;
        const vec3 o = g.eyes(e * EW + x, y).xyz;
        const float err = std::max(std::max(fabsf(o.x - encode(h.c.x)), fabsf(o.y - encode(h.c.y))), fabsf(o.z - encode(h.c.z))) * 255;
        // the same place from where the picture was drawn: hidden there, there is nothing to take it from
        const bool hole = look(what, cam, back).z < h.z * .9f, red = o.x > .75f && o.y < .5f;
        bool edge = false;
        for (int i = 0; i < 9 && !edge; i++) edge = look(what, eye_at(e), toward((vec2){t.x + (i % 3 - 1) * .008f, t.y + (i / 3 - 1) * .008f})).box != h.box;
        if (edge) continue;
        if (h.box) r.box++, r.box_there += red;
        else if (hole) r.holes++, r.box_in_holes += red, r.hidden += err;
        else r.n++, r.seen += err, r.wrong_box += red;
    }
    r.seen /= std::max(r.n, 1), r.hidden /= std::max(r.holes, 1);
    return r;
}
int main() {
    // the wall alone, and the floor: a surface at every distance, each eye's own
    for (int what : {0, (int)FLOOR}) {
        picture(what, 0), eyes(0);
        const Result r = compare(what);
        printf("%-28s mean %.2f of 255\n", what ? "a floor" : "a wall", r.seen);
        CHECK(r.seen < 1.0);
        // (and what is being avoided: both eyes with the same picture)
        const image2D stereo = g.eyes;
        for (int y = 0; y < EH; y++) for (int e = 0; e < 2; e++) for (int x = 0; x < EW; x++) { const vec2 t = direction(e, x, y); const vec3 c = look(what, (vec3){0, 0, 0}, toward(t)).c; g.eyes(e * EW + x, y) = (vec4){encode(c.x), encode(c.y), encode(c.z), 1}; }
        const Result flat = compare(what); printf("%-28s mean %.2f of 255\n", "  (one picture for both)", flat.seen);
        CHECK(flat.seen > 2 * r.seen);
        g.eyes = stereo;
    }
    // a box 2 m and 80 cm away: where each eye sees it, whole; beside it the wall, also where only that eye can see it
    for (int e = 0; e < 4; e++) {
        if (!(e & 1)) box_z = e ? .8f : 2, picture(BOX | FLOOR, 0), eyes(0);
        const Result r = compare(BOX | FLOOR, e & 1);
        printf("a box at %.1f m, eye %d        mean %.2f; %d of %d of the box there, %d beside it; %d px only this eye sees: mean %.1f, %d of the box in them\n", box_z, e & 1, r.seen, r.box_there, r.box, r.wrong_box,
               r.holes, r.hidden, r.box_in_holes);
        CHECK(r.seen < 1.0 && r.box_there > r.box * .995 && !r.wrong_box && r.holes > (e < 2 ? 50 : 600) && !r.box_in_holes && r.hidden < 14);
    }
    // a post 2.4 cm thick, 1.2 m away: once in each eye, in its own place
    picture(POST, 0), eyes(0);
    for (int e = 0; e < 2; e++) {
        const float want = (-.5f - (e ? kHalfEyes : -kHalfEyes)) / 1.2f;
        double sum = 0; int n = 0, runs = 0; bool in = false;
        for (int x = 0; x < EW; x++) { const vec3 o = g.eyes(e * EW + x, EH / 2).xyz; const bool red = o.x > .75f && o.y < .5f; if (red) sum += direction(e, x, 0).x, n++; runs += red && !in, in = red; }
        printf("a post, eye %d                at %.4f, should be %.4f, %d time(s)\n", e, n ? sum / n : 9., want, runs);
        CHECK(runs == 1 && fabs(sum / n - want) < .004);
    }
    // the head turned and moved since the picture was drawn: what is there now, not then
    for (int step = 0; step < 4; step++) {
        const float turn[4][5] = {{.07f, .035f, .03f, .01f, -.02f}, {-.07f, -.035f, -.03f, -.01f, .02f}, {0, 0, 0, .03f, 0}, {.12f, 0, 0, 0, 0}};
        const float* m = turn[step];
        at_now = now_(m[0], m[1], m[2], m[3], m[4]), box_z = step & 1 ? .8f : 2;
        picture(BOX | FLOOR, 0), eyes(0);
        const Result r = compare(BOX | FLOOR);
        // (what fills an uncovered strip comes from beside it: as far off as the strip is wide, so as far off as the eye moved)
        const float most = 16 * (1 + sqrtf(m[2] * m[2] + m[3] * m[3] + m[4] * m[4]) / kHalfEyes);
        printf("turned %5.2f %5.2f, moved %.0f %.0f %.0f cm: mean %.2f; %d of %d of the box there, %d beside it; %d px hidden before: mean %.1f, %d of the box in them\n", m[0], m[1], m[2] * 100, m[3] * 100, m[4] * 100,
               r.seen, r.box_there, r.box, r.wrong_box, r.holes, r.hidden, r.box_in_holes);
        CHECK(r.n > 500000 && r.seen < 1.2 && r.box_there > r.box * .99 && r.wrong_box <= r.n / 100000 && r.box_in_holes <= r.holes / 100 && r.hidden < most);
        at_now = now_(); const Result then = compare(BOX | FLOOR);   // (and what is being avoided: the picture of then)
        CHECK(then.seen > 3 * r.seen);
    }
    // turned far beside the picture: its edge, then black; nothing else
    at_now = now_(.9f); eyes(0);
    CHECK(g.eyes(20, EH / 2).x < .01f && g.eyes(20, EH / 2).y < .01f && g.eyes(2 * EW - 20, EH / 2).y > .05f);
    for (float yaw : {1.6f, 3.1f, -1.6f}) { at_now = now_(yaw, .3f); eyes(0); for (const vec4& v : g.eyes.at) for (int k = 0; k < 4; k++) CHECK(v[k] >= 0 && v[k] <= 1); }
    at_now = now_();
    // what the player aims along: dots from the hand away, for each eye where they are, each until something is before it; nothing else changes
    {
        static image2D without; box_z = 2, picture(BOX | FLOOR, 0), at_now = now_(.05f, .02f, .03f, .01f, 0), eyes(0), without = g.eyes;
        for (const float side : {-1.2f, .1f}) {   // (beside the box, and into it)
            const vec3 from = {side, -.2f, -.3f}, to = {side, 0, -2.2f}; const float l = length(to - from); const vec3 way = (to - from) / l;
            aimed.aims = true; for (int k = 0; k < 3; k++) aimed.aim[k] = from[k], aimed.aim[3 + k] = way[k];
            eyes(0); int seen = 0, hidden = 0, other = 0; static image2D left; left = g.eyes;
            float far = 1.5f; for (int i = 0; i < 7; i++, far *= 1.6f) for (int e = 0; e < 2; e++) {
                const vec3 p = from + way * far, d = p - eye_at(e); const float back[4] = {-at_now.q[0][0], -at_now.q[0][1], -at_now.q[0][2], at_now.q[0][3]}, v[3] = {d.x, d.y, d.z}; float r[3]; headset::rotate(back, v, r);
                const float tx = r[0] / -r[2], ty = r[1] / -r[2]; const int x = int((tx + (e ? kIn : kOut)) / (kIn + kOut) * EW), y = int((kUp - ty) / (2 * kUp) * EH);
                if (x < 8 || x >= EW - 8 || y < 8 || y >= EH - 8) continue;
                const Hit h = look(BOX | FLOOR, eye_at(e), d); const vec3 o = g.eyes(e * EW + x, y).xyz; const bool dot_there = o.x > .9f && o.y > .8f && o.z < .7f;
                if (fabsf(h.z + p.z) < .15f) continue;   // (just at it: either)
                if (-p.z < h.z) seen++, other += !dot_there; else hidden++, other += dot_there;
                for (int b = -8; b <= 8; b++) for (int a = -8; a <= 8; a++) left(e * EW + x + a, y + b) = without(e * EW + x + a, y + b);
            }
            int beside = 0; for (size_t i = 0; i < left.at.size(); i++) beside += left.at[i].x != without.at[i].x || left.at[i].y != without.at[i].y;
            printf("an aim at %.1f                 %d dots seen, %d behind something, %d of them wrong; %d px beside them not as without\n", side, seen, hidden, other, beside);
            CHECK(!other && !beside && seen >= 2 && (side < 0 ? seen >= 6 : hidden >= 4));
        }
        aimed.aims = false, eyes(0); for (size_t i = 0; i < without.at.size(); i++) CHECK(g.eyes.at[i].x == without.at[i].x);
        at_now = now_();
    }
    // sharp where the eyes look: there as sharp everywhere, elsewhere as right but made of far fewer looks
    {
        static image2D all; long full = 0; box_z = .8f; at_now = now_(.05f, 0, .01f), picture(BOX | FLOOR, 0);
        eyes(0), all = g.eyes, full = reads;
        for (int i = 0; i < 3; i++) {
            const float gx = i == 1 ? .35f : 0, gy = i == 1 ? -.3f : 0;
            gaze_cone_at(look_at, gx, gy, 10); if (i == 2) look_at[0] = look_at[1] = look_at[2] = look_at[3] = 0;   // (2: nowhere at all)
            eyes(0);
            const Result r = compare(BOX | FLOOR);
            int inside = 0, differs = 0;
            for (int e = 0; e < 2; e++) for (int y = 0; y < EH; y++) for (int x = 0; x < EW; x++) {
                const vec2 t = direction(e, x, y); const float c = (t.x * gx + t.y * gy + 1) / sqrtf((t.x * t.x + t.y * t.y + 1) * (gx * gx + gy * gy + 1));
                if (c < cosf(9.8f / 57.3f)) continue;
                const vec4 a = g.eyes(e * EW + x, y), b = all(e * EW + x, y); inside++, differs += a.x != b.x || a.y != b.y || a.z != b.z;
            }
            printf("looking at %5.2f %5.2f         mean %.2f; %d of %d of the box there, %d beside it, %d in what it hid; %d of %d px there not the sharp ones; %.0f %% of the looks\n", gx, gy, r.seen, r.box_there, r.box, r.wrong_box, r.box_in_holes, i == 2 ? 0 : differs, inside,
                   100. * reads / full);
            CHECK(r.seen < 1.2 && r.box_there > r.box * .985 && r.wrong_box <= r.n / 20000 && r.box_in_holes <= r.holes / 20 && (i == 2 || !differs));
            CHECK(reads < full * (i == 2 ? .45 : .6));
        }
        at_now = now_();
    }
    // fine stripes: how much of them is left where the eyes look, beside it, and there sharpened
    {
        float left[3];
        const auto stripes = [&](float gx, bool there) {   // (against what the eye would see, both without the wall under them)
            double have = 0, want = 0;
            for (int y = EH / 2 - 60; y < EH / 2 + 60; y++) for (int x = 40; x < EW - 40; x++) {
                const vec2 t = direction(1, x, y); if ((fabsf(t.x - gx) < .15f) != there || (!there && fabsf(t.x - gx) < .4f)) continue;
                const vec3 d = toward(t), p = eye_at(1) + d * ((-8 - eye_at(1).z) / d.z); if (fabsf(t.x) > lens.x * .8f) continue;
                const float all = encode(wall(p.x, p.y).y), f = fine; fine = 0; const float base = encode(wall(p.x, p.y).y); fine = f;
                have += (g.eyes(EW + x, y).y - base) * (all - base), want += (all - base) * (all - base);
            }
            return float(have / want);
        };
        fine = .08f; picture(0, 0);
        for (const float gx : {0.f, .6f}) {
            gaze_cone_at(look_at, gx, 0, 10);
            sharp = 0, eyes(0), left[0] = stripes(gx, true), left[1] = stripes(gx, false); sharp = .5f, eyes(0), left[2] = stripes(gx, true);
            printf("fine stripes, looking at %.1f  %.0f %% of them there, %.0f %% beside it, %.0f %% there sharpened\n", gx, 100 * left[0], 100 * left[1], 100 * left[2]);
            CHECK(left[0] > left[1] + .05f && left[2] > left[0] + .05f && left[2] < 1.6f);
            CHECK(fabsf(stripes(gx, false) - left[1]) < .01f);   // (beside it nothing is sharpened)
        }
        // no colour of its own at an edge, and an even surface as it was
        fine = 0; box_z = 2, picture(BOX, 0), eyes(0); const Result r = compare(BOX); CHECK(r.seen < 1.0);
        for (const vec4& v : g.eyes.at) for (int k = 0; k < 4; k++) CHECK(v[k] >= 0 && v[k] <= 1);
        look_at[0] = look_at[1] = look_at[2] = 0, look_at[3] = -1, sharp = 0;
    }
    // ---- between two pictures: a step to the side, one ahead, and the box on its own way before a still wall; at a third and two thirds
    {
        const struct { const char* what; vec3 step; float box; float z; } moves[] = {
            {"nothing moves", {0, 0, 0}, 0, 2}, {"the camera to the side", {.06f, 0, 0}, 0, 2}, {"the camera ahead", {0, 0, -.12f}, 0, 2}, {"the camera back and up", {0, .03f, .1f}, 0, 2},
            {"the box to the side", {0, 0, 0}, .12f, 2}, {"the box the other way, close", {0, 0, 0}, -.08f, .8f}, {"both", {.05f, 0, -.05f}, -.1f, 2}};
        for (const auto& m : moves) for (const float part : {1 / 3.f, 2 / 3.f}) for (const bool too : {true, false}) {
            if (!too && &m != std::end(moves) - 1) continue;
            box_z = m.z;
            const Time a{{0, 0, 0}, 0}, b{m.step, m.box}, z{m.step * -1.f, -m.box}, at = then(a, b, part);
            draw(BOX | FLOOR, 0, a, z), draw(BOX | FLOOR, 1, b, a), between(part, too);
            cam = at.cam, box_x = at.box;
            const Result r = compare(BOX | FLOOR);
            const image2D made = g.eyes;
            // (and what is being avoided: the newest picture as it is, at that time)
            g.nearness = g.near_[1]; TILES::nearness = &g.nearness, run(g.tiles.w, g.tiles.h, [] { TILES::main_(); });
            headset::Eyes e = headset::eyes_of(now_(), at_now, headset::Follow{}, float(PH) / PW, look_at, sharp); e.size[0] = EW, e.size[1] = EH, e.render[0] = RW, e.render[1] = RH;
            memcpy(&EYES::pc, &e, sizeof e), run(EW, EH / 2, [] { EYES::main_(); });
            const Result late = compare(BOX | FLOOR);
            printf("%-29s %.2f%s mean %.2f (the newest: %.2f); %d of %d of the box there (%d), %d beside it (%d); %d px hidden: mean %.1f, %d of the box in them\n", m.what, part, too ? " " : "*", r.seen, late.seen,
                   r.box_there, r.box, late.box_there, r.wrong_box, late.wrong_box, r.holes, r.hidden, r.box_in_holes);
            CHECK(r.n > 500000 && r.seen < 1.2 && r.box_there > r.box * .99 && r.wrong_box <= r.n / 20000 && r.box_in_holes <= r.holes / 20);
            if (&m != moves) CHECK(late.seen > 1.3 * r.seen || late.box_there < r.box_there - 200 || late.wrong_box > r.wrong_box + 200);
        }
        // a thing whose motion is not known (smoke, hair): one of the two pictures, not both over one another
        box_z = 2; const Time a{{0, 0, 0}, 0}, b{{0, 0, 0}, .12f};
        draw(BOX, 0, a, a), draw(BOX, 1, b, b);   // (its motion says it stands still)
        const auto half = [] { int n = 0; for (const vec4& o : g.eyes.at) n += o.x > .45f && o.x < .8f && o.y > .3f; return n; };   // (the box and the wall in one pixel: its edge, or a ghost)
        between(1), look_at[3] = -1; const int edge = half(); between(1 / 3.f); const int third = half(); between(.6f); const int more = half();
        printf("a thing without a motion      %d and %d px of the box and the wall in one, %d in one picture alone\n", third, more, edge);
        CHECK(edge > 0 && third <= edge * 1.3 && more <= edge * 1.3);
        // damaged motion and depth: a picture all the same
        draw(BOX | FLOOR, 0, a, a), draw(BOX | FLOOR, 1, b, a);
        for (int k = 0; k < 2; k++) for (size_t i = 0; i < g.moves_[k].at.size(); i += 5) g.moves_[k].at[i].x = i % 2 ? std::numeric_limits<float>::quiet_NaN() : 1e30f, g.near_[k].at[i / 2].x = i % 3 ? 1e30f : 0;
        between(.5f); for (const vec4& v : g.eyes.at) for (int k = 0; k < 4; k++) CHECK(v[k] >= 0 && v[k] <= 1);
        cam = (vec3){0, 0, 0}, box_x = 0;
    }
    // damaged depth: no picture of nothing, no endless search
    picture(BOX, 0); for (size_t i = 0; i < g.depth.at.size(); i += 7) g.depth.at[i].x = i % 2 ? std::numeric_limits<float>::quiet_NaN() : -1e30f;
    eyes(0); for (const vec4& v : g.eyes.at) for (int k = 0; k < 4; k++) CHECK(v[k] >= 0 && v[k] <= 1);

    // the HUD: a red plate that lets half of the scene through, and a white solid one, and a shadow, over a scene that moves
    const float glass[2] = {.5f, .3f};   // (how much shows through, its own red)
    const auto on_glass = [](int x, int y) { return x >= 200 && x < 400 && y >= 200 && y < 300; };
    const auto on_solid = [](int x, int y) { return x >= 900 && x < 1000 && y >= 500 && y < 560; };
    const auto on_shadow = [](int x, int y) { return x >= 600 && x < 700 && y >= 200 && y < 300; };
    g.fit.make(PW, PH, mk_vec4(std::numeric_limits<float>::quiet_NaN())), g.layer.make(PW, PH, mk_vec4(-1.0f));
    for (int f = 0; f < 12; f++) {
        const int k = f & 1;
        picture(FLOOR, k, f * .7f);
        for (int y = 0; y < PH; y++) for (int x = 0; x < PW; x++) {
            vec4& a = g.after[k](x, y);
            if (on_glass(x, y)) a = a * glass[0], a.x += glass[1], a.w = 1;
            if (on_shadow(x, y)) a = a * .6f, a.w = 1;
            if (on_solid(x, y)) a = mk_vec4(.8f, .8f, .8f, 1);
        }
        HUD::pc = {{PW, PH}, f > 0}, HUD::before = &g.before[k], HUD::after = &g.after[k], HUD::prev_before = &g.before[k ^ 1], HUD::prev_after = &g.after[k ^ 1], HUD::fit = &g.fit, HUD::layer = &g.layer;
        run(PW, PH, [] { HUD::main_(); });
        if (!f) {   // (not known yet how much shows through: the plate as it is, solid)
            const vec4 l = g.layer(300, 250), d = g.after[k](300, 250); CHECK(fabsf(l.x * l.x - d.x) < .01f && l.w < .005f);
            const vec4 s = g.layer(650, 250); CHECK(s.x + s.y + s.z < .02f && fabsf((s.w * 255 - 1) / 254 - .6f) < .01f);   // (only darker: a shadow, from the first)
        }
    }
    {   // the whole plate, over bright and dark places (the game's picture has 5 or 6 bits of a value: not simulated here)
        int known = 0, all = 0; double off = 0;
        for (int y = 200; y < 300; y++) for (int x = 200; x < 400; x++) { const vec4 l = g.layer(x, y); const float through = (l.w * 255 - 1) / 254; all++; if (through > .01f) known++, off += fabsf(through - glass[0]) + fabsf(l.x * l.x - glass[1]); }
        printf("the HUD's plate              known on %d of %d, off by %.3f\n", known, all, off / std::max(known, 1));
        CHECK(known > all * .9 && off / known < .03);
    }
    { const vec4 l = g.layer(950, 530); CHECK(fabsf(l.x * l.x - .8f) < .01f && l.w < .02f); }
    { const vec4 l = g.layer(100, 100); CHECK(l.x == 0 && l.y == 0 && l.z == 0 && l.w == 1); }
    eyes(1);
    // on the panel: the solid plate's middle, where screen_at says that place of the picture is; the wall where there is no HUD
    headset::Tracking t{}; for (int e = 0; e < 2; e++) t.q[e][3] = 1, t.eye[e][0] = e ? kHalfEyes : -kHalfEyes;
    t.tangents[0] = kOut, t.tangents[1] = kIn, t.tangents[2] = t.tangents[3] = kUp;
    int plates = 0;
    for (int e = 0; e < 2; e++) for (int y = 0; y < EH; y++) for (int x = 0; x < EW; x++) {
        float u, v;
        if (!headset::screen_at(t, headset::kScreen, e, (x + .5f) / EW, (y + .5f) / EH, &u, &v)) continue;
        const float px = u * PW, py = v * PH;
        if (px > 906 && px < 994 && py > 506 && py < 554) { const vec3 o = g.eyes(e * EW + x, y).xyz; plates++; CHECK(fabsf(o.x - encode(.8f)) < .02f && fabsf(o.y - encode(.8f)) < .02f); }
    }
    CHECK(plates > 100);
    puts("world.comp: PASS");
}
'''
def passes(source):
    """As test_fg_motion_shader.py's: each pass in a namespace of its own, its images as pointers, its push constants as pc"""
    out = []
    for name in PASSES:
        text = subprocess.run([shutil.which("clang++") or "clang++", "-E", "-P", "-x", "c++", "-DTEST_AS_CPP", "-DPASS_" + name, "-"], input=re.sub(r"(?m)^#(version|extension).*$", "", source),
                              capture_output=True, text=True, check=True, timeout=30).stdout
        text = re.sub(r"layout\(local_size_x[^)]*\)\s*in;", "", text)
        text = re.sub(r"layout\(push_constant\)\s*uniform\s+\w+\s*\{(.*?)\}\s*pc;", r"static struct {\1} pc;", text, flags=re.S)
        images = re.findall(r"layout\(binding = \d+[^)]*\)\s*uniform\s+(?:(?:readonly|writeonly|coherent)\s+)*(\w+)\s+(\w+);", text)
        text = re.sub(r"layout\(binding = \d+[^)]*\)\s*uniform[^;]*;", "", text)
        assert images and "layout" not in text, text[:400]
        for kind, image in images:
            text = re.sub(r"\b%s\b" % image, "(*%s)" % image, text)
        text = re.sub(r"\bout (vec4) ", r"\1& ", text)
        text = re.sub(r"\b(u?i?vec[234])\s*\(", r"mk_\1(", text)
        text = re.sub(r"\b(texelFetch|textureLod)\(", r"read_\1(", text)
        text = re.sub(r"\bvoid main\(\)", "static void main_()", text)
        text = re.sub(r"(?<![\w.])((?:\d+\.\d*|\.\d+)(?:e[-+]?\d+)?)(?![\w.])", r"\1f", text)
        out.append("namespace %s {\n%s\n%s\n}" % (name, "\n".join("static %s* %s;" % ("uimage2D" if kind == "uimage2D" else "image2D", image) for kind, image in images), text))
    return "\n".join(out)
def source_hash():
    return hashlib.sha256(SHADER.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
def write_header():
    text = "// generated by tests/test_headset_world_shader.py --write from world.comp (one module a pass): do not edit\n// source %s\n#pragma once\n#include <cstdint>\n" % source_hash()
    with tempfile.TemporaryDirectory() as tmp:
        for name in PASSES:
            spv = Path(tmp) / (name + ".spv")
            subprocess.run([shutil.which("glslangValidator"), "--quiet", "--target-env", "vulkan1.3", "-S", "comp", "-DPASS_" + name, "-o", str(spv), str(SHADER)], check=True, timeout=60)
            subprocess.run(["spirv-val", "--target-env", "vulkan1.3", str(spv)], check=True, timeout=60)
            data = spv.read_bytes()
            words = ["0x" + data[i:i + 4][::-1].hex() for i in range(0, len(data), 4)]
            text += "const uint32_t kHeadset%sSpv[] = {\n" % name.capitalize() + "".join("\t" + ",".join(words[i:i + 8]) + ",\n" for i in range(0, len(words), 8)) + "};\n"
    HEADER.write_text(text)
    print("wrote", HEADER)
def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    p.add_argument("--no-header", action="store_true", help="while the shader is being written: its C++ alone")
    a = p.parse_args()
    if a.write: write_header()
    assert a.no_header or "// source " + source_hash() in HEADER.read_text(), "world_comp_spv.h is of another world.comp: --write"
    clang = shutil.which("clang++")
    if not clang: return print("SKIP: no clang++ (its vector types stand in for GLSL's)")
    with tempfile.TemporaryDirectory() as tmp:
        source, exe = Path(tmp) / "world.cpp", Path(tmp) / "world"
        source.write_text(SHIM + passes(SHADER.read_text()) + FIXTURE)
        subprocess.run([clang, "-std=c++20", "-O2", "-Wno-unused-function", "-Wno-unused-variable", "-iquote", str(ROOT), str(source), "-o", str(exe)], check=True, timeout=120)
        subprocess.run([str(exe)], check=True, timeout=120)
    print("test_headset_world_shader: PASS")
if __name__ == "__main__":
    main()
