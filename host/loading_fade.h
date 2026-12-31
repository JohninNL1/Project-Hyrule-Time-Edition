/* SPDX-License-Identifier: GPL-3.0-or-later
   (hyrule) Is a drawn piece of a 2D screen one of the game's black loading screen (the layout LoadingFade_00: the black over the
   whole picture and the icon in the corner)? For hos_wide_ui.c, which sees every piece as the game draws it (tests/test_world_cover.py).
   Needs recomp_load32 and recomp_load64 */
#pragma once
#include <stdint.h>
#include <string.h>

/* How opaque the piece is drawn, as f_8154ac30 works it out: what it has from its parents (+120) times its own (+116), which bit 3 of
   its flags (+168) leaves out. Less than 0: another screen's piece */
static inline float loading_fade_opacity(Ctx *c, uint64_t pane) {
    const uint64_t layout = recomp_load64(c, pane + 0x18);
    const uint64_t res = layout ? recomp_load64(c, layout + 0xf8) : 0;
    const uint64_t name = res ? recomp_load64(c, res + 0x18) : 0;
    uint64_t want[2] = {0, 0};
    memcpy(want, "LoadingFade_00", 15);   /* (its end as well) */
    if (!name || recomp_load64(c, name) != want[0] || (recomp_load64(c, name + 8) & 0x00ffffffffffffffULL) != want[1]) return -1.0f;
    const uint32_t from = (uint32_t)recomp_load32(c, pane + 120), own = (uint32_t)recomp_load32(c, pane + 116);
    float a, b;
    memcpy(&a, &from, 4), memcpy(&b, &own, 4);
    return recomp_load32(c, pane + 168) & 8u ? a : a * b;
}
