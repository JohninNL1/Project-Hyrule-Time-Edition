/* The PS VR2 (gpu/headset/session.cpp), as the game's side asks for it. Only the PS5's program has it, and only while somebody wears it. */
#ifndef HOST_HEADSET_HOOKS_H
#define HOST_HEADSET_HOOKS_H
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
/* What Link does, for the player's hands: the game's word for his state, and what he has drawn (host/oot_gear.h). And whether the player put that away: once */
#define HEADSET_NOTES 0x80000000u   /* (with what he has drawn: the ocarina waits for its notes) */
extern void hos_headset_doing(uint32_t state, uint32_t drawn) __attribute__((weak));
extern int hos_headset_put_away(void) __attribute__((weak));
static inline void headset_doing(uint32_t state, uint32_t drawn) { if (hos_headset_doing) hos_headset_doing(state, drawn); }
static inline int headset_put_away(void) { return hos_headset_put_away && hos_headset_put_away(); }
static inline void headset_link(const float place[3], int child, int aims) { if (hos_headset_link) hos_headset_link(place, child, aims); }
#else
static inline int headset_world(const float eye[3], const float at[3], float view[12]) { (void)eye, (void)at, (void)view; return 0; }
static inline float headset_lens(float *angle) { (void)angle; return 0.0f; }
static inline int headset_first(void) { return 0; }
#define HEADSET_NOTES 0u
static inline void headset_doing(uint32_t state, uint32_t drawn) { (void)state, (void)drawn; }
static inline int headset_put_away(void) { return 0; }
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
