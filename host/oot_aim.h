/* SPDX-License-Identifier: GPL-3.0-or-later
   First person in the PS VR2: what Link shoots and throws leaves from the player's hand, the way that points (gpu/headset/world.h Aim). After LongshotVR's
   vr/items/bow/bow_host.c, hookshot_host.c and boomerang_host.c (GPL-3.0, SqueezyLemonade), which found these places in the game 1.1.1. The game's own aim
   follows too (world.h Steer), so what it shows and where Link turns agree. Included by host/hos_main.c, and by tests/test_headset_game.py */
#pragma once
#include <math.h>
#include <string.h>
static struct { volatile uint64_t link, line; volatile int64_t aims_at, threw_at; volatile uint32_t drawn; } oot_aim;
#define OOT_AIM_MS 1000000LL
/* in Link's update: from his eyes, and whether he aims */
static void oot_aim_link(uint64_t actor, int aims, uint32_t drawn, int eyes) {
    oot_aim.link = eyes ? actor : 0, oot_aim.drawn = drawn;
    if (eyes && aims) oot_aim.aims_at = hos_now_ns();
}
static int oot_aim_lately(int64_t ms) { return oot_aim.link && oot_aim.aims_at && hos_now_ns() - oot_aim.aims_at < ms * OOT_AIM_MS; }
static void oot_aim_read(Ctx *c, uint64_t a, float v[3]) { for (int k = 0; k < 3; k++) { const uint32_t w = recomp_load32(c, a + 4 * k); memcpy(&v[k], &w, 4); } }
static void oot_aim_write(Ctx *c, uint64_t a, const float v[3]) { for (int k = 0; k < 3; k++) { uint32_t w; memcpy(&w, &v[k], 4); recomp_store32(c, a + 4 * k, w); } }
static float oot_aim_size(const float v[3]) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }

/* a shot of a bow or slingshot. At the entry of the game's shoot function (0) its owner's part is x: Link's or somebody else's; and twice while it makes the
   launch (1, 2) x has where it starts (+0x193c), how fast it goes (+0x1948), and what it goes to (+0x1954) */
void hos_oot_shot(Ctx *c, uint64_t x, int phase) {
    static _Thread_local int64_t his;
    static unsigned told;
    if (!phase) { his = oot_aim.link && hos_guest_range(x + 0x18, 8) && recomp_load64(c, x + 0x18) == oot_aim.link ? hos_now_ns() : 0; return; }
    if (!his || hos_now_ns() - his > 20 * OOT_AIM_MS || !hos_guest_range(x + 0x193c, 36)) return;
    float from[3], way[3], start[3], speed[3], to[3], line[3];
    const int how = headset_aim(from, way);
    if (!how) return;
    oot_aim_read(c, x + 0x193c, start), oot_aim_read(c, x + 0x1948, speed), oot_aim_read(c, x + 0x1954, to);
    for (int k = 0; k < 3; k++) line[k] = to[k] - start[k];
    const float fast = oot_aim_size(speed), span = oot_aim_size(line);
    if (!(fast > .01f && fast < 1000) || !(span > .01f && span < 1e6f)) return;
    for (int k = 0; k < 3; k++) line[k] = from[k] - start[k];
    const float moved = oot_aim_size(line);
    if (how == 2 && moved < 2) memcpy(start, from, sizeof start), memcpy(line, way, sizeof line);
    else {   /* (no hand to leave from: from where the game has it, to the place ten metres along the line) */
        for (int k = 0; k < 3; k++) line[k] += 10 * way[k];
        const float n = oot_aim_size(line);
        if (!(n > .1f && n < 100)) return;
        for (int k = 0; k < 3; k++) line[k] /= n;
    }
    for (int k = 0; k < 3; k++) speed[k] = fast * line[k], to[k] = start[k] + span * line[k];
    oot_aim_write(c, x + 0x193c, start), oot_aim_write(c, x + 0x1948, speed), oot_aim_write(c, x + 0x1954, to);
    if (phase == 1) headset_buzz(0);
    if (told++ < 60) hos_log("headset: shot from %.2f %.2f %.2f, %.2f %.2f %.2f, %.2f fast, %.2f m from the game's place", start[0], start[1], start[2], line[0], line[1], line[2], fast, moved);
}
/* the hookshot: the object that checks where its line ends (x19 as the game copies its answer into Link's aim), and in its own update the line's start and way */
void hos_oot_hook_query(Ctx *c) { if (oot_aim_lately(200) && (oot_aim.drawn & 2)) oot_aim.line = c->x[19]; }
void hos_oot_hook_aim(Ctx *c) {
    static const int origin[3] = {11, 12, 10};
    static unsigned told;
    float from[3], way[3];
    if (!c->x[19] || c->x[19] != oot_aim.line || !oot_aim_lately(200) || !(oot_aim.drawn & 2) || !headset_aim(from, way)) return;
    for (int k = 0; k < 3; k++) {
        uint32_t o, d;
        memcpy(&o, &from[k], 4), memcpy(&d, &way[k], 4);
        a64_vset64(c->vreg[origin[k]], o), a64_vset64(c->vreg[k], d);
    }
    if (told++ < 10) hos_log("headset: the hookshot's line from %.2f %.2f %.2f, %.2f %.2f %.2f", from[0], from[1], from[2], way[0], way[1], way[2]);
}
void hos_oot_hook_start(Ctx *c) {
    float from[3], way[3];
    if (c->x[19] && c->x[19] == oot_aim.line && oot_aim_lately(200) && (oot_aim.drawn & 2) && hos_guest_range(c->x[19] + 164, 12) && headset_aim(from, way) == 2) oot_aim_write(c, c->x[19] + 164, from);
}
/* the boomerang, as it is let go: the game asks where it is to fly (on its stack), for the actor in x21 */
void hos_oot_boomerang(Ctx *c) {
    const int64_t now = hos_now_ns();
    if (!oot_aim_lately(700) || (oot_aim.threw_at && now - oot_aim.threw_at > 100 * OOT_AIM_MS && now - oot_aim.threw_at < 1500 * OOT_AIM_MS)) return;   /* (and not on its way back) */
    const uint64_t actor = c->x[21], at = c->x[31] + 0x14;
    float from[3], way[3], to[3], start[3];
    char name[64];
    if (!hos_guest_range(actor, 0x330) || !hos_guest_range(at, 12)) return;
    oot_blade_name(c, actor, name);
    if ((strcmp(name, "Weapon_Boomerang") && strcmp(name, "Item_Boomerang")) || !headset_aim(from, way)) return;
    oot_aim_read(c, at, to), oot_aim_read(c, actor + 796, start);
    for (int k = 0; k < 3; k++) start[k] = to[k] - start[k];
    const float far = fminf(60, fmaxf(5, oot_aim_size(start)));
    for (int k = 0; k < 3; k++) to[k] = from[k] + far * way[k];
    if (!isfinite(to[0] + to[1] + to[2])) return;
    if (!oot_aim.threw_at || now - oot_aim.threw_at > 100 * OOT_AIM_MS) oot_aim.threw_at = now, headset_buzz(0), hos_log("headset: the boomerang flies %.1f m, %.2f %.2f %.2f", far, way[0], way[1], way[2]);
    oot_aim_write(c, at, to);
}
