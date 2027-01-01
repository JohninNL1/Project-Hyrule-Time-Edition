// SPDX-License-Identifier: GPL-3.0-or-later
// What becomes of each piece of Link, and of what he holds, in a picture drawn from his eyes with the player's hands in it (arms.h). The renderer asks for
// each draw that may be one (gpu/vk/vk_draw.cpp own_arms). All passes of a frame get the same place of the hands: one is measured against the depth of another.
#ifdef HYRULE_HEADSET
#include "arms.h"
#include "world.h"

#include <atomic>
#include <cstdio>
#include <mutex>

extern "C" void ps5xr_log(const char* fmt, ...);

namespace headset {
bool first_arms();   // (session.cpp: a picture with the player's hands in it was asked for a moment ago)

namespace {
struct Placed { uint64_t frame = ~0ull, serial = 0; float camera[16]{}; Sample sample; Posed posed; };
struct Store {
    Arms arms;
    std::atomic<bool> ready{false};
    uint64_t maybe[64]{};                 // (a bit for each of 4,096 kinds of size: most of the world's things are none of these)
    uint32_t sizes[8]{};                  // (the bytes of his skeletons' palettes)
    std::mutex lock;
    Placed placed[4];
    unsigned next = 0;
    uint64_t serial = 0;
    struct { unsigned arms, gone, held, lost, other; } n{};
    std::vector<uint64_t> told;           // (the pieces the file has not)
};
Store& store() { static Store* s = new Store; return *s; }
uint32_t kind_of(uint64_t points) { return uint32_t(points * 0x9e3779b97f4a7c15ull >> 52); }

/// The player's hands for the camera a thing is drawn with
const Placed* placed_for(Store& t, const PieceAsked& a) {
    for (const Placed& p : t.placed)
        if (p.frame == a.frame && !std::memcmp(p.camera, a.view_projection, sizeof p.camera)) return &p;
    Sample s;
    if (!find(a.projection, a.view_projection, &s)) { t.n.lost++; return nullptr; }
    Placed& p = t.placed[t.next++ % 4];
    p.frame = a.frame, p.serial = ++t.serial, p.sample = s;
    std::memcpy(p.camera, a.view_projection, sizeof p.camera);
    if (s.arms) t.arms.pose(s.stance, &p.posed);
    return &p;
}
}   // namespace

bool arms_load(const char* path) {
    Store& t = store();
    if (t.ready) return true;
    FILE* f = fopen(path, "rb");
    if (!f) { ps5xr_log("no %s: the player's hands are not seen", path); return false; }
    std::vector<uint8_t> bytes;
    uint8_t part[65536];
    for (size_t n; bytes.size() < 64u << 20 && (n = fread(part, 1, sizeof part, f)) > 0;) bytes.insert(bytes.end(), part, part + n);
    fclose(f);
    if (!t.arms.load(bytes.data(), bytes.size())) { ps5xr_log("%s is not whole: the player's hands are not seen", path); return false; }
    t.arms.each_points([&](uint64_t points) { const uint32_t k = kind_of(points); t.maybe[k / 64] |= 1ull << k % 64; });
    for (uint32_t i = 0; i < 8; i++) t.sizes[i] = t.arms.matrices(i) * 48;
    ps5xr_log("Link's arms are there for the player's hands (%zu KB)", bytes.size() >> 10);
    t.ready = true;
    return true;
}
bool arms_may(uint64_t points, uint64_t a, uint64_t b) {
    const Store& t = store();
    if (!t.ready.load(std::memory_order_acquire)) return false;
    const uint32_t k = kind_of(points);
    bool may = (t.maybe[k / 64] >> k % 64 & 1) && t.arms.known(points);
    for (const uint32_t n : t.sizes) may |= n && (n == a || n == b);
    return may && first_arms();
}
Piece arms_piece(const PieceAsked& a, std::vector<float>& rows) {
    Store& t = store();
    std::lock_guard g(t.lock);
    const bool his = t.arms.his(a.matrices);
    const Arms::Thing* thing = his ? nullptr : t.arms.thing(a.points, a.matrices);
    if (!his && (!thing || (thing->kind != Arms::Worn && a.matrices > kThingRows))) return {};
    const Placed* p = placed_for(t, a);
    if (!p || !p->sample.arms) return {};
    const Sample& s = p->sample;
    if (his) {
        const Arms::Mesh* m = t.arms.mesh(a.points, a.count, a.matrices, s.stance.age);
        if (!m && std::find(t.told.begin(), t.told.end(), a.points ^ uint64_t(a.count) << 32) == t.told.end() && t.told.size() < 40) {
            t.told.push_back(a.points ^ uint64_t(a.count) << 32);
            ps5xr_log("a piece of Link's the file has not, left out: %llu bytes of points, %d indices, %u matrices", (unsigned long long)a.points, a.count, a.matrices);
        }
        rows.resize(size_t(a.matrices) * 12);
        if (!m || !m->kept || !t.arms.write(p->posed, m->model, a.place, rows.data(), a.matrices)) { t.n.gone += m != nullptr, t.n.other += !m; return {Piece::None}; }
        t.n.arms++;
        return {Piece::Ours, m->first, m->kept, p->serial};
    }
    if (thing->kind != Arms::Worn) {   // (near him: not one in a shop, or on the ground)
        const float* m = a.palette + 12 * (uint32_t(thing->root) < a.matrices ? thing->root : 0);
        float d[3];
        for (int i = 0; i < 3; i++) d[i] = m[i * 4 + 3] + a.place[i] - s.feet[i];
        if (!(d[0] * d[0] + d[2] * d[2] < .9f * .9f) || !(d[1] > -.4f && d[1] < 2.4f)) return {};
    }
    const bool shield = thing->kind == Arms::Shield, item = thing->kind == Arms::Held;
    if (item && !(s.drawn & 2)) return {};
    const bool shown = item || (shield ? (s.drawn & 16) && !(s.stance.age == 0 && a.points == 138320) : thing->kind == Arms::Sword && (s.drawn & 1));   // (the Hylian Shield stays on the child's back: he crouches under it)
    rows.resize(size_t(a.matrices) * 12);
    if (!shown || !t.arms.put(p->posed, *thing, shield ? 1 - s.sword : s.sword, a.place, a.palette, rows.data(), a.matrices)) { t.n.gone++; return {Piece::None}; }
    t.n.held++;
    return {Piece::Ours, 0, 0, p->serial};
}
const uint32_t* arms_indices(size_t* n) {
    const auto& v = store().arms.indices();
    if (n) *n = store().ready ? v.size() : 0;
    return v.data();
}
uint32_t arms_rows(uint32_t model) { return store().arms.matrices(model); }
void arms_report() {
    Store& t = store();
    std::lock_guard g(t.lock);
    if (t.n.arms | t.n.gone | t.n.held | t.n.lost | t.n.other)
        ps5xr_log("Link's arms: %u pieces drawn at the player's hands, %u things in them, %u left out (and %u the file has not); %u of an unknown camera", t.n.arms, t.n.held, t.n.gone, t.n.other, t.n.lost);
    t.n = {};
}
}   // namespace headset
#endif
