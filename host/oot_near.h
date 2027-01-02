/* SPDX-License-Identifier: GPL-3.0-or-later
   First person in the PS VR2: what is close to Link's eyes is not left out. The game leaves out what its camera cannot see, by planes made for a camera some
   metres behind him; what is nearer than its near plane, as the things in his hands now are; and for a moment of each swing the sword itself. After
   LongshotVR's vr/items/gear/gear_near_host.c and equipment_host.c and its culling hook (GPL-3.0, SqueezyLemonade), for the game 1.1.1.
   Included by host/hos_main.c after oot_gear.h and oot_blade.h, and by tests/test_headset_game.py */
#pragma once
#include <math.h>
#define OOT_NEAR_ROOM 1.5f   /* (m round his eyes that count as seen) */
static struct { volatile uint64_t user, model[8]; volatile int64_t at; float place[3]; } oot_near;
static uint64_t oot_near_next(Ctx *c, uint64_t at, int off, uint64_t is) {
    const uint64_t p = oot_gear_at(at + off, 8) ? recomp_load64(c, at + off) : 0;
    return oot_gear_at(p, 0x20) && (!is || recomp_load64(c, p) == is) ? p : 0;
}
/* the model an actor is drawn with */
static uint64_t oot_near_model(Ctx *c, uint64_t actor) {
    uint64_t p = actor ? oot_near_next(c, actor, 0x270, 0) : 0;
    if (p) p = oot_near_next(c, p, 8, 0x84c81020ULL);
    if (p) p = oot_near_next(c, p, 0x18, 0x84c288a0ULL);
    if (p) p = oot_near_next(c, p, 0x18, 0);
    return p ? oot_near_next(c, p, 0, 0x84c28cc8ULL) : 0;
}
/* in Link's update */
static void oot_near_link(Ctx *c, uint64_t actor, uint64_t components, uint32_t drawn, int eyes) {
    if (!eyes) { oot_near.at = 0, oot_near.user = 0; return; }
    const uint64_t user = oot_gear_at(components, 0x208) ? recomp_load64(c, components + 0x200) : 0;
    for (int i = 0; i < 8; i++) oot_near.model[i] = drawn & (1u << i) ? oot_near_model(c, oot_gear_actor(c, user, i)) : 0;
    for (int k = 0; k < 3; k++) oot_near.place[k] = oot_blade_f(c, actor + 796 + 4 * k);
    oot_near.user = user, oot_near.at = hos_now_ns();
}
/* whether that is the camera at his eyes: not a shadow's, or a mirror's */
static int oot_near_eyes(const float e[3]) {
    const float x = e[0] - oot_near.place[0], y = e[1] - oot_near.place[1], z = e[2] - oot_near.place[2];
    return oot_near.at && hos_now_ns() - oot_near.at < 250000000LL && x * x + z * z < .8f * .8f && y > .5f && y < 2.3f;
}
/* the planes a camera's picture is left out by (x19: n x + d; and the same in the camera's own place): moved out until all round the eyes is inside */
void hos_oot_cull_view(Ctx *c) {
    const uint64_t s = c->x[19];
    static unsigned told;
    float e[3], f[3], mid;
    if (!oot_near.at || !oot_gear_at(s, 0x268)) return;
    for (int k = 0; k < 3; k++) e[k] = oot_blade_f(c, s + 0xe4 + 16 * k), f[k] = -oot_blade_f(c, s + 0xe0 + 16 * k);
    if (!oot_near_eyes(e)) return;
    const float zn = oot_blade_f(c, s + 0x1c8), zf = oot_blade_f(c, s + 0x1cc);
    mid = .5f * (zn + fminf(zf, zn + 20));
    if (!(zn > 0 && zf > zn) || !isfinite(mid)) return;
    float d[6], in[6];   /* (which side is in: where the middle of the picture is; all alike, or it is not what we know) */
    for (int i = 0; i < 6; i++) {
        float n[3], w = oot_blade_f(c, s + 0x1fc + 16 * i);
        d[i] = w, in[i] = w;
        for (int k = 0; k < 3; k++) n[k] = oot_blade_f(c, s + 0x1f0 + 16 * i + 4 * k), d[i] += n[k] * (e[k] + mid * f[k]), in[i] += n[k] * e[k];
        if (!isfinite(d[i]) || !isfinite(in[i]) || d[i] == 0 || (d[i] > 0) != (d[0] > 0)) return;
    }
    const float side = d[0] > 0 ? 1.f : -1.f;
    const float more = OOT_NEAR_ROOM;
    for (int i = 0; i < 6; i++) {
        const float lacks = more - side * in[i];
        if (lacks > 1e-3f) oot_blade_put(c, s + 0x1fc + 16 * i, oot_blade_f(c, s + 0x1fc + 16 * i) + side * lacks);
    }
    for (int i = 0; i < 4; i++) {
        const float z = oot_blade_f(c, s + 0x10 + 16 * i), w = oot_blade_f(c, s + 0x14 + 16 * i), q = -mid * z - w, way = q > 0 ? 1.f : -1.f, lacks = more + way * w;
        if (isfinite(q) && q != 0 && lacks > 1e-3f) oot_blade_put(c, s + 0x14 + 16 * i, w - way * lacks);
    }
    for (int k = 0; k < 3; k++) {
        const float low = oot_blade_f(c, s + 0x250 + 4 * k), high = oot_blade_f(c, s + 0x25c + 4 * k);
        if (low > e[k] - more) oot_blade_put(c, s + 0x250 + 4 * k, e[k] - more);
        if (high < e[k] + more) oot_blade_put(c, s + 0x25c + 4 * k, e[k] + more);
    }
    if (told++ < 3) hos_log("headset: all within %.1f m of Link's eyes counts as seen (near %.2f, far %.0f)", more, zn, zf);
}
/* a model against the near plane (v3, its distance; v1 the model's place before the camera, to the back is more): not for what is in his hands */
void hos_oot_near_test(Ctx *c) {
    const uint64_t model = c->x[19], s = c->x[9], ball = c->x[25];
    float e[3], near_at, z;
    int his = 0;
    if (!oot_near.at || !model) return;
    for (int i = 0; i < 8; i++) his |= oot_near.model[i] == model;
    if (!his || !hos_guest_range(s + 0xe4, 36) || !hos_guest_range(ball + 12, 4)) return;
    for (int k = 0; k < 3; k++) e[k] = oot_blade_f(c, s + 0xe4 + 16 * k);
    if (!oot_near_eyes(e)) return;
    const float size = oot_blade_f(c, ball + 12);
    memcpy(&near_at, c->vreg[3], 4), memcpy(&z, c->vreg[1], 4);
    if (!(near_at - size > -z) || !(-OOT_NEAR_ROOM - size <= -z)) return;
    const float now = -OOT_NEAR_ROOM;
    uint32_t w;
    memcpy(&w, &now, 4), a64_vset64(c->vreg[3], w);
}
/* an animation's word that a piece of his equipment is not to be seen (x0 his EquipmentUser, x1 the flag, x2 the place): not for a sword or shield he has drawn */
void hos_oot_gear_visible(Ctx *c) {
    const uint64_t user = c->x[0], flag = c->x[1];
    const uint32_t place = (uint32_t)c->x[2];
    if (!user || user != oot_near.user || (place != 0 && place != 4) || !hos_guest_range(flag, 1) || (recomp_load8(c, flag) & 1)) return;
    if (oot_near.at && hos_now_ns() - oot_near.at < 250000000LL && (oot_near.model[place] || (hos_guest_range(user + 0x13bc + place, 1) && (recomp_load8(c, user + 0x13bc + place) & 2)))) recomp_store8(c, flag, 1);
}
