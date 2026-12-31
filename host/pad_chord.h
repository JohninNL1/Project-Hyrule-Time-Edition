/* (hyrule) The gamepad buttons that open and close the settings menu together: one definition for the menu, which acts on
   them (gpu/vk/vk_menu.cpp), and for the game's input, which must not see them (host/nn_hid.c). On the PS5 they are L1, R1 and
   the touchpad's click, the game's Minus there: while only the menu knew that, the click also opened the game's own map behind
   the menu, and a teleport chosen in the menu was lost to it. tests/test_menu_chord.py */
#pragma once
#include <stdint.h>
#ifdef __PROSPERO__
#define HOS_MENU_CHORD (1u << HOS_PAD_BACK | 1u << HOS_PAD_LSHOULDER | 1u << HOS_PAD_RSHOULDER)
#else
#define HOS_MENU_CHORD (1u << HOS_PAD_BACK | 1u << HOS_PAD_START)
#endif

/* The inputs the game gets: once all of the chord are down, each of its buttons is kept from the game until it is let go (the
   menu opens a frame or more later, and a finger may leave L1 before that). *kept: 0 at first */
static inline uint64_t pad_without_chord(uint64_t raw, uint64_t chord, uint64_t *kept) {
    if ((raw & chord) == chord) *kept |= chord;
    *kept &= raw;
    return raw & ~*kept;
}
