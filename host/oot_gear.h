/* SPDX-License-Identifier: GPL-3.0-or-later
   What Link has drawn, and each of it taken or put away: for the Sense controllers' gestures (gpu/headset/hands.h). After LongshotVR's
   equipment_host.c, put_away_host.c and bottle_host.c (GPL-3.0, SqueezyLemonade), which found all of it in the game 1.1.1: each place of his equipment is
   a handle of an actor whose Equipment part says whether it is drawn, as the game's own question f_804c8a60 reads it; and
   f_804c8690(Link) is what an event calls to put everything away. Its B button only does so while he stands still with nothing beside
   him: walking he rolls, beside somebody he talks. Included by host/hos_main.c, and by tests/test_headset_hands.py */
#pragma once
static int oot_gear_at(uint64_t a, uint64_t n) { return a >= HOS_HEAP_BASE && !(a & 7) && hos_guest_range(a, n) != NULL; }

/* the actor in a place of his equipment (user: his EquipmentUser), 0: none */
static uint64_t oot_gear_actor(Ctx *c, uint64_t user, int place) {
    if (!oot_gear_at(user, 0x20 + 0x18 * 8)) return 0;
    const uint64_t handle = user + 0x20 + 0x18 * (uint64_t)place, entry = recomp_load64(c, handle + 8);
    const uint32_t since = recomp_load32(c, handle + 0x10);
    if (since == UINT32_MAX || !oot_gear_at(entry, 0x50) || recomp_load32(c, entry + 0x48) != since) return 0;   /* (empty, or another thing has the entry now) */
    const uint64_t actor = recomp_load64(c, entry + 0x40);
    return oot_gear_at(actor, 0x278) ? actor : 0;
}
/* a bit for each place: 0 the sword, 1 the thing in his hands, 3 what he shoots with, 4 the shield. components: Link's (his actor +0x270) */
static uint32_t oot_gear_drawn(Ctx *c, uint64_t components) {
    const uint64_t user = oot_gear_at(components, 0x208) ? recomp_load64(c, components + 0x200) : 0;
    uint32_t drawn = 0;
    for (int place = 0; place < 8; place++) {
        const uint64_t actor = oot_gear_actor(c, user, place), parts = actor ? recomp_load64(c, actor + 0x270) : 0;
        const uint64_t equipment = oot_gear_at(parts, 0x1e0) ? recomp_load64(c, parts + 0x1d8) : 0;
        if (oot_gear_at(equipment, 0xa0) && (recomp_load8(c, equipment + 0x98) & 1) && recomp_load32(c, equipment + 0x9c) == 1) drawn |= 1u << place;
    }
    return drawn;
}

/* a function of the game's, on the thread it is on: all of that is as it was after it */
static uint64_t oot_gear_call(Ctx *c, uint64_t fn, uint64_t x0, uint64_t x1, uint64_t x2) {
    const A64Fn f = a64_lookup(fn);
    if (!f) return 0;
    const Ctx saved = *c;
    c->x[31] = (c->x[31] - 0x200) & ~0xfULL;
    c->x[0] = x0, c->x[1] = x1, c->x[2] = x2;
    f(c);
    const uint64_t answer = c->x[0];
    *c = saved;
    return answer;
}

/* in Link's update: what the player's hands want with his gear (host/headset_hooks.h HEADSET_TAKE_SWORD and the others) */
static void oot_gear_ask(Ctx *c, uint64_t actor, uint64_t components, uint32_t asked) {
    if (!asked) return;
    const uint64_t user = oot_gear_at(components, 0x208) ? recomp_load64(c, components + 0x200) : 0;
    const int known = oot_gear_at(user, 0x20 + 0x18 * 8);
    const struct { uint32_t bit, place; int take; const char *what; } each[] = {
        {HEADSET_STOW_SWORD, 0, 0, "the sword"}, {HEADSET_STOW_SHIELD, 4, 0, "the shield"}, {HEADSET_STOW_THING, 1, 0, "what is in his hands"}, {HEADSET_STOW_THING, 3, 0, "what he shoots with"},
        {HEADSET_TAKE_SHIELD, 4, 1, "the shield"}, {HEADSET_TAKE_SWORD, 0, 1, "the sword"}};
    if (asked & HEADSET_STOW_ALL) oot_gear_call(c, 0x804c8690ULL, actor, 0, 0);   /* (what the event node OneShotPlayerRequestAllEquipmentSheathed runs) */
    else for (unsigned i = 0; known && i < sizeof each / sizeof *each; i++)       /* (what the game itself runs for each place it draws, or puts back) */
        if (asked & each[i].bit) {
            oot_gear_call(c, each[i].take ? 0x806d6820ULL : 0x80e54c70ULL, user, each[i].place, 0);
            hos_log("headset: %s %s", each[i].what, each[i].take ? "is taken" : "goes back");
        }
    if (asked & HEADSET_STOW_ALL) hos_log("headset: what Link had drawn is put away");
}
