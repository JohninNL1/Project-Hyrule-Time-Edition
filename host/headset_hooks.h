/* The PS VR2 (gpu/headset/session.cpp), as the game's side asks for it. Only the PS5's program has it, and only while somebody wears it. */
#ifndef HOST_HEADSET_HOOKS_H
#define HOST_HEADSET_HOOKS_H
#include "headset_hands.h"
#ifdef __PROSPERO__
/* The view for the player's head, of the game's own camera (its place, and where it looks): 1, and 12 floats row by row; 0: the game's own */
extern int hos_headset_world(const float eye[3], const float at[3], float view[12]) __attribute__((weak));
/* How much wider than high the lens is, and its angle from top to bottom; 0: the game's own */
extern float hos_headset_lens(float *angle) __attribute__((weak));
/* First person: whether Link's place is wanted, and that: his feet, whether he is a child, whether he aims */
extern int hos_headset_first(void) __attribute__((weak));
extern void hos_headset_link(const float place[3], int child, int aims) __attribute__((weak));
static inline int headset_world(const float eye[3], const float at[3], float view[12]) { return hos_headset_world && hos_headset_world(eye, at, view); }
static inline float headset_lens(float *angle) { return hos_headset_lens ? hos_headset_lens(angle) : 0.0f; }
/* How many pictures a second the game is to make for it (40 or 60), 0: as for the TV */
extern int hos_headset_fps(void) __attribute__((weak));
static inline int headset_fps(void) { return hos_headset_fps ? hos_headset_fps() : 0; }
static inline int headset_first(void) { return hos_headset_first && hos_headset_first(); }
/* whether the picture is drawn from Link's own eyes at this moment */
extern int hos_headset_eyes(void) __attribute__((weak));
static inline int headset_eyes(void) { return hos_headset_eyes && hos_headset_eyes(); }
/* The player's hand (0 the left one, 1 the right one) while the picture is from Link's eyes: 1, and where it is */
extern int hos_headset_hold(int side, struct headset_hold *hold) __attribute__((weak));
static inline int headset_hold(int side, struct headset_hold *hold) { return hos_headset_hold && hos_headset_hold(side, hold); }
/* whether his gear is taken and put back with the hands now: a Sense controller is switched on, and gestures are */
extern int hos_headset_gestures(void) __attribute__((weak));
static inline int headset_gestures(void) { return hos_headset_gestures && hos_headset_gestures(); }
/* What the player aims at then, from where and which way: 2 from the hand, 1 from the eyes */
extern int hos_headset_aim(float from[3], float way[3]) __attribute__((weak));
static inline int headset_aim(float from[3], float way[3]) { return hos_headset_aim && hos_headset_aim(from, way); }
/* a short knock in that hand */
extern void hos_headset_buzz(int side) __attribute__((weak));
static inline void headset_buzz(int side) { if (hos_headset_buzz) hos_headset_buzz(side); }
/* What Link does, for the player's hands: the game's word for his state, and what he has drawn (host/oot_gear.h). And what the player's hands want with that: once */
#define HEADSET_NOTES 0x80000000u   /* (with what he has drawn: the ocarina waits for its notes) */
extern void hos_headset_doing(uint32_t state, uint32_t drawn) __attribute__((weak));
#define HEADSET_TAKE_SWORD 1u
#define HEADSET_STOW_SWORD 2u
#define HEADSET_TAKE_SHIELD 4u
#define HEADSET_STOW_SHIELD 8u
#define HEADSET_STOW_THING 16u   /* (what is in his hands otherwise: a slingshot, a stick) */
#define HEADSET_STOW_ALL 32u
extern uint32_t hos_headset_gear(void) __attribute__((weak));
static inline void headset_doing(uint32_t state, uint32_t drawn) { if (hos_headset_doing) hos_headset_doing(state, drawn); }
static inline uint32_t headset_gear(void) { return hos_headset_gear ? hos_headset_gear() : 0; }
static inline void headset_link(const float place[3], int child, int aims) { if (hos_headset_link) hos_headset_link(place, child, aims); }
#else
static inline int headset_world(const float eye[3], const float at[3], float view[12]) { (void)eye, (void)at, (void)view; return 0; }
static inline float headset_lens(float *angle) { (void)angle; return 0.0f; }
static inline int headset_first(void) { return 0; }
static inline int headset_eyes(void) { return 0; }
static inline int headset_hold(int side, struct headset_hold *hold) { (void)side, (void)hold; return 0; }
static inline int headset_gestures(void) { return 0; }
static inline int headset_aim(float from[3], float way[3]) { (void)from, (void)way; return 0; }
static inline void headset_buzz(int side) { (void)side; }
#define HEADSET_NOTES 0u
static inline void headset_doing(uint32_t state, uint32_t drawn) { (void)state, (void)drawn; }
static inline uint32_t headset_gear(void) { return 0; }
static inline int headset_fps(void) { return 0; }
static inline void headset_link(const float place[3], int child, int aims) { (void)place, (void)child, (void)aims; }
#endif
/* the picture's shape: the headset's, or the one it has without */
static inline float headset_shape(float without) {
    float angle;
    const float shape = headset_lens(&angle);
    return shape > 0.0f ? shape : without;
}
#endif
