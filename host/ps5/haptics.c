/* The game's HD rumble on the DualSense's voice coils (haptics.h). After mtp-24's pull request 20 to Longshot Oberon, tried there on an original PS5; that
   nothing is sent while nothing rumbles is from Longshot Oberon 4.6.0's own version of it.

   A PS5 title drives the two voice coils as sound: an audio port of type 10 (the controller's vibration) opened for the controller's user, 16-bit stereo at
   48 kHz, one channel a side, with the controller in vibration mode 1 (fine). Mode 2, the two motors', is what platform.c sets when it opens one.

   The game's value is two tones a side, each with a strength and a pitch, which is just what a coil can play: a side's samples are the sum of the two sines.
   Their phases go on from one grain (256 frames, 5.3 ms) to the next and the strengths move over a grain, so that a change does not click, and tanh rounds off
   what is too loud. The strengths come here through the curve for the game's small ones and the menu's Rumble strength (host/pad_sdl.c). sceAudioOutOutput waits
   until the port takes the next grain, which paces the thread.

   After a failure the controller is back in mode 2 and haptics_active says no: the motors have the rumble. When it had played before (the controller dropped
   out, say) it is started again every HAPTICS_RETRY_NS. A console that refused it from the first is not asked again, until the row is turned off and on.

   HOS_PS5_HAPTICS=0 or 1: the row for a run, whatever the menu says (HOS_HD_RUMBLE=0 is off too). HOS_PS5_HAPTICS_GAIN=0.5 to 4 (2): how hard the coils are
   driven. */
#include "haptics.h"

#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "../../gpu/vk/vk_api.h"   /* (HOS_OPT_PAD_HD_RUMBLE) */
#include "platform.h"

int sceAudioOutInit(void);
int32_t sceAudioOutOpen(int32_t user, int32_t type, int32_t index, uint32_t grain, uint32_t rate, uint32_t param);
int sceAudioOutOutput(int32_t port, const void *samples);
int sceAudioOutClose(int32_t port);
int scePadSetVibrationMode(int32_t handle, int32_t mode);
int scePadSetVibration(int32_t handle, const void *vibration);
int sceKernelUsleep(uint32_t microseconds);
int rx_option(int id, int otherwise);

#define PORT_VIBRATION 10
#define S16_STEREO 1
#define RATE 48000
#define GRAIN 256
#define MODE_FINE 1
#define MODE_MOTORS 2
#define ALREADY_INITIALISED ((int)0x8026000e)
#define TURN 6.28318530718f
#define STALE_NS 250000000LL
#define MODE_AGAIN_NS 2000000000LL /* (a controller that comes back is in mode 2) */
#define MOST_ERRORS 50             /* grains refused in a row before it gives up */
#define MOST_FUTILE 3
#ifndef HAPTICS_RETRY_NS
#define HAPTICS_RETRY_NS 5000000000LL
#endif
#ifndef HAPTICS_REST_NS
#define HAPTICS_REST_NS 2000000000LL /* silence is sent for this long, then nothing: the controller's radio rests */
#endif

struct side {
   float amp[2], freq[2];
   long long at; /* when it was set, 0 never */
};

static pthread_mutex_t value_lock = PTHREAD_MUTEX_INITIALIZER;
static struct side values[2];

/* The poll's thread alone uses these; the feeder has its own copies and says through `ended` that it gave up. */
static enum { IDLE, PLAYING, STOPPING, FAILED } state;
static pthread_t thread;
static int32_t port = -1;
static long long retry_at; /* when a failed one is started again, 0: not */
static bool said_failed;
static bool ever;     /* it has played in this run: the console has such a port */
static int futile;    /* starts in a row that played nothing */
static float gain = 2.0f;

static atomic_bool stopping, ended, played;
static atomic_int last_error;

static long long
now_ns(void)
{
   struct timespec t;
   clock_gettime(CLOCK_MONOTONIC, &t);
   return (long long)t.tv_sec * 1000000000LL + t.tv_nsec;
}

/* (not a number: the lowest) */
static float
within(float v, float low, float high)
{
   return !(v > low) ? low : v > high ? high : v;
}

static void
set_mode(int mode)
{
   int32_t user, handle;
   if (pad_player_ids(0, &user, &handle))
      (void)scePadSetVibrationMode(handle, mode);
}

static void *
feeder(void *unused)
{
   (void)unused;
   static int16_t grain[GRAIN * 2] __attribute__((aligned(64)));
   float amp[2][2] = {{0}}, phase[2][2] = {{0}};
   long long mode_at = now_ns(), loud_at = mode_at;
   int errors = 0;
   bool here = true;
   while (!atomic_load(&stopping)) {
      struct side want[2];
      pthread_mutex_lock(&value_lock);
      memcpy(want, values, sizeof want);
      pthread_mutex_unlock(&value_lock);
      const long long now = now_ns();
      const bool was_here = here;
      here = (pad_players() & 1) != 0;
      if ((here && !was_here) || now - mode_at > MODE_AGAIN_NS)
         set_mode(MODE_FINE), mode_at = now;
      float strongest = 0.0f;
      for (int s = 0; s < 2; s++) {
         const bool live = want[s].at != 0 && now - want[s].at <= STALE_NS;
         float to[2], step[2];
         for (int t = 0; t < 2; t++) {
            to[t] = live ? within(want[s].amp[t], 0.0f, 1.0f) : 0.0f;
            step[t] = TURN * within(want[s].freq[t], 20.0f, 1300.0f) / RATE;
            strongest += to[t] + amp[s][t];
         }
         for (int i = 0; i < GRAIN; i++) {
            const float part = (float)(i + 1) / GRAIN;
            float v = 0.0f;
            for (int t = 0; t < 2; t++) {
               v += (amp[s][t] + (to[t] - amp[s][t]) * part) * sinf(phase[s][t]);
               phase[s][t] += step[t];
               if (phase[s][t] >= TURN)
                  phase[s][t] -= TURN;
            }
            grain[2 * i + s] = (int16_t)(tanhf(gain * v) * 32767.0f);
         }
         amp[s][0] = to[0], amp[s][1] = to[1];
      }
      if (strongest > 0.0f)
         loud_at = now;
      else if (now - loud_at > HAPTICS_REST_NS) {
         sceKernelUsleep(4000);
         continue;
      }
      const int rc = sceAudioOutOutput(port, grain);
      if (rc >= 0) {
         errors = 0;
         atomic_store(&played, true);
         continue;
      }
      if (++errors >= MOST_ERRORS) {
         atomic_store(&last_error, rc);
         atomic_store(&ended, true);
         return NULL;
      }
      sceKernelUsleep(5000);
   }
   (void)sceAudioOutOutput(port, NULL); /* (what is still queued is played) */
   atomic_store(&ended, true);
   return NULL;
}

/* The row, or the switch of a run over it */
static bool
wanted(void)
{
   static int forced = -2;
   if (forced == -2) {
      const char *own = getenv("HOS_PS5_HAPTICS"), *all = getenv("HOS_HD_RUMBLE"), *g = getenv("HOS_PS5_HAPTICS_GAIN");
      forced = own && *own ? atoi(own) != 0 : all && !strcmp(all, "0") ? 0 : -1;
      if (g && *g)
         gain = within(strtof(g, NULL), 0.5f, 4.0f);
   }
   return forced >= 0 ? forced : rx_option(HOS_OPT_PAD_HD_RUMBLE, 1) != 0;
}

static void
let_go(void)
{
   if (port >= 0)
      (void)sceAudioOutClose(port);
   port = -1;
   set_mode(MODE_MOTORS);
}

static void
failed(const char *why, int code)
{
   let_go();
   state = FAILED;
   retry_at = ever && futile < MOST_FUTILE ? now_ns() + HAPTICS_RETRY_NS : 0;
   if (!said_failed)
      say("haptics: %s (0x%08x): the two motors have the rumble%s", why, (unsigned)code, retry_at ? ", until it can start again" : "");
   said_failed = true;
}

static void
start(void)
{
   int32_t user, handle;
   if (!(pad_players() & 1) || !pad_player_ids(0, &user, &handle))
      return; /* (no controller: the next poll asks again) */
   const int init = sceAudioOutInit();
   if (init < 0 && init != ALREADY_INITIALISED)
      say("haptics: sceAudioOutInit 0x%08x", (unsigned)init);
   port = sceAudioOutOpen(user, PORT_VIBRATION, 0, GRAIN, RATE, S16_STEREO);
   if (port < 0) {
      failed("the vibration port was refused", port);
      return;
   }
   static const uint8_t still[2];
   (void)scePadSetVibration(handle, still); /* (the motors do not go on with their last strength) */
   const int rc = scePadSetVibrationMode(handle, MODE_FINE);
   if (rc != 0) {
      failed("the fine vibration mode was refused", rc);
      return;
   }
   atomic_store(&stopping, false);
   atomic_store(&ended, false);
   atomic_store(&played, false);
   if (pthread_create(&thread, NULL, feeder, NULL) != 0) {
      failed("no thread", 0);
      return;
   }
   state = PLAYING;
   if (!said_failed)
      say("haptics: the game's HD rumble plays on the DualSense's voice coils (port %d, gain %.1f)", (int)port, (double)gain);
}

bool
haptics_active(void)
{
   const bool want = wanted();
   if (state == PLAYING && !want) {
      atomic_store(&stopping, true); /* (its thread may still wait in the port: the controllers' poll does not wait with it) */
      state = STOPPING;
   }
   if ((state == PLAYING || state == STOPPING) && atomic_load(&ended)) {
      pthread_join(thread, NULL);
      if (atomic_load(&played))
         ever = true, futile = 0;
      else if (state == PLAYING)
         futile++;
      if (state == PLAYING)
         failed("the port takes no more", atomic_load(&last_error));
      else
         let_go(), state = IDLE;
   }
   if (!want) {
      if (state == FAILED)
         state = IDLE;
      said_failed = false, futile = 0;
      return false;
   }
   if (state == IDLE || (state == FAILED && retry_at && now_ns() >= retry_at))
      start();
   return state == PLAYING;
}

void
haptics_set(int side, float amp_low, float freq_low, float amp_high, float freq_high)
{
   if (side < 0 || side > 1)
      return;
   pthread_mutex_lock(&value_lock);
   values[side] = (struct side){{amp_low, amp_high}, {freq_low, freq_high}, now_ns()};
   pthread_mutex_unlock(&value_lock);
}
