/* (Longshot #4640) The game's list of the text flags changed in a frame, made longer.

   The game's flag manager keeps the frame's changes of its text flags in a list of 96 until its update puts them in the flags,
   and stops itself (AbortImpl) at a change that finds the list full. An ordinary frame has 3 to 8. Leaving the Trial of the Hero
   puts the whole pouch back in one frame, up to three changes a thing: 86 or 87 on a complete save, 98 with more in the pouch,
   and the game ended there, before the save that follows (upstream's crash report of issue 4380).

   f_8119d100 sets the containers up, with the list's length in w3 and that of the ring of the flags to tell of in w4;
   nx2/oot_site_fixes.py calls this before its first instruction. The game's table of pouch things has 183, so 640 holds every
   change of one. A change takes 88 bytes and a flag to tell of 4, from the manager's own heap: 50 KB more of the 3363 KB free
   there. 0 (no list) and a negative length (worked out from the flags' number) stay as they are.

   HOS_TEXT_FLAGS_ROOM=<changes>: that length in place of 640; 0 (or off, false, no): the game's own. */
#include "hos.h"
#include "../gpu/vk/compat/hyrule_env.h"
#include <stdlib.h>

enum { TEXT_FLAGS_ROOM = 640, TEXT_FLAGS_MOST = 8192 };

/* The length to give a list the game asks `asked` for */
static uint32_t text_flags_room(uint32_t asked, uint32_t room) {
    return asked >= 1 && asked <= 0x7fffffffU && asked < room ? room : asked;
}

void hos_oot_text_flags_room(Ctx *c) {   /* (once a start, on the game's thread) */
    const char *e = getenv("HOS_TEXT_FLAGS_ROOM");
    const int set = !e || !*e ? TEXT_FLAGS_ROOM : env_value_off(e) ? 0 : atoi(e);
    const uint32_t room = set < 0 ? 0 : set > TEXT_FLAGS_MOST ? TEXT_FLAGS_MOST : (uint32_t)set;
    const uint32_t list = (uint32_t)c->x[3], told = (uint32_t)c->x[4];
    c->x[3] = text_flags_room(list, room);
    c->x[4] = text_flags_room(told, room);
    hos_log("text flags: room for %d changes in a frame, %d flags to tell of (the game's %d and %d)", (int)c->x[3], (int)c->x[4],
            (int)list, (int)told);
}
