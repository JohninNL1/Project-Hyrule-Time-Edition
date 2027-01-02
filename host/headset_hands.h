/* The PS VR2's Sense controllers as a pad (gpu/headset/hands.h), for player 0's (host/ps5/platform.c). */
#ifndef HOST_HEADSET_HANDS_H
#define HOST_HEADSET_HANDS_H
#include <stdint.h>
struct headset_hands {
    uint32_t buttons;              /* host/ps5/platform.h PAD_* */
    float left[2], right[2];       /* the sticks: right and up are more, 1 is all the way */
    float l2, r2;                  /* 0 to 1 */
    float accel[3], gyro[3];       /* g, and radians a second, in the pad's axes */
    int motion;                    /* (those two are a reading) */
};
/* a hand of the player's while the picture is from Link's eyes: where its grip is (gpu/headset/hands.h grip_of), in the game's world and in the player's
   room, and whether L2 is asked for (the shield raised) */
struct headset_hold { float pos[3], quat[4], room_pos[3], room_quat[4]; int guard; };
#ifdef __cplusplus
extern "C" {
#endif
/* gpu/headset/session.cpp: 1 while one of them is switched on and the headset is worn */
int hos_headset_hands(struct headset_hands *h) __attribute__((weak));
/* how strongly the game shakes the pad now, 0 to 1 */
void hos_headset_rumble(float how) __attribute__((weak));
#ifdef __cplusplus
}
#endif
#endif
