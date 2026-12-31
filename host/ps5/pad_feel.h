/* What the DualSense gives back beside its rumble (pad_feel.c): the light bar with the hearts, and R2 with the bow, the hookshot and the rod. */
#pragma once

#include <stdint.h>

/* At the hero's update, on the game's thread (host/hos_main.c). */
void pad_feel_tap(uint64_t actor);
/* At each poll of the controllers, on their thread. */
void pad_feel_poll(void);
