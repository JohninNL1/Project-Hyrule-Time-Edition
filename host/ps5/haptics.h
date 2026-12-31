/* The game's HD rumble on the DualSense's voice coils (haptics.c), for player 0's controller. After mtp-24's pull request 20 to Longshot Oberon. */
#pragma once

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Asked at each poll of the controllers, from their thread. It starts what plays the rumble, when the menu's HD rumble row is on and there is a controller,
 * and stops it when the row is off (the motors have the controller a moment later). True while it plays; false: the two motors have the rumble. */
bool haptics_active(void);
/* One side's value (0 left, 1 right): strengths 0 to 1, pitches in Hz. A side that is not set for a quarter of a second fades out. */
void haptics_set(int side, float amp_low, float freq_low, float amp_high, float freq_high);

#ifdef __cplusplus
}
#endif
