/* The Insert menu's Shadow resolution: the sun's cascades at the game's own larger sizes. nx2/oot_shadow.py calls this
   after the game has chosen this frame's cascade size and rounded it to a multiple of 8, before it stores the size.

   The sizes are the game's: at the quality level it runs at its table holds 1600, the size it uses, and 2200, the
   largest of that level's entries; 3072 is its highest level's. Only the sun's shadow object is changed. The size is raised, never lowered, so a
   frame where the game asks for more keeps the game's. Nothing is written to the game's memory: Game's gives the
   game's size again from the next frame. */
#include "hos.h"
#include "../gpu/vk/vk_api.h"
#include "../gpu/vk/compat/hyrule_env.h"
#include <stdlib.h>

int rx_option(int id, int otherwise);

void hos_oot_shadow(Ctx *c, uint64_t shadow) {
    const int choice = rx_option(HOS_OPT_SHADOW_RES, 0);
    if (choice < 1 || choice > 2 || !shadow) return;
    if (recomp_load64(c, shadow) != 0x84baa0a8ULL) return;   /* the sun's shadow object */
    const uint32_t size = choice == 1 ? 2200 : 3072;
    if ((uint32_t)c->x[23] < size) c->x[23] = size;   /* w23: the rounded size */
}

/* (Longshot #2895) A character's shadow map side as nx2/oot_site_fixes.py leaves it, after the game made it from the camera's
   distance and before f_8049dd00 stores it: rounded up to a multiple of 64, so the map keeps one size while its side drifts by a
   few texels a frame (a new render target for every side before: about one a frame in Castle Town's market). Never less than the
   game's own, so never softer, and never across the sizes the game tells apart by side (384, 768: both multiples of 64).
   HOS_SHADOW_SIDE=0 (or off, false, no): the game's own; a side outside 2..8191 always */
enum { SHADOW_SIDE_STEP = 64, SHADOW_SIDE_MOST = 8191 };
static uint32_t shadow_side_round(uint32_t side) {
    if (side < 2 || side > SHADOW_SIDE_MOST) return side;
    const uint32_t up = (side + SHADOW_SIDE_STEP - 1) / SHADOW_SIDE_STEP * SHADOW_SIDE_STEP;
    return up > SHADOW_SIDE_MOST ? side : up;
}
uint32_t hos_shadow_side(uint32_t side) {
    static int on = -1;
    if (on < 0) {
        const char *e = getenv("HOS_SHADOW_SIDE");
        on = !(e && env_value_off(e));
    }
    return on ? shadow_side_round(side) : side;
}
