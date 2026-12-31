/* The DualSense's light bar and triggers (pad_feel.h), two rows of the menu's Controls tab, each off at first and changed at once. After Longshot Oberon 4.6.0's
   host/ps5/pad_feel.c; where the hero's action is read comes from Pulse of Time there (github.com/Balemuni/pulse-of-time, GPL-3.0).

   Light bar: the hearts left, green over yellow to red, and a slow beat on the last one. Trigger feel: R2 pulls like a string while the bow or the slingshot is
   drawn, has a click point while the hookshot is held, and a line's pull while fishing.

   The hero is read at his own update, where the game uses the same pointers; the controllers' poll sends what follows from it, and only when it changes. No
   update for a while (paused, loading, the title): R2 lets go and the light stands still.

   HOS_PS5_LIGHT, HOS_PS5_TRIGGERS = 0 or 1: the row for a run, whatever the menu says. */
#include "pad_feel.h"

#include <math.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#include "../../gpu/vk/vk_api.h"   /* (HOS_OPT_PAD_LIGHT, HOS_OPT_PAD_TRIGGERS) */
#ifdef HOS_PAD_FEEL_TEST
void hos_log(const char *fmt, ...);
int64_t hos_now_ns(void);
const void *hos_guest_range(uint64_t a, uint64_t n);
bool pad_player_ids(int player, int32_t *user, int32_t *handle);
uint32_t pad_players(void);
void pad_player_light_bar(int player, uint8_t r, uint8_t g, uint8_t b);
#else
#include "../hos.h"
#include "platform.h"
#endif

int scePadSetTriggerEffect(int32_t handle, const void *param);
int scePadResetLightBar(int32_t handle);
int rx_option(int id, int otherwise);
int hos_oot_life(int *life, int *max);   /* (host/oot_state_tap.c: quarter hearts) */

#define MS 1000000LL
#define HERO_GONE_NS (300 * MS)

enum does { DOES_NOTHING, DOES_DRAW, DOES_HOOK, DOES_FISH };

/* (written on one thread and read on the other: each is whole by itself) */
static int light_on, triggers_on, life_now, life_max, hero_does;
static int64_t hero_ns;
#define GET(v) __atomic_load_n(&(v), __ATOMIC_RELAXED)
#define SET(v, to) __atomic_store_n(&(v), (to), __ATOMIC_RELAXED)

/* ---- the hero, on the game's thread ---- */
static uint64_t
peek64(uint64_t a)
{
   const void *p = a >= 0x100000 ? hos_guest_range(a, 8) : NULL;
   uint64_t v = 0;
   if (p)
      memcpy(&v, p, 8);
   return v;
}

/* What he is doing, of what the triggers answer to: one action in each of five layers */
static enum does
hero_action(uint64_t actor)
{
   const uint64_t parts = peek64(actor + 0x270), layers = parts ? peek64(parts + 0x188) : 0;
   for (int i = 0; layers && i < 5; i++) {
      const uint64_t slot = peek64(layers + 0x1c0 + 8 * (uint64_t)i);
      const char *p = slot >= 0x100000 ? hos_guest_range(slot, 0x50) : NULL;
      if (!p)
         continue;
      int32_t what;
      memcpy(&what, p + 0x28, 4);
      if (what == 282)
         memcpy(&what, p + 0x4c, 4);
      switch (what) {
      case 59: case 181: return DOES_DRAW;
      case 5: case 6: return DOES_HOOK;
      case 52: return DOES_FISH;
      }
   }
   return DOES_NOTHING;
}

void
pad_feel_tap(uint64_t actor)
{
   const bool light = GET(light_on), triggers = GET(triggers_on);
   if (!light && !triggers)
      return;
   const int64_t now = hos_now_ns();
   static int64_t life_ns, seen_ns;
   if (now - GET(hero_ns) < 15 * MS)
      return; /* (once a step of the game) */
   SET(hero_ns, now);
   if (light && now - life_ns >= 100 * MS) {
      life_ns = now;
      int life, max;
      if (hos_oot_life(&life, &max) && max > 0 && max <= 400 && life >= 0 && life <= max)
         SET(life_max, max), SET(life_now, life);
   }
   if (triggers) {
      const enum does does = hero_action(actor);
      if (does)
         seen_ns = now;
      if (does || now - seen_ns > 150 * MS) /* (a layer reads empty for a step now and then while the game changes it) */
         SET(hero_does, does);
   }
}

/* ---- what is sent, on the controllers' thread ---- */
static void
light_step(int32_t handle, int64_t now)
{
   static int32_t lit = -1; /* the controller that has our colour */
   static uint32_t sent;
   if (!GET(light_on)) {
      if (lit >= 0 && lit == handle)
         (void)scePadResetLightBar(handle); /* (the console's own colour for the player) */
      lit = -1;
      return;
   }
   if (handle < 0) {
      lit = -1;
      return;
   }
   const int life = GET(life_now), max = GET(life_max);
   if (max <= 0)
      return; /* (no hero yet) */
   const float part = (float)life / (float)max, red = part >= 0.5f ? 2.0f * (1.0f - part) : 1.0f, green = part >= 0.5f ? 1.0f : 2.0f * part;
   float bright = 1.0f;
   if (life <= 4) { /* (once a second; as it was while the game is paused) */
      static float beat = 1.0f;
      if (now - GET(hero_ns) < 500 * MS)
         beat = 0.55f + 0.45f * sinf((float)(now % (1000 * MS)) * 6.2831853e-9f);
      bright = beat;
   }
   const uint8_t r = (uint8_t)(red * bright * 255.0f), g = (uint8_t)(green * bright * 200.0f), b = part >= 0.5f ? (uint8_t)(20.0f * bright) : 0;
   const uint32_t want = (uint32_t)r << 16 | (uint32_t)g << 8 | b;
   if (want == sent && lit == handle)
      return;
   sent = want, lit = handle;
   pad_player_light_bar(0, r, g, b);
}

/* Modes: 0 off; 1 a pull of strength data[1] from place data[0]; 2 a click between places data[0] and data[1], strength data[2] (places 0 to 9, strengths 1 to
 * 8). Mode 5, a pull that grows, was refused on a console (0x80920001: Longshot Oberon). */
struct trigger_command { uint32_t mode; uint8_t zero[4], data[48]; };
struct trigger_param { uint8_t which, zero[7]; struct trigger_command l2, r2; };
_Static_assert(sizeof(struct trigger_param) == 120, "the console's trigger effects are 120 bytes");
#define TRIGGER_R2 2

static void
trigger_step(int32_t handle, int64_t now)
{
   static int32_t on = -1; /* the controller that was told */
   static enum does sent;
   const enum does want = GET(triggers_on) && now - GET(hero_ns) < HERO_GONE_NS ? (enum does)GET(hero_does) : DOES_NOTHING;
   if (handle < 0) {
      on = -1, sent = DOES_NOTHING;
      return;
   }
   if (want == sent && (on == handle || want == DOES_NOTHING))
      return;
   struct trigger_param p = {.which = TRIGGER_R2};
   switch (want) {
   case DOES_DRAW: p.r2.mode = 1, p.r2.data[0] = 2, p.r2.data[1] = 6; break;
   case DOES_HOOK: p.r2.mode = 2, p.r2.data[0] = 3, p.r2.data[1] = 6, p.r2.data[2] = 7; break;
   case DOES_FISH: p.r2.mode = 1, p.r2.data[0] = 2, p.r2.data[1] = 4; break;
   case DOES_NOTHING: break;
   }
   const int rc = scePadSetTriggerEffect(handle, &p);
   static int said;
   if (rc < 0 && said < 3)
      said++, hos_log("pad: the trigger effect %d was refused (0x%08x)", (int)want, (unsigned)rc);
   sent = want, on = handle;
}

static bool
row(int id, const char *env, int *kept) /* (kept: -2 not read yet, -1 no switch) */
{
   if (*kept == -2) {
      const char *e = getenv(env);
      *kept = e && *e ? atoi(e) != 0 : -1;
   }
   return *kept >= 0 ? *kept : rx_option(id, 0) != 0;
}

void
pad_feel_poll(void)
{
   static int env[2] = {-2, -2};
   static int64_t look;
   static bool used; /* (never on: nothing at all is asked of the controller) */
   const int64_t now = hos_now_ns();
   if (now >= look) {
      look = now + 100 * MS;
      SET(light_on, row(HOS_OPT_PAD_LIGHT, "HOS_PS5_LIGHT", &env[0]));
      SET(triggers_on, row(HOS_OPT_PAD_TRIGGERS, "HOS_PS5_TRIGGERS", &env[1]));
      used |= light_on || triggers_on;
   }
   if (!used)
      return;
   int32_t user, handle;
   if (!(pad_players() & 1) || !pad_player_ids(0, &user, &handle))
      handle = -1; /* (one that is gone keeps its handle: told again when it is back) */
   light_step(handle, now);
   trigger_step(handle, now);
}
