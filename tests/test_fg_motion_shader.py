"""The made frame from the scene's depth and motion (gpu/vk/shaders/fg_motion.comp), its passes compiled as C++ and run on a small scene
whose in-between picture is known: a figure (Link) crosses a moving background. Checked against that picture: the frame at 1/3 and at
2/3, no copy of the figure left behind, a still sign over the moving world, a wrong motion shown once and not twice, and the real
picture alone when either frame's motion is damaged. clang only (its vector types have GLSL's swizzles).
Also that gpu/vk/shaders/fg_motion_comp_spv.h was made of this source (--write: makes it; glslangValidator and spirv-val)."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHADER = ROOT / "gpu/vk/shaders/fg_motion.comp"
HEADER = ROOT / "gpu/vk/shaders/fg_motion_comp_spv.h"
PASSES = ("KEEP", "NEAREST", "SPREAD", "DOWN", "UP", "MAKE")

SHIM = r'''
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <vector>
using uint = uint32_t;
typedef float vec2 __attribute__((ext_vector_type(2)));
typedef float vec3 __attribute__((ext_vector_type(3)));
typedef float vec4 __attribute__((ext_vector_type(4)));
typedef int ivec2 __attribute__((ext_vector_type(2)));
typedef uint uvec2 __attribute__((ext_vector_type(2)));
typedef uint uvec3 __attribute__((ext_vector_type(3)));
typedef uint uvec4 __attribute__((ext_vector_type(4)));
struct bvec2 { bool x, y; };
static vec2 mk_vec2(float a) { return (vec2){a, a}; }
static vec2 mk_vec2(float a, float b) { return (vec2){a, b}; }
static vec2 mk_vec2(ivec2 a) { return (vec2){(float)a.x, (float)a.y}; }
static vec3 mk_vec3(float a) { return (vec3){a, a, a}; }
static vec4 mk_vec4(float a) { return (vec4){a, a, a, a}; }
static vec4 mk_vec4(float a, float b, float c, float d) { return (vec4){a, b, c, d}; }
static vec4 mk_vec4(vec2 a, float b, float c) { return (vec4){a.x, a.y, b, c}; }
static vec4 mk_vec4(vec3 a, float b) { return (vec4){a.x, a.y, a.z, b}; }
static ivec2 mk_ivec2(int a) { return (ivec2){a, a}; }
static ivec2 mk_ivec2(int a, int b) { return (ivec2){a, b}; }
static ivec2 mk_ivec2(vec2 a) { return (ivec2){(int)a.x, (int)a.y}; }
static ivec2 mk_ivec2(uvec2 a) { return (ivec2){(int)a.x, (int)a.y}; }
static uvec4 mk_uvec4(uint a) { return (uvec4){a, a, a, a}; }
static float mix(float a, float b, float t) { return a + (b - a) * t; }
static vec3 mix(vec3 a, vec3 b, float t) { return a + (b - a) * t; }
static vec4 mix(vec4 a, vec4 b, float t) { return a + (b - a) * t; }
static float clamp(float v, float a, float b) { return std::min(std::max(v, a), b); }
static ivec2 clamp(ivec2 v, ivec2 a, ivec2 b) { return (ivec2){std::min(std::max(v.x, a.x), b.x), std::min(std::max(v.y, a.y), b.y)}; }
static float min(float a, float b) { return b < a ? b : a; }
static float max(float a, float b) { return a < b ? b : a; }
static ivec2 max(ivec2 a, ivec2 b) { return (ivec2){std::max(a.x, b.x), std::max(a.y, b.y)}; }
static vec3 abs(vec3 a) { return (vec3){fabsf(a.x), fabsf(a.y), fabsf(a.z)}; }
static vec2 floor(vec2 a) { return (vec2){floorf(a.x), floorf(a.y)}; }
static float dot(vec2 a, vec2 b) { return a.x * b.x + a.y * b.y; }
static float length(vec2 a) { return sqrtf(dot(a, a)); }
static float smoothstep(float a, float b, float v) { v = clamp((v - a) / (b - a), 0.0f, 1.0f); return v * v * (3.0f - 2.0f * v); }
static bvec2 greaterThanEqual(ivec2 a, ivec2 b) { return {a.x >= b.x, a.y >= b.y}; }
static bvec2 greaterThanEqual(vec2 a, vec2 b) { return {a.x >= b.x, a.y >= b.y}; }
static bvec2 lessThan(ivec2 a, ivec2 b) { return {a.x < b.x, a.y < b.y}; }
static bvec2 lessThan(vec2 a, vec2 b) { return {a.x < b.x, a.y < b.y}; }
static bool any(bvec2 a) { return a.x || a.y; }
static bool all(bvec2 a) { return a.x && a.y; }
static uint floatBitsToUint(float a) { uint b; memcpy(&b, &a, 4); return b; }
template <class T, class S> struct ImageOf {   // (a texel past the edge is dropped or read as 0, as the hardware does)
    int w = 0, h = 0;
    std::vector<T> at;
    void make(int w_, int h_, T v) { w = w_, h = h_, at.assign((size_t)w * h, v); }
    bool in(ivec2 p) const { return p.x >= 0 && p.y >= 0 && p.x < w && p.y < h; }
    T& operator()(int x, int y) { return at[(size_t)y * w + x]; }
};
using image2D = ImageOf<vec4, float>;
using uimage2D = ImageOf<uvec4, uint>;
static vec4 imageLoad(const image2D& i, ivec2 p) { return i.in(p) ? i.at[(size_t)p.y * i.w + p.x] : mk_vec4(0.0f); }
static uvec4 imageLoad(const uimage2D& i, ivec2 p) { return i.in(p) ? i.at[(size_t)p.y * i.w + p.x] : mk_uvec4(0u); }
static void imageStore(image2D& i, ivec2 p, vec4 v) { if (i.in(p)) i.at[(size_t)p.y * i.w + p.x] = v; }
static void imageAtomicMax(uimage2D& i, ivec2 p, uint v) { if (i.in(p)) { auto& t = i.at[(size_t)p.y * i.w + p.x]; t.x = std::max(t.x, v); } }
static void imageAtomicAdd(uimage2D& i, ivec2 p, uint v) { if (i.in(p)) i.at[(size_t)p.y * i.w + p.x].x += v; }
static vec4 texelFetch(const image2D& i, ivec2 p, int) { return imageLoad(i, p); }
static vec4 textureLod(const image2D& i, vec2 uv, float) {   // (linear, clamped to the edge)
    const vec2 p = (vec2){uv.x * i.w - 0.5f, uv.y * i.h - 0.5f}, f = floor(p), r = p - f;
    const auto t = [&](int x, int y) { return i.at[(size_t)std::min(std::max((int)f.y + y, 0), i.h - 1) * i.w + std::min(std::max((int)f.x + x, 0), i.w - 1)]; };
    return mix(mix(t(0, 0), t(1, 0), r.x), mix(t(0, 1), t(1, 1), r.x), r.y);
}
static uvec3 gl_GlobalInvocationID;
template <class F> void run(int w, int h, F f) {   // (whole 8x8 groups, as a dispatch)
    for (uint y = 0; y < (uint)(h + 7) / 8 * 8; y++)
        for (uint x = 0; x < (uint)(w + 7) / 8 * 8; x++) gl_GlobalInvocationID = (uvec3){x, y, 0}, f();
}
'''

FIXTURE = r'''
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
constexpr int RW = 240, RH = 136, OW = 576, OH = 326;   // (the render and the shown size, 1 to 2.4 as 900p to 4K)
constexpr float SX = (float)OW / RW, SY = (float)OH / RH;
constexpr float kNaN = std::numeric_limits<float>::quiet_NaN();
struct Scene {
    vec2 world{7.0f, 2.0f};      // the background's move from one frame to the next, render pixels
    vec2 link{-9.0f, 3.0f};      // Link's
    vec2 at{120.0f, 70.0f};      // Link's middle in frame B
    vec2 half{12.0f, 22.0f};
    float far_ = 20.0f, near_ = 4.0f;
    bool sign = false;           // a still sign over the world (no motion of its own: the depth and motion are the world's)
};
static vec3 world_colour(vec2 p) {   // (smooth enough for a linear fetch, no repeat within the moves here)
    return (vec3){0.45f + 0.2f * sinf(p.x * 0.11f) + 0.1f * sinf(p.y * 0.07f + 1.0f), 0.5f + 0.2f * sinf(p.y * 0.13f + p.x * 0.05f),
                  0.6f + 0.15f * sinf((p.x + p.y) * 0.06f)};
}
static vec3 link_colour(vec2 p) { return (vec3){0.95f, 0.08f + 0.04f * sinf(p.y * 0.3f), 0.05f}; }
static bool in_link(const Scene& s, vec2 render, float t) {   // t: 0 frame A, 1 frame B
    const vec2 c = s.at - s.link * (1.0f - t), d = render - c;
    return fabsf(d.x) <= s.half.x && fabsf(d.y) <= s.half.y;
}
static bool in_sign(vec2 shown) { return shown.x >= 60 && shown.x < 120 && shown.y >= 40 && shown.y < 80; }
static vec3 truth(const Scene& s, int x, int y, float t) {
    const vec2 shown = (vec2){x + 0.5f, y + 0.5f}, r = (vec2){shown.x / SX, shown.y / SY};
    if (s.sign && in_sign(shown)) return ((uint)((int)shown.x / 5 * 7919 + (int)shown.y / 5 * 104729) * 2654435761u >> 31) ? (vec3){1, 1, 1} : (vec3){0, 0, 0};
    if (in_link(s, r, t)) return link_colour(r - (s.at - s.link * (1.0f - t)));
    return world_colour(r + s.world * (1.0f - t));
}
struct Frames {
    image2D a, b, out;                      // the two shown frames and the made one
    image2D motion[2], depth[2], kept[2], level[7];
    uimage2D bad[2], key;
} g;
static void shown(const Scene& s, image2D& i, float t) {
    i.make(OW, OH, mk_vec4(0.0f));
    for (int y = 0; y < OH; y++) for (int x = 0; x < OW; x++) i(x, y) = mk_vec4(truth(s, x, y, t), 1.0f);
}
// The scene's own depth (reversed, 1 at the near plane) and motion toward the frame before, as the upscaler is given them
static void inputs(const Scene& s, int which, float t) {
    g.motion[which].make(RW, RH, mk_vec4(0.0f)), g.depth[which].make(RW, RH, mk_vec4(0.0f));
    for (int y = 0; y < RH; y++) for (int x = 0; x < RW; x++) {
        const bool link = in_link(s, (vec2){x + 0.5f, y + 0.5f}, t);
        const vec2 m = link ? -s.link : -s.world;   // (toward where it was: truth)
        g.motion[which](x, y) = mk_vec4(m.x, m.y, 0.0f, 0.0f);
        g.depth[which](x, y) = mk_vec4(0.1f / (link ? s.near_ : s.far_), 0.0f, 0.0f, 0.0f);
    }
}
static void keep(int which) {
    g.kept[which].make(RW, RH, mk_vec4(-1.0f)), g.bad[which].make(1, 1, mk_uvec4(0u));
    KEEP::pc = {{RW, RH}, {0.0f, 0.1f}};
    KEEP::motion_in = &g.motion[which], KEEP::depth_in = &g.depth[which], KEEP::kept = &g.kept[which], KEEP::bad = &g.bad[which];
    run(RW, RH, [] { KEEP::main_(); });
}
static void make(float t, int flags) {
    g.key.make(RW, RH, mk_uvec4(0u));
    int w[7] = {RW}, h[7] = {RH};
    for (int i = 1; i < 7; i++) w[i] = (w[i - 1] + 1) / 2, h[i] = (h[i - 1] + 1) / 2;
    for (int i = 0; i < 7; i++) g.level[i].make(w[i], h[i], mk_vec4(0.0f));
    NEAREST::pc = {{RW, RH}, t}, NEAREST::kept = &g.kept[1], NEAREST::key = &g.key;
    run(RW, RH, [] { NEAREST::main_(); });
    SPREAD::pc = {{RW, RH}, t}, SPREAD::kept = &g.kept[1], SPREAD::key = &g.key, SPREAD::field = &g.level[0];
    run(RW, RH, [] { SPREAD::main_(); });
    for (int i = 1; i < 7; i++) {
        DOWN::pc = {{w[i - 1], h[i - 1]}, {w[i], h[i]}}, DOWN::fine = &g.level[i - 1], DOWN::coarse = &g.level[i];
        run(w[i], h[i], [] { DOWN::main_(); });
    }
    for (int i = 5; i >= 0; i--) {
        UP::pc = {{w[i], h[i]}, {w[i + 1], h[i + 1]}}, UP::fine = &g.level[i], UP::coarse = &g.level[i + 1];
        run(w[i], h[i], [] { UP::main_(); });
    }
    g.out.make(OW, OH, mk_vec4(-1.0f));
    MAKE::pc = {{OW, OH}, {RW, RH}, t, flags};
    MAKE::frame_a = &g.a, MAKE::frame_b = &g.b, MAKE::field = &g.level[0], MAKE::key = &g.key, MAKE::kept_a = &g.kept[0], MAKE::kept_b = &g.kept[1];
    MAKE::bad_a = &g.bad[0], MAKE::bad_b = &g.bad[1], MAKE::made = &g.out;
    run(OW, OH, [] { MAKE::main_(); });
}
static void scene(const Scene& s) {
    shown(s, g.a, 0.0f), shown(s, g.b, 1.0f);
    inputs(s, 0, 0.0f), inputs(s, 1, 1.0f);
}
struct Error { double mean = 0, worst = 0; int copies = 0; };   // copies: pixels as red as Link where he is not
static Error error(const Scene& s, float t, bool print, const char* what) {
    Error e;
    int n = 0;
    for (int y = 24; y < OH - 24; y++) for (int x = 40; x < OW - 40; x++) {   // (a move in from the edges)
        const vec3 v = truth(s, x, y, t), o = g.out(x, y).xyz, d = abs(v - o);
        const double m = std::max(d.x, std::max(d.y, d.z)) * 255.0;
        const vec2 r = (vec2){(x + 0.5f) / SX, (y + 0.5f) / SY};
        bool close = false;   // (within 2 render pixels of him: his edge)
        for (int k = 0; k < 9 && !close; k++) close = in_link(s, r + (vec2){(k % 3 - 1) * 2.0f, (k / 3 - 1) * 2.0f}, t);
        e.copies += !close && !(s.sign && in_sign((vec2){x + 0.5f, y + 0.5f})) && o.x - o.y > 0.55f;
        e.mean += m, e.worst = std::max(e.worst, m), n++;
    }
    e.mean /= n;
    if (print) printf("%-34s t %.2f: mean %.2f of 255, worst %.0f, copies of Link %d px\n", what, t, e.mean, e.worst, e.copies);
    return e;
}
static bool is_b() { for (size_t i = 0; i < g.out.at.size(); i++) for (int k = 0; k < 3; k++) if (g.out.at[i][k] != g.b.at[i][k]) return false; return true; }
static bool finite() { for (const vec4& v : g.out.at) for (int k = 0; k < 4; k++) if (!(v[k] >= 0.0f && v[k] <= 1.0f)) return false; return true; }

int main() {
    Scene s;
    for (float t : {1.0f / 3, 0.5f, 2.0f / 3}) {
        scene(s), keep(0), keep(1), make(t, 1);
        const Error e = error(s, t, true, "Link over a moving world");
        CHECK(finite());
        CHECK(e.mean < 1.5);
        CHECK(e.copies == 0);
    }
    // (what is being avoided: the two frames laid over one another)
    for (size_t i = 0; i < g.out.at.size(); i++) g.out.at[i] = (g.a.at[i] + g.b.at[i]) * 0.5f;
    const Error laid = error(s, 0.5f, true, "(the two frames blended as they are)");
    CHECK(laid.mean > 3.0 && laid.copies > 100);
    // Link stands still and the camera turns round him, and the other way about
    for (vec2 link : {(vec2){0.0f, 0.0f}, (vec2){20.0f, -4.0f}}) {
        Scene still = s;
        still.link = link;
        if (link.x) still.world = (vec2){0.0f, 0.0f};
        for (float t : {1.0f / 3, 2.0f / 3}) {
            scene(still), keep(0), keep(1), make(t, 1);
            const Error e = error(still, t, true, link.x ? "Link runs, the world still" : "Link still, the world moves");
            CHECK(e.mean < 1.5 && e.copies == 0);
        }
    }
    // A HUD that could not be told from the scene (flag 2), the world's motion under it: it stays
    Scene sign = s;
    sign.sign = true, sign.world = (vec2){10.0f, 0.0f};
    for (float t : {1.0f / 3, 2.0f / 3}) {
        scene(sign), keep(0), keep(1), make(t, 3);
        double sum = 0;
        for (int y = 40; y < 80; y++) for (int x = 60; x < 120; x++) sum += fabs(g.out(x, y).x - truth(sign, x, y, t).x) * 255.0;
        printf("a still sign                       t %.2f: mean %.1f of 255 on the sign\n", t, sum / 2400);
        CHECK(sum / 2400 < 1.0);
    }
    // A sword: thinner than its move, over a still world and over a moving one. The two frames are alike where it passes: still drawn there
    for (vec2 world : {(vec2){0.0f, 0.0f}, (vec2){7.0f, 2.0f}}) {
        Scene sword = s;
        sword.world = world, sword.link = (vec2){14.0f, 0.0f}, sword.half = (vec2){2.0f, 24.0f};
        for (float t : {1.0f / 3, 2.0f / 3}) {
            scene(sword), keep(0), keep(1), make(t, 1);
            const Error e = error(sword, t, true, world.x ? "a sword over a moving world" : "a sword over a still world");
            int whole = 0, all = 0;
            for (int y = 24; y < OH - 24; y++) for (int x = 40; x < OW - 40; x++) {
                const vec2 r = (vec2){(x + 0.5f) / SX, (y + 0.5f) / SY}, c = sword.at - sword.link * (1.0f - t);
                if (fabsf(r.x - c.x) > 1.2f || fabsf(r.y - c.y) > 22.0f) continue;
                all++, whole += g.out(x, y).x - g.out(x, y).y > 0.7f;
            }
            printf("                                   %d of %d of its pixels there\n", whole, all);
            CHECK(whole * 20 > all * 19 && e.copies == 0 && e.mean < 1.5);
        }
    }
    // Link without a motion of his own (the world's in its place): shown once, where one of the two frames has him, never twice
    for (float t : {1.0f / 3, 2.0f / 3}) {
        scene(s), keep(0), keep(1), make(t, 1);
        int edge = 0;   // (his soft edge as it is with his own motion)
        for (int y = 24; y < OH - 24; y++) for (int x = 40; x < OW - 40; x++) edge += g.out(x, y).x - g.out(x, y).y > 0.42f && g.out(x, y).x - g.out(x, y).y <= 0.7f;
        scene(s);
        for (int f = 0; f < 2; f++) for (vec4& m : g.motion[f].at) m = mk_vec4(-s.world.x, -s.world.y, 0.0f, 0.0f);
        keep(0), keep(1), make(t, 1);
        int half_red = 0, red = 0;
        for (int y = 24; y < OH - 24; y++) for (int x = 40; x < OW - 40; x++) {
            const float d = g.out(x, y).x - g.out(x, y).y;
            red += d > 0.7f, half_red += d > 0.42f && d <= 0.7f;
        }
        printf("Link without his own motion        t %.2f: %d px of him, %d px half see-through (%d with it)\n", t, red, half_red, edge);
        CHECK(red > (int)(4 * s.half.x * s.half.y * SX * SY * 0.6f));
        CHECK(half_red < edge * 3 / 2);
    }
    // Damaged motion: a few samples are nothing, more than one in 900 and the real picture is shown, whichever frame they are in
    scene(s);
    for (float v : {kNaN, 1e9f, -std::numeric_limits<float>::infinity()}) {
        scene(s), keep(0);
        g.motion[1](4 + 8 * 3, 4 + 8 * 5).x = v;   // (one bad sample of 510: the limit is one, so it counts as damaged)
        keep(1), make(0.5f, 1);
        CHECK(is_b());
        scene(s), keep(0);
        g.motion[1](1, 1).x = v;             // (beside the samples: that one pixel is taken as still, the rest is made)
        keep(1), make(0.5f, 1);
        CHECK(finite() && !is_b());
    }
    scene(s);
    for (int i = 0; i < RW * RH; i += 3) g.motion[0].at[i].y = kNaN;
    keep(0), keep(1), make(1.0f / 3, 1);
    CHECK(is_b());
    scene(s);
    for (vec4& d : g.depth[1].at) d.x = 1.5f;
    keep(0), keep(1), make(2.0f / 3, 1);
    CHECK(is_b());
    puts("fg_motion.comp: PASS");
}
'''


def passes(source):
    """The shader's passes as C++: each in a namespace of its own, its images as pointers, its push constants as pc"""
    out = []
    for name in PASSES:
        text = subprocess.run([shutil.which("clang++") or "clang++", "-E", "-P", "-x", "c++", "-DPASS_" + name, "-"], input=re.sub(r"(?m)^#(version|extension).*$", "", source),
                              capture_output=True, text=True, check=True, timeout=30).stdout
        text = re.sub(r"layout\(local_size_x[^)]*\)\s*in;", "", text)
        text = re.sub(r"layout\(push_constant\)\s*uniform\s+\w+\s*\{(.*?)\}\s*pc;", r"static struct {\1} pc;", text, flags=re.S)
        images = re.findall(r"layout\(binding = \d+[^)]*\)\s*uniform\s+(?:(?:readonly|writeonly|coherent)\s+)*(\w+)\s+(\w+);", text)
        text = re.sub(r"layout\(binding = \d+[^)]*\)\s*uniform[^;]*;", "", text)
        assert images and "layout" not in text, text[:400]
        for kind, image in images:
            text = re.sub(r"\b%s\b" % image, "(*%s)" % image, text)
        declared = "\n".join("static %s* %s;" % ("uimage2D" if kind == "uimage2D" else "image2D", image) for kind, image in images)
        text = re.sub(r"\b(u?i?vec[234])\s*\(", r"mk_\1(", text)
        text = re.sub(r"\bvoid main\(\)", "static void main_()", text)
        text = re.sub(r"(?<![\w.])((?:\d+\.\d*|\.\d+)(?:e[-+]?\d+)?)(?![\w.])", r"\1f", text)
        out.append("namespace %s {\n%s\n%s\n}" % (name, declared, text))
    return "\n".join(out)


def source_hash():
    return hashlib.sha256(SHADER.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def write_header():
    glslang = shutil.which("glslangValidator")
    text = "// generated by tests/test_fg_motion_shader.py --write from fg_motion.comp (one module a pass): do not edit\n// source %s\n#pragma once\n" % source_hash()
    with tempfile.TemporaryDirectory(prefix="fg-motion-") as tmp:
        for name in PASSES:
            spv = Path(tmp) / (name + ".spv")
            subprocess.run([glslang, "--quiet", "--target-env", "vulkan1.3", "-S", "comp", "-DPASS_" + name, "-o", str(spv), str(SHADER)], check=True, timeout=60)
            subprocess.run(["spirv-val", "--target-env", "vulkan1.3", str(spv)], check=True, timeout=60)
            data = spv.read_bytes()
            words = ["0x" + data[i:i + 4][::-1].hex() for i in range(0, len(data), 4)]
            text += "const uint32_t FG_MOTION_%s_COMP_SPV[] = {\n" % name
            text += "".join("\t" + ",".join(words[i:i + 8]) + ",\n" for i in range(0, len(words), 8)) + "};\n"
    HEADER.write_text(text, encoding="utf-8")
    print("wrote", HEADER)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    p.add_argument("--keep", type=Path)
    a = p.parse_args()
    if a.write:
        write_header()
    assert "// source " + source_hash() in HEADER.read_text(encoding="utf-8"), "fg_motion_comp_spv.h is of another fg_motion.comp: --write"
    clang = os.environ.get("CLANGXX") or shutil.which("clang++")
    if not clang:
        print("SKIP: no clang++ (its vector types stand in for GLSL's)")
        return
    with tempfile.TemporaryDirectory(prefix="fg-motion-") as tmp:
        folder = a.keep or Path(tmp)
        source, exe = folder / "fg_motion.cpp", folder / "fg_motion"
        source.write_text(SHIM + passes(SHADER.read_text(encoding="utf-8")) + FIXTURE, encoding="utf-8")
        subprocess.run([clang, "-std=c++17", "-O2", "-Wno-unused-function", "-Wno-unused-variable", str(source), "-o", str(exe)], check=True, timeout=120)
        subprocess.run([str(exe)], check=True, timeout=120)
    print("test_fg_motion_shader: PASS")


if __name__ == "__main__":
    main()
