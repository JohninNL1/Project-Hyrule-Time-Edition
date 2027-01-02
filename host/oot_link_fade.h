/* SPDX-License-Identifier: GPL-3.0-or-later
   The game makes whoever its camera comes too close to fade away. In first person the camera is at Link's own eyes, so that was Link: his arms and what
   they hold came and went, or were not drawn at all. From his eyes that is off for him, and back as it was after it. Found in the game 1.1.1 by LongshotVR
   (head_camera_host.c, GPL-3.0, SqueezyLemonade): the actor's ActiveCameraAlpha part, its share at +0x44 (1: whole) and the switch that the
   game's own OneShotActiveCameraAlphaChangeEnable sets, bit 0 at +0x48. Included by host/hos_main.c, and by tests/test_headset_game.py */
#pragma once
struct oot_fade { uint64_t part; uint8_t was; int told; };   /* (the part whose switch is off by us, 0 none, and what it was) */

static int oot_fade_at(uint64_t a, uint64_t n) { return a >= HOS_HEAP_BASE && !(a & 7) && hos_guest_range(a, n) != NULL; }

/* on the game's thread, in Link's update. own: the picture is drawn from his eyes */
static void oot_link_fade(Ctx *c, struct oot_fade *f, uint64_t actor, int own) {
    if (!own && !f->part) return;
    const uint64_t parts = oot_fade_at(actor, 0x278) ? recomp_load64(c, actor + 0x270) : 0;
    uint64_t part = oot_fade_at(parts, 0x110) ? recomp_load64(c, parts + 0x108) : 0;
    if (!oot_fade_at(part, 0x50)) part = 0;
    if (f->part && (f->part != part || !own)) {
        if (f->part == part) recomp_store8(c, part + 0x48, (uint8_t)((recomp_load8(c, part + 0x48) & ~1u) | (f->was & 1u)));
        f->part = 0;
    }
    if (!part || !own) return;
    const uint32_t bits = recomp_load32(c, part + 0x44);
    float share;
    memcpy(&share, &bits, sizeof share);
    if (!(share >= 0.0f && share <= 1.0f)) return;   /* (no share at all: another game than we know) */
    const uint8_t on = recomp_load8(c, part + 0x48);
    if (!f->part) {
        f->part = part, f->was = on;
        if (f->told++ < 8) hos_log("headset: the game's camera no longer fades %#llx: it had it at %.2f, switch %d", (unsigned long long)actor, share, on & 1);
    }
    if (on & 1) recomp_store8(c, part + 0x48, (uint8_t)(on & ~1u));
    if (share != 1.0f) {
        const float whole = 1.0f;
        uint32_t w;
        memcpy(&w, &whole, sizeof w);
        recomp_store32(c, part + 0x44, w);
    }
}
