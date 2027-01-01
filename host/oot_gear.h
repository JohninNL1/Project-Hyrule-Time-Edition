/* SPDX-License-Identifier: GPL-3.0-or-later
   What Link has drawn, and all of it put away: for the Sense controllers' gestures (gpu/headset/hands.h). After LongshotVR's
   equipment_host.c and put_away_host.c (GPL-3.0, SqueezyLemonade), which found both in the game 1.1.1: each place of his equipment is
   a handle of an actor whose Equipment part says whether it is drawn, as the game's own question f_804c8a60 reads it; and
   f_804c8690(Link) is what an event calls to put everything away. Its B button only does so while he stands still with nothing beside
   him: walking he rolls, beside somebody he talks. Included by host/hos_main.c, and by tests/test_headset_hands.py */
#pragma once
static int oot_gear_at(uint64_t a, uint64_t n) { return a >= HOS_HEAP_BASE && !(a & 7) && hos_guest_range(a, n) != NULL; }

/* a bit for each place: 0 the sword, 1 the thing in his hands, 4 the shield. components: Link's (his actor +0x270) */
static uint32_t oot_gear_drawn(Ctx *c, uint64_t components) {
    const uint64_t user = oot_gear_at(components, 0x208) ? recomp_load64(c, components + 0x200) : 0;
    uint32_t drawn = 0;
    if (!oot_gear_at(user, 0x20 + 0x18 * 8)) return 0;
    for (int place = 0; place < 8; place++) {
        const uint64_t handle = user + 0x20 + 0x18 * (uint64_t)place, entry = recomp_load64(c, handle + 8);
        const uint32_t since = recomp_load32(c, handle + 0x10);
        if (since == UINT32_MAX || !oot_gear_at(entry, 0x50) || recomp_load32(c, entry + 0x48) != since) continue;   /* (empty, or another thing has the entry now) */
        const uint64_t actor = recomp_load64(c, entry + 0x40);
        const uint64_t parts = oot_gear_at(actor, 0x278) ? recomp_load64(c, actor + 0x270) : 0;
        const uint64_t equipment = oot_gear_at(parts, 0x1e0) ? recomp_load64(c, parts + 0x1d8) : 0;
        if (oot_gear_at(equipment, 0xa0) && (recomp_load8(c, equipment + 0x98) & 1) && recomp_load32(c, equipment + 0x9c) == 1) drawn |= 1u << place;
    }
    return drawn;
}

/* on the game's thread, in Link's update */
static void oot_gear_put_away(Ctx *c, uint64_t actor) {
    const A64Fn away = a64_lookup(0x804c8690ULL);   /* (what the event node OneShotPlayerRequestAllEquipmentSheathed runs) */
    if (!away) return;
    const Ctx saved = *c;
    c->x[31] = (c->x[31] - 0x200) & ~0xfULL;
    c->x[0] = actor;
    away(c);
    *c = saved;
    hos_log("headset: what Link had drawn is put away");
}
