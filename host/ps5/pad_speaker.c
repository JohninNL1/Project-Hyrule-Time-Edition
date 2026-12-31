/* The controller speaker's port (pad_speaker.h): what the mixer hands over, mono at 48 kHz, through the console's audio port for the controller's speaker (type
   4), which takes it there by cable or Bluetooth. After chulinx's port for Longshot Oberon (its branch feat/ps5-dualsense-speaker; docs/credits.md),
   itself after upstream Longshot's controller speaker.

   By the menu's Controller speaker and Controller speaker volume rows, at once. Off: no thread, no port, no archive read. Without a controller, with the port
   refused or failing, pad_speaker_active says no and the mixer leaves every sound on the TV; the port is tried again every 3 s.

   HOS_PAD_SPEAKER=0, 1 or 2: the row for a run, whatever the menu says. */
#include "pad_speaker.h"

#include <math.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "../../gpu/vk/vk_api.h"   /* (HOS_OPT_PAD_SPEAKER) */
#ifdef HOS_PAD_SPEAKER_TEST
bool pad_player_ids(int player, int32_t *user, int32_t *handle);
uint32_t pad_players(void);
#else
#include "platform.h"
#endif

void hos_log(const char *fmt, ...);
int rx_option(int id, int otherwise);
int sceAudioOutInit(void);
int32_t sceAudioOutOpen(int32_t user, int32_t type, int32_t index, uint32_t grain, uint32_t rate, uint32_t format);
int sceAudioOutOutput(int32_t port, const void *samples);
int sceAudioOutClose(int32_t port);
int sceAudioOutSetMixLevelPadSpk(int32_t port, uint32_t level);
int sceKernelUsleep(uint32_t microseconds);

#define PORT_PAD_SPEAKER 4
#define FORMAT_S16_MONO 0
#define RATE 48000
#define GRAIN 256
#define RING 16384u   /* samples (341 ms), a power of two */
#define PRIME 1024u   /* what is waited for before it plays (21 ms) */
#define LATE 4800u    /* more than this waits (100 ms; the mixer handed over what it missed at once): the older part is left out */
#define MS 1000000LL
#ifndef PAD_SPEAKER_RETRY_NS
#define PAD_SPEAKER_RETRY_NS (3000 * MS)
#endif

static int16_t ring[RING];
static uint32_t ring_w, ring_r;   /* (the mixer writes, the thread reads) */
static int port_open, thread_state, percent = 100;
#define GET(v) __atomic_load_n(&(v), __ATOMIC_ACQUIRE)
#define SET(v, to) __atomic_store_n(&(v), (to), __ATOMIC_RELEASE)

static int64_t
now_ns(void)
{
   struct timespec t;
   clock_gettime(CLOCK_MONOTONIC, &t);
   return (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec;
}

static int forced = -1;
static void
read_env(void)
{
   const char *e = getenv("HOS_PAD_SPEAKER");
   if (e && *e)
      forced = atoi(e) < 0 ? 0 : atoi(e) > 2 ? 2 : atoi(e);
}

int
pad_speaker_row(void)
{
   static pthread_once_t once = PTHREAD_ONCE_INIT;
   pthread_once(&once, read_env);
   return forced >= 0 ? forced : rx_option(HOS_OPT_PAD_SPEAKER, 0);
}

/* A high pass at 250 Hz (the small speaker only suffers from what is below), then a gain that gives way to a peak over 0.89 and comes back over about 100 ms.
 * The mixer's thread alone */
static float
shape(float x)
{
   static struct { bool ready; float b0, b1, a1, a2, x1, x2, y1, y2, peak, gain, fall; } s;
   if (!s.ready) {
      const double w = 2.0 * 3.14159265358979323846 * 250.0 / RATE, c = cos(w), alpha = sin(w) / 1.4142135623730951, a0 = 1.0 + alpha;
      s.b0 = (float)((1.0 + c) / 2.0 / a0), s.b1 = (float)(-(1.0 + c) / a0);
      s.a1 = (float)(-2.0 * c / a0), s.a2 = (float)((1.0 - alpha) / a0);
      s.gain = 1.0f, s.fall = (float)exp(-1.0 / (0.1 * RATE)), s.ready = true;
   }
   float y = s.b0 * (x + s.x2) + s.b1 * s.x1 - s.a1 * s.y1 - s.a2 * s.y2;
   if (!isfinite(y))
      y = 0.0f;
   s.x2 = s.x1, s.x1 = x, s.y2 = s.y1, s.y1 = y;
   const float a = fabsf(y);
   s.peak = a > s.peak ? a : s.peak * s.fall;
   const float want = s.peak > 0.89f ? 0.89f / s.peak : 1.0f;
   s.gain = want < s.gain ? want : s.gain + (want - s.gain) * 0.02f;
   const float out = y * s.gain;
   return out > 1.0f ? 1.0f : out < -1.0f ? -1.0f : out;
}

void
pad_speaker_write(const float *mono, int frames)
{
   if (!GET(port_open))
      return;
   const float v = (float)GET(percent) / 100.0f, scale = v <= 1.0f ? v : 1.0f + (v - 1.0f) * 3.0f; /* (over 100: up to four times, into the limiter) */
   uint32_t w = __atomic_load_n(&ring_w, __ATOMIC_RELAXED);
   const uint32_t r = GET(ring_r);
   for (int i = 0; i < frames && w - r < RING; i++, w++) { /* (full, the port stands still: what is new is left out) */
      const float a = mono[i] * scale;
      ring[w % RING] = (int16_t)(shape(a == a ? a : 0.0f) * 32767.0f);
   }
   SET(ring_w, w);
}

static int32_t
open_port(void)
{
   int32_t user, handle;
   if (!pad_player_ids(0, &user, &handle))
      return -1; /* (no controller yet: asked again) */
   (void)sceAudioOutInit();
   int32_t port = sceAudioOutOpen(user, PORT_PAD_SPEAKER, 0, GRAIN, RATE, FORMAT_S16_MONO);
   if (port < 0)
      port = sceAudioOutOpen(0xff, PORT_PAD_SPEAKER, 0, GRAIN, RATE, FORMAT_S16_MONO);
   static bool said;
   if (port >= 0)
      hos_log("pad speaker: open (port %d, mix level 0x%x)", (int)port, (unsigned)sceAudioOutSetMixLevelPadSpk(port, 32768));
   else if (!said)
      hos_log("pad speaker: the port was refused (0x%08x): the TV plays everything, tried again every 3 s", (unsigned)port);
   said = port < 0;
   return port;
}

static void *
speaker_main(void *unused)
{
   (void)unused;
   int16_t grain[GRAIN];
   int32_t port = -1;
   bool primed = false, on = false, pad = false;
   int64_t look = 0, again = 0;
   for (;;) {
      const int64_t now = now_ns();
      if (now >= look) {
         look = now + 200 * MS;
         int32_t user, handle;
         on = pad_speaker_row() != 0, pad = (pad_players() & 1) != 0 && pad_player_ids(0, &user, &handle);   /* (one that is gone keeps its handle) */
         const int v = rx_option(HOS_OPT_PAD_SPEAKER_VOLUME, 100);
         SET(percent, v < 0 ? 0 : v > 200 ? 200 : v);
      }
      if (port >= 0 && (!on || !pad)) {
         SET(port_open, 0);
         (void)sceAudioOutOutput(port, NULL); /* (what is queued is played) */
         (void)sceAudioOutClose(port);
         port = -1;
         hos_log("pad speaker: closed (%s)", on ? "no controller" : "the menu");
      }
      if (port < 0) {
         if (!on || !pad || now < again) {
            sceKernelUsleep(50000);
            continue;
         }
         if ((port = open_port()) < 0) {
            again = now + PAD_SPEAKER_RETRY_NS;
            continue;
         }
         SET(ring_r, GET(ring_w)); /* (nothing from before) */
         primed = false;
         pad_sounds_load();
         SET(port_open, 1);
      }
      const uint32_t r = __atomic_load_n(&ring_r, __ATOMIC_RELAXED), fill = GET(ring_w) - r, skip = fill > LATE ? fill - 2 * PRIME : 0;
      if (!primed && fill < PRIME) {
         sceKernelUsleep(5000);
         continue;
      }
      primed = fill >= GRAIN; /* (run dry: silence, and the start's wait again) */
      if (primed) {
         for (uint32_t i = 0; i < GRAIN; i++) { /* (from the old place over to the new one within this grain: no click) */
            const int32_t from = ring[(r + i) % RING], to = ring[(r + skip + i) % RING];
            grain[i] = (int16_t)(from + (to - from) * (int32_t)i / (int32_t)GRAIN);
         }
         SET(ring_r, r + skip + GRAIN);
      } else
         memset(grain, 0, sizeof grain);
      const int rc = sceAudioOutOutput(port, grain); /* (waits until the port takes it) */
      if (rc < 0) {
         SET(port_open, 0);
         (void)sceAudioOutClose(port);
         port = -1, again = now + PAD_SPEAKER_RETRY_NS;
         hos_log("pad speaker: the port failed (0x%08x): the TV plays everything until it opens again", (unsigned)rc);
      }
   }
   return NULL;
}

int
pad_speaker_active(void)
{
   if (!GET(thread_state)) { /* (never on yet: the row is asked now and then; the mixer's thread and the game's come here) */
      static int ask;
      if (__atomic_fetch_add(&ask, 1, __ATOMIC_RELAXED) % 40 || !pad_speaker_row())
         return 0;
      int none = 0;
      if (__atomic_compare_exchange_n(&thread_state, &none, 1, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
         pthread_t t;
         if (pthread_create(&t, NULL, speaker_main, NULL) == 0)
            pthread_detach(t);
      }
   }
   const uint32_t r = GET(ring_r); /* (before ring_w, which is never behind it) */
   return GET(port_open) && GET(ring_w) - r < RING - 2 * GRAIN; /* (full: the port hangs, and the TV has every sound until it goes on) */
}
