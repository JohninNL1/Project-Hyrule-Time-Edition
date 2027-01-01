/*
 * PS5 Vulkan Template - the console: klog, the splash, the pad, sound, time, the exit.
 *
 * Copyright (C) 2026 Mihawk
 *
 * This code is licensed under the MIT license (MIT) (http://opensource.org/licenses/MIT)
 *
 * Every console call here is one PS5_vkQuake, PS5_RetroArch or PS5_Vulkan's
 * smoke test runs with; no SDK header declares them.
 */
#include "platform.h"
#include "file_permissions.h"
#include "../headset_hands.h"

#include <ps5platform/klog.h>

#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <time.h>
#include <unistd.h>

int sceSystemServiceHideSplashScreen(void);
int sceSystemServiceLoadExec(const char *path, const char *const *argv);
void hos_ps5_klog_terminal(const char *fmt, ...);
int sceUserServiceInitialize(const void *params);
int sceUserServiceGetInitialUser(int32_t *user_id);
/* The signed-in users, at most four; unused entries are -1. */
struct user_list {
   int32_t user_id[4];
};
int sceUserServiceGetLoginUserIdList(struct user_list *list);
int scePadInit(void);
int scePadOpen(int32_t user_id, int32_t port_type, int32_t index, const void *params);
int scePadGetHandle(int32_t user_id, int32_t port_type, int32_t index);
int scePadRead(int32_t handle, void *samples, int32_t capacity);
int scePadClose(int32_t handle);
int scePadSetVibrationMode(int32_t handle, int32_t mode);
int scePadSetVibration(int32_t handle, const void *vibration);
int scePadSetLightBar(int32_t handle, const void *color);
int scePadSetMotionSensorState(int32_t handle, bool enabled);
int scePadSetTiltCorrectionState(int32_t handle, bool enabled);
int scePadSetAngularVelocityDeadbandState(int32_t handle, bool enabled);
int scePadResetOrientation(int32_t handle);
int sceAudioOutInit(void);
int sceAudioOutOpen(int32_t user, int32_t type, int32_t index, uint32_t grain, uint32_t rate,
                    uint32_t format);
int sceAudioOutOutput(int32_t port, const void *samples);
int sceAudioOutClose(int32_t port);
int sceKernelUsleep(uint32_t microseconds);

void
platform_init(const char *title_name)
{
   hos_ps5_permissions_init();
   static char prefix[64];
   snprintf(prefix, sizeof(prefix), "[%s] ", title_name);
   const int captured = ps5_klog_capture_stderr(prefix);
   say("starts (standard error to klog: %s)", captured == 0 ? "yes" : "no");
   /* The shell's splash covers the title's frames until it is dismissed. */
   say("splash dismissed: %d", sceSystemServiceHideSplashScreen());
}

/* What HOS_LOG_FILE's thread reads from, and writes to: the file, and where the log went before */
static int log_file_ends[3];
static void *
log_file_main(void *unused)
{
   static char text[1 << 16];
   bool said = false;
   (void)unused;
   for (;;) {
      const ssize_t n = read(log_file_ends[0], text, sizeof text);
      if (n < 0 && errno == EINTR)
         continue;
      if (n <= 0)
         return NULL;
      for (int to = 1; to < 3; to++) {
         ssize_t at = 0, wrote;
         while (at < n && (wrote = write(log_file_ends[to], text + at, (size_t)(n - at))) > 0)
            at += wrote;
         if (to == 2 && at < n) {
            static const char note[] = "log: the console took no more of it: some lines are only here\n";
            if (!said && write(log_file_ends[1], note, sizeof note - 1) > 0)
               said = true;
         }
      }
   }
}

/* HOS_LOG_FILE=<path>: the log into that file as well, for an automatic run: the console's log has room for one listener. A thread of its own
   writes it, for a write to a file can take the console 60 ms and every thread of the game logs. The stream is changed, not descriptor 2: the
   console refuses a title's dup2. The console's part never makes the game wait here (O_NONBLOCK) */
void
platform_log_file(void)
{
   const char *path = getenv("HOS_LOG_FILE");
   if (!path || !*path)
      return;
   int ends[2] = {-1, -1};
   const int file = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0666), before = fileno(stderr);
   FILE *stream = NULL;
   pthread_t thread;
   if (file >= 0 && before >= 0 && pipe(ends) == 0 && (stream = fdopen(ends[1], "w"))) {
      fflush(stderr);
      setvbuf(stream, NULL, _IOLBF, 0);
      log_file_ends[0] = ends[0], log_file_ends[1] = file, log_file_ends[2] = before;
      if (pthread_create(&thread, NULL, log_file_main, NULL) == 0) {
         pthread_detach(thread);
         fcntl(before, F_SETFL, fcntl(before, F_GETFL) | O_NONBLOCK);
         stderr = stream;
         say("log: in %s too", path);
         return;
      }
   }
   if (stream)
      fclose(stream), ends[1] = -1;
   const int left[] = {file, ends[0], ends[1]};
   for (int i = 0; i < 3; i++)
      if (left[i] >= 0)
         close(left[i]);
   say("log: %s cannot be written", path);
}

void
say(const char *format, ...)
{
   va_list args;
   va_start(args, format);
   vfprintf(stderr, format, args);
   va_end(args);
   fputc('\n', stderr);
   fflush(stderr);
}

double
now_seconds(void)
{
   struct timespec t;
   clock_gettime(CLOCK_MONOTONIC, &t);
   return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

/* The title ends by asking the shell to close it. exit() and returning from
 * _start both kill it, and the console then reports a crash over a run that
 * worked. The CRT calls this after main returns; the shell closes the title
 * asynchronously, so it must wait and never return. */
void
catchReturnFromMain(int status)
{
   hos_ps5_klog_terminal("[ps5] main returned status %d: asking the shell to close the title", status);
   fflush(NULL);
   (void)sceSystemServiceLoadExec("exit", NULL);
   for (;;)
      sceKernelUsleep(100000);
}

/* ----------------------------------------------------------------- the pad */

/* One sample as the console writes it: 120 bytes, the layout PS5_vkQuake and
 * ProsperoLight read. */
struct pad_sample {
   uint32_t buttons;
   uint8_t left_x, left_y, right_x, right_y, l2, r2;
   uint8_t padding[2];
   float orientation[4]; /* x, y, z, w: the pad's own fusion, unused (host/hos_motion.h fuses the two below) */
   float accel[3];       /* G, once scePadSetMotionSensorState has turned the sensors on */
   float gyro[3];        /* rad/s */
   uint8_t touch[24];
   int32_t connected;
   uint64_t timestamp_us;
   uint8_t extension[16];
   uint8_t connected_count;
   uint8_t remaining[15];
};
_Static_assert(sizeof(struct pad_sample) == 120, "the console's pad samples are 120 bytes");
_Static_assert(offsetof(struct pad_sample, connected) == 0x4c, "connection state sits at 0x4c");
_Static_assert(offsetof(struct pad_sample, timestamp_us) == 0x50, "the timestamp sits at 0x50");
_Static_assert(offsetof(struct pad_sample, accel) == 0x1c && offsetof(struct pad_sample, gyro) == 0x28,
               "the motion sensors sit at 0x1c and 0x28 (SavageWind's runtime/ps5/input.c, EdGlantine's ps5_pad.hpp)");

/* The two-motor rumble, as PS5_vkQuake and ProsperoLight drive it (the other
 * mode is the DualSense's haptics). */
#define PAD_VIBRATION_COMPATIBLE 2

/* A player: a signed-in user's controller, PS5_ProsperoEden's way. The console
 * pairs each controller with a user, and scePadOpen opens a user's. Player 0 is
 * the user who started the title and stays theirs; about once a second
 * pad_poll reads the signed-in users again, a new user's controller takes the
 * first free player, and a player is let go when their user signs out. */
struct pad_player_state {
   int32_t user;
   int32_t handle;
   bool connected;
   struct pad_sample last;
   struct pad_reading taken[64];
   int taken_count;
   int32_t motion_handle; /* the handle pad_motion turned the sensors on for, -1 none */
   double motion_read_at; /* monotonic receipt time of the last advancing, title-owned sample */
   uint64_t motion_timestamp; /* kept even when motion_read_at is invalidated */
   bool motion_seen;
   /* (gpu/headset) player 0: the controller alone, before the Sense controllers are added to it; whether they were; and whether they
    * were used last, so the motion is theirs */
   struct pad_sample own;
   bool own_connected, hands, hands_used, hands_motion;
   float hands_accel[3], hands_gyro[3];
};

static struct pad_player_state pad_states[PAD_PLAYERS];
static bool pad_service;
static double pad_next_scan;
/* A user whose controller would not open, said once rather than every scan. */
static int32_t pad_unopened = -1;
#define PAD_SCAN_SECONDS 1.0

/* A player's state while they have a controller, else NULL (and always NULL
 * before pad_open has set the players up). */
static struct pad_player_state *
pad_state(int player)
{
   /* (HOS_PS5_NO_PAD=1, a test run's: no controller is read, so only its input script plays. A press on the real one
    * during a run took the game through the menus early and to another place, and the run measured something else) */
   static int no_pad = -1;
   if (no_pad < 0)
      no_pad = getenv("HOS_PS5_NO_PAD") != NULL;
   if (no_pad || !pad_service || player < 0 || player >= PAD_PLAYERS || pad_states[player].handle < 0)
      return NULL;
   return &pad_states[player];
}

static void
pad_rest(struct pad_player_state *state)
{
   memset(state, 0, sizeof(*state));
   state->user = state->handle = state->motion_handle = -1;
   state->last.left_x = state->last.left_y = state->last.right_x = state->last.right_y = 128;
}

static bool
pad_player_open(int player, int32_t user, int attempts)
{
   struct pad_player_state *state = &pad_states[player];
   pad_rest(state);
   /* A title can start before the pad service has published the device. */
   int32_t handle = -1;
   for (int attempt = 0; attempt < attempts && handle < 0; attempt++) {
      handle = scePadOpen(user, 0, 0, NULL);
      if (handle < 0 && attempt + 1 < attempts)
         sceKernelUsleep(100000);
   }
   /* A handle this process already holds for the user is reused. */
   if (handle < 0)
      handle = scePadGetHandle(user, 0, 0);
   if (handle < 0) {
      if (user != pad_unopened)
         say("pad: scePadOpen failed for user %d (player %d)", (int)user, player);
      pad_unopened = user;
      return false;
   }
   state->user = user;
   state->handle = handle;
   say("pad: player %d opened for user %d, rumble mode %d", player, (int)user,
       scePadSetVibrationMode(handle, PAD_VIBRATION_COMPATIBLE));
   return true;
}

static void
pad_player_close(int player, const char *why)
{
   struct pad_player_state *state = &pad_states[player];
   if (state->handle < 0)
      return;
   say("pad: player %d let go (user %d %s), close %d", player, (int)state->user, why,
       scePadClose(state->handle));
   pad_rest(state);
}

/* The signed-in users again: player 0 stays; a player whose user signed out is
 * let go; a new user's controller takes the first free player. */
static void
pad_scan(void)
{
   struct user_list list = {{-1, -1, -1, -1}};
   if (sceUserServiceGetLoginUserIdList(&list) < 0)
      return;
   for (int player = 1; player < PAD_PLAYERS; player++) {
      if (pad_states[player].handle < 0)
         continue;
      bool signed_in = false;
      for (int i = 0; i < 4; i++)
         signed_in |= list.user_id[i] >= 0 && list.user_id[i] == pad_states[player].user;
      if (!signed_in)
         pad_player_close(player, "signed out");
   }
   for (int i = 0; i < 4; i++) {
      const int32_t user = list.user_id[i];
      bool known = user < 0;
      for (int player = 0; player < PAD_PLAYERS && !known; player++)
         known = pad_states[player].handle >= 0 && pad_states[player].user == user;
      for (int player = 0; player < PAD_PLAYERS && !known; player++) {
         if (pad_states[player].handle < 0) {
            (void)pad_player_open(player, user, 1);
            break;
         }
      }
   }
}

bool
pad_open(void)
{
   for (int player = 0; player < PAD_PLAYERS; player++)
      pad_rest(&pad_states[player]);
   (void)sceUserServiceInitialize(NULL);
   int32_t user = -1;
   if (sceUserServiceGetInitialUser(&user) < 0 || scePadInit() < 0) {
      say("pad: no user or no pad service");
      return false;
   }
   pad_service = true;
   const bool opened = pad_player_open(0, user, 10);
   pad_scan();
   pad_next_scan = now_seconds() + PAD_SCAN_SECONDS;
   return opened;
}

static float
stick(uint8_t value)
{
   const float v = ((float)value - 128.0f) / 127.0f;
   const float dead = 0.12f;
   if (v > -dead && v < dead)
      return 0.0f;
   return v > 0 ? (v - dead) / (1.0f - dead) : (v + dead) / (1.0f - dead);
}

static void
pad_fill(const struct pad_player_state *state, struct pad *pad)
{
   const uint32_t before = pad->held;
   pad->held = state->handle >= 0 ? state->last.buttons : 0;
   pad->pressed = pad->held & ~before;
   pad->left_x = stick(state->last.left_x);
   pad->left_y = stick(state->last.left_y);
   pad->right_x = stick(state->last.right_x);
   pad->right_y = stick(state->last.right_y);
   pad->l2 = state->last.l2 / 255.0f;
   pad->r2 = state->last.r2 / 255.0f;
   const bool motion = state->handle >= 0 && state->connected && state->motion_handle == state->handle &&
                       state->motion_read_at > 0 && now_seconds() - state->motion_read_at <= 0.1;
   if (state->hands && state->hands_used) { /* (the Sense controllers': pad_add_hands) */
      pad->motion_valid = state->hands_motion;
      memcpy(pad->accel, state->hands_accel, sizeof(pad->accel));
      memcpy(pad->gyro, state->hands_gyro, sizeof(pad->gyro));
      return;
   }
   pad->motion_valid = motion;
   for (int i = 0; i < 3; i++) {
      pad->accel[i] = motion ? state->last.accel[i] : 0.0f;
      pad->gyro[i] = motion ? state->last.gyro[i] : 0.0f;
   }
}

/* (gpu/headset) A stick as the headset has it: right and up are more, 1 is all the way */
static void
pad_turned(uint8_t *across, uint8_t *down, void (*turn)(float *x, float *y, int lock), int lock)
{
   const float was_x = (*across - 128.0f) / 127.0f, was_y = (128.0f - *down) / 127.0f;
   float x = was_x, y = was_y;
   turn(&x, &y, lock);
   if (x == was_x && y == was_y)
      return;
   const float left = 128.5f + 127.0f * x, up = 128.5f - 127.0f * y;
   *across = left < 0.0f ? 0 : left > 255.0f ? 255 : (uint8_t)left;
   *down = up < 0.0f ? 0 : up > 255.0f ? 255 : (uint8_t)up;
}

/* (gpu/headset) The game walks Link by its own camera; the player looks round by themself. Turned by their head, forward is where they look.
   In first person the right stick turns the player (ZL held: towards what Link faces), and the game does not get it. Not so in the game's
   two item menus, which keep their sticks: R1's row is turned with the left one, L1's quick menu is pointed at with the right one */
static void
pad_turn_sticks(struct pad_sample *s)
{
   extern void hos_headset_stick(float *x, float *y, int lock) __attribute__((weak));
   extern void hos_headset_look(float *x, float *y, int lock) __attribute__((weak));
   if (!hos_headset_stick || !hos_headset_look)
      return;
   if (!(s->buttons & PAD_R1))
      pad_turned(&s->left_x, &s->left_y, hos_headset_stick, 0);
   if (!(s->buttons & PAD_L1)) {
      pad_turned(&s->right_x, &s->right_y, hos_headset_look, s->l2 > 64);
   } else { /* (the player turns no further meanwhile) */
      float x = 0.0f, y = 0.0f;
      hos_headset_look(&x, &y, 0);
   }
}

/* (gpu/headset) The PS VR2's Sense controllers are player 0's pad too: their buttons beside the DualSense's, and of each stick and
 * trigger the one that is pushed further */
static void
pad_add_hands(struct pad_sample *s, const struct headset_hands *h)
{
   s->buttons |= h->buttons;
   uint8_t *const at[2][2] = {{&s->left_x, &s->left_y}, {&s->right_x, &s->right_y}};
   const float *const to[2] = {h->left, h->right};
   for (int i = 0; i < 2; i++) {
      float v[2], far = 0.0f, was = 0.0f;
      for (int k = 0; k < 2; k++) {
         const float w = k ? -to[i][k] : to[i][k], now = (*at[i][k] - 128.0f) / 127.0f;
         v[k] = !(w == w) ? 0.0f : w < -1.0f ? -1.0f : w > 1.0f ? 1.0f : w;
         far += v[k] * v[k], was += now * now;
      }
      for (int k = 0; far > was && k < 2; k++)
         *at[i][k] = (uint8_t)(v[k] < -0.999f ? 0.0f : 128.5f + 127.0f * v[k]);
   }
   uint8_t *const pull[2] = {&s->l2, &s->r2};
   const float by[2] = {h->l2, h->r2};
   for (int i = 0; i < 2; i++) {
      const float v = !(by[i] > 0.0f) ? 0.0f : by[i] > 1.0f ? 1.0f : by[i];
      if (v * 255.0f > *pull[i])
         *pull[i] = (uint8_t)(v * 255.0f + 0.5f);
   }
}

/* A hand on a controller: a button, or a stick well off its middle */
static bool
pad_touched(const struct pad_sample *s)
{
   const uint8_t sticks[4] = {s->left_x, s->left_y, s->right_x, s->right_y};
   for (int i = 0; i < 4; i++)
      if (sticks[i] < 88 || sticks[i] > 168)
         return true;
   return s->buttons != 0;
}

void
pad_poll(struct pad *pad)
{
   if (pad_service && now_seconds() >= pad_next_scan) {
      pad_scan();
      pad_next_scan = now_seconds() + PAD_SCAN_SECONDS;
   }
   static struct pad_sample samples[64];
   struct headset_hands hands;
   const bool with_hands = hos_headset_hands && hos_headset_hands(&hands);
   for (int player = 0; player < PAD_PLAYERS; player++) {
      struct pad_player_state *state = pad_state(player);
      if (state == NULL)
         continue;
      state->taken_count = 0;
      const int count = scePadRead(state->handle, samples, 64);
      if (count < 0)
         state->connected = false, state->motion_handle = -1, state->motion_read_at = 0;
      for (int i = 0; i < count && i < 64; i++) {
         const struct pad_sample *s = &samples[i];
         if (player == 0 && s->connected && !(s->buttons & PAD_INTERCEPTED)) {
            state->own = *s;
            if (!with_hands)
               pad_turn_sticks(&samples[i]);
         }
         state->taken[state->taken_count++] = (struct pad_reading){
            s->buttons, s->left_x, s->left_y, s->right_x, s->right_y, s->l2, s->r2,
            s->connected != 0, s->timestamp_us};
         state->connected = s->connected != 0;
         const bool advancing = !state->motion_seen || s->timestamp_us > state->motion_timestamp;
         if (advancing) {
            state->motion_timestamp = s->timestamp_us;
            state->motion_seen = true;
         }
         /* A reconnect can retain its scePad handle while resetting the sensors. */
         if (!s->connected)
            state->motion_handle = -1;
         if (s->connected && !(s->buttons & PAD_INTERCEPTED)) {
            if (advancing)
               state->motion_read_at = now_seconds();
            state->last = *s;
         } else { /* Shell-owned and disconnected readings must not keep the last turn alive. */
            state->motion_read_at = 0;
            memset(state->last.gyro, 0, sizeof(state->last.gyro));
         }
      }
   }
   struct pad_player_state *const one = pad_state(0);
   if (one != NULL && (with_hands || one->hands)) {   /* (gpu/headset: the Sense controllers) */
      static const struct pad_sample rest = {.left_x = 128, .left_y = 128, .right_x = 128, .right_y = 128};
      if (!one->hands)
         one->own_connected = one->connected;
      else if (one->taken_count > 0)
         one->own_connected = one->taken[one->taken_count - 1].connected;
      struct pad_sample both = one->own_connected ? one->own : rest;
      if (with_hands) {
         struct pad_sample theirs = rest;
         pad_add_hands(&theirs, &hands);
         if (pad_touched(&theirs) || !one->own_connected)
            one->hands_used = true;
         else if (pad_touched(&both))
            one->hands_used = false;
         pad_add_hands(&both, &hands);
         one->hands_motion = hands.motion != 0;
         memcpy(one->hands_accel, hands.accel, sizeof(hands.accel));
         memcpy(one->hands_gyro, hands.gyro, sizeof(hands.gyro));
      }
      if (with_hands || one->own_connected)
         pad_turn_sticks(&both);
      both.connected = with_hands || one->own_connected;
      one->last = both;
      one->connected = both.connected != 0;
      one->hands = with_hands;
   }
   (void)pad_player(0, pad);
   {  /* (gpu/headset: L3 and R3 together put the PS VR2's screen in front of the player again) */
      extern void hos_headset_sticks(int both) __attribute__((weak));
      const struct pad_player_state *first = pad_state(0);
      if (hos_headset_sticks && first)
         hos_headset_sticks(first->connected && (first->last.buttons & (PAD_L3 | PAD_R3)) == (PAD_L3 | PAD_R3));
   }
}

bool
pad_motion(bool on)
{
   struct pad_player_state *state = pad_state(0);
   if (state == NULL)
      return false;
   if (on == (state->motion_handle == state->handle))
      return true;
   const int r = scePadSetMotionSensorState(state->handle, on);
   if (r < 0) {
      if (state->hands)   /* (gpu/headset: the DualSense is off; the Sense controllers have their own) */
         return true;
      say("pad: motion sensors not turned %s (%#x)", on ? "on" : "off", (unsigned)r);
      return false;
   }
   if (on) {
      const int tilt = scePadSetTiltCorrectionState(state->handle, false);
      const int deadband = scePadSetAngularVelocityDeadbandState(state->handle, false);
      const int reset = scePadResetOrientation(state->handle);
      state->motion_handle = state->handle;
      say("pad: motion sensors on (tilt correction off %#x, angular-velocity deadband off %#x, orientation reset %#x)",
          (unsigned)tilt, (unsigned)deadband, (unsigned)reset);
   } else {
      state->motion_handle = -1;
      state->motion_read_at = 0;
      say("pad: motion sensors off");
   }
   return true;
}

uint32_t
pad_players(void)
{
   uint32_t players = 0;
   for (int player = 0; player < PAD_PLAYERS; player++) {
      const struct pad_player_state *state = pad_state(player);
      if (state != NULL && (state->hands ? state->own_connected : state->connected))
         players |= 1u << player;
   }
   return players;
}

bool
pad_playing(void)
{
   const struct pad_player_state *state = pad_state(0);
   return state != NULL && state->connected;
}

bool
pad_player(int player, struct pad *pad)
{
   const struct pad_player_state *state = pad_state(player);
   if (state == NULL) {
      struct pad_player_state rest;
      pad_rest(&rest);
      pad_fill(&rest, pad);
      return false;
   }
   pad_fill(state, pad);
   return true;
}

int
pad_player_readings(int player, const struct pad_reading **readings)
{
   const struct pad_player_state *state = pad_state(player);
   *readings = state != NULL ? state->taken : NULL;
   return state != NULL ? state->taken_count : 0;
}

int
pad_readings(const struct pad_reading **readings)
{
   return pad_player_readings(0, readings);
}

void
pad_player_vibrate(int player, float large, float small)
{
   const struct pad_player_state *state = pad_state(player);
   if (state == NULL)
      return;
   const float l = large < 0.0f ? 0.0f : large > 1.0f ? 1.0f : large;
   const float s = small < 0.0f ? 0.0f : small > 1.0f ? 1.0f : small;
   const uint8_t motors[2] = {(uint8_t)(l * 255.0f), (uint8_t)(s * 255.0f)};
   if (player == 0 && hos_headset_rumble)   /* (gpu/headset: in the Sense controllers too) */
      hos_headset_rumble(l > s ? l : s);
   (void)scePadSetVibration(state->handle, motors);
}

bool
pad_player_ids(int player, int32_t *user, int32_t *handle)
{
   const struct pad_player_state *state = pad_state(player);
   if (state == NULL)
      return false;
   *user = state->user;
   *handle = state->handle;
   return true;
}

void
pad_vibrate(float large, float small)
{
   pad_player_vibrate(0, large, small);
}

void
pad_player_light_bar(int player, uint8_t r, uint8_t g, uint8_t b)
{
   const struct pad_player_state *state = pad_state(player);
   if (state == NULL)
      return;
   const uint8_t color[4] = {r, g, b, 0};
   (void)scePadSetLightBar(state->handle, color);
}

void
pad_light_bar(uint8_t r, uint8_t g, uint8_t b)
{
   pad_player_light_bar(0, r, g, b);
}

/* --------------------------------------------------------------- the sound */

#define AUDIO_GRAIN 256
#define AUDIO_ALREADY_INITIALISED ((int)0x8026000e)

static int32_t audio_port = -1;
static int audio_port_width; /* the port's channels while it is open: 2 or 8 */
static pthread_t audio_thread;
static atomic_bool audio_running;
static audio_fill_fn audio_fill;
static void *audio_user;

static void *
audio_main(void *unused)
{
   (void)unused;
   static int16_t grain[AUDIO_GRAIN * 8] __attribute__((aligned(64)));
   unsigned errors = 0;
   while (atomic_load(&audio_running)) {
      audio_fill(grain, AUDIO_GRAIN, audio_user);
      /* Blocks for one grain: this is what paces the thread. An output that
       * stops taking grains is said once, not left to stall the program. */
      if (sceAudioOutOutput(audio_port, grain) < 0) {
         if (errors++ == 0)
            say("audio: sceAudioOutOutput failed");
         sceKernelUsleep(5000);
      }
   }
   (void)sceAudioOutOutput(audio_port, NULL); /* drain the grain still queued */
   return NULL;
}

/* sceAudioOutOpen's formats: 16-bit stereo, and 16-bit with 8 channels, which takes 5.1 in its first six (FL FR FC LFE BL BR).
 * After mtp-24's pull request 20 to Longshot Oberon, tried there on an original PS5. */
#define AUDIO_S16_STEREO 1
#define AUDIO_S16_8CH 2

bool
audio_start(audio_fill_fn fill, void *user)
{
   return audio_start_channels(fill, user, 2) != 0;
}

int
audio_port_channels(void)
{
   return audio_port >= 0 ? audio_port_width : 0;
}

int
audio_start_channels(audio_fill_fn fill, void *user, int channels)
{
   if (audio_port >= 0 || fill == NULL)
      return 0;
   const int init = sceAudioOutInit();
   if (init < 0 && init != AUDIO_ALREADY_INITIALISED) {
      say("audio: sceAudioOutInit 0x%08x", (unsigned)init);
      return 0;
   }
   /* The system user's main port: 256 frames, 48 kHz, 16-bit; 8 channels when asked for and taken, else stereo. */
   if (channels > 2) {
      audio_port = sceAudioOutOpen(0xff, 0, 0, AUDIO_GRAIN, 48000, AUDIO_S16_8CH);
      audio_port_width = 8;
      if (audio_port < 0)
         say("audio: the 8-channel port was refused (0x%08x): stereo", (unsigned)audio_port);
   }
   if (audio_port < 0) {
      audio_port = sceAudioOutOpen(0xff, 0, 0, AUDIO_GRAIN, 48000, AUDIO_S16_STEREO);
      audio_port_width = 2;
   }
   if (audio_port < 0) {
      say("audio: sceAudioOutOpen 0x%08x", (unsigned)audio_port);
      audio_port = -1;
      return 0;
   }
   audio_fill = fill;
   audio_user = user;
   atomic_store(&audio_running, true);
   if (pthread_create(&audio_thread, NULL, audio_main, NULL) != 0) {
      say("audio: no thread");
      atomic_store(&audio_running, false);
      (void)sceAudioOutClose(audio_port);
      audio_port = -1;
      return 0;
   }
   say("audio: 48 kHz %s on port %d", audio_port_width == 8 ? "5.1 (the 8-channel port)" : "stereo", (int)audio_port);
   return audio_port_width;
}

void
audio_stop(void)
{
   if (audio_port < 0)
      return;
   atomic_store(&audio_running, false);
   pthread_join(audio_thread, NULL);
   (void)sceAudioOutClose(audio_port);
   audio_port = -1;
}
