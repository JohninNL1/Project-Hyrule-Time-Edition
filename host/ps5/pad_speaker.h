/* The controller speaker on the PS5: some of the game's sounds from the DualSense itself (pad_speaker.c the port, pad_sounds.c which sounds, host/nn_audio.c the
   mix). Elsewhere there is none: the mixer's questions are answered no here. */
#pragma once

#include <stdint.h>

enum { PAD_SPEAKER_OFF, PAD_SPEAKER_ONLY, PAD_SPEAKER_BOTH };   /* a sound: the TV alone, the controller alone, both */

#if defined(__PROSPERO__) || defined(HOS_PAD_SPEAKER_TEST)
int pad_speaker_row(void);                               /* the menu's Controller speaker: 0 off, 1 on, 2 on and the TV plays all of them too */
int pad_speaker_active(void);                            /* asked by the mixer each frame: the controller plays now */
int pad_speaker_route(uint64_t data);                    /* the kind of the sound whose samples start at this guest address: 0 none that is wanted, -1 not known */
int pad_speaker_mode(int route);                         /* where that kind is heard now */
void pad_speaker_write(const float *mono, int frames);   /* the mixer's thread: 48 kHz, -1 to 1 */
void pad_sounds_load(void);                              /* (pad_speaker.c: the list of sounds, read once in a thread of its own) */
#else
static inline int pad_speaker_active(void) { return 0; }
static inline int pad_speaker_route(uint64_t data) { (void)data; return -1; }
static inline int pad_speaker_mode(int route) { (void)route; return PAD_SPEAKER_OFF; }
static inline void pad_speaker_write(const float *mono, int frames) { (void)mono, (void)frames; }
#endif
