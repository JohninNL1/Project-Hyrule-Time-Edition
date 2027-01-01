"""Exercise the real PS5 pad reader and SDL sensor bridge with a fake scePad service.

Checks units/axes into the native Switch filter, settings lifecycle, SDK failures,
shell interception, stale samples, and a reconnect shorter than pad_sdl's scan.
No console or game assets required.
"""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    pos = source.index('\n' + name + '(')
    start = source.rfind('\n\n', 0, pos) + 2
    begin = source.index('{', pos)
    depth = 1
    end = begin + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end] + '\n'


def main():
    platform = (ROOT / 'host/ps5/platform.c').read_text()
    bridge = (ROOT / 'host/ps5/hos_sdl_ps5.c').read_text()
    declarations = platform[platform.index('struct pad_sample {'):platform.index("/* A player's state while")]
    functions = ''.join(function(platform, name) for name in
                        ['pad_state', 'pad_rest', 'stick', 'pad_fill', 'pad_turned', 'pad_turn_sticks', 'pad_add_hands', 'pad_touched', 'pad_poll', 'pad_players', 'pad_playing', 'pad_player'])
    if '\npad_motion(' in platform:
        functions += function(platform, 'pad_motion')
    sensors = bridge[bridge.index('static struct pad pad_now;'):bridge.index("/* (Project Hyrule's additions")]
    fixture = r'''
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "ps5/platform.h"
#include "hos_sdl.h"
#include "hos_motion.h"
#include "headset_hands.h"
static double clock_now = 10;
double now_seconds(void) { return clock_now; }
void say(const char *fmt, ...) { (void)fmt; }
void hos_log(const char *fmt, ...) { (void)fmt; }
void pad_vibrate(float a, float b) { (void)a; (void)b; }
static void pad_scan(void) {}
void pad_feel_poll(void) {}   /* (test_ps5_pad_feel.py) */
static int motion_calls, motion_on, fail_enable;
int scePadSetMotionSensorState(int h, bool on) {
    (void)h; motion_calls++;
    if (fail_enable) return -1;
    motion_on = on; return 0;
}
int scePadSetTiltCorrectionState(int h, bool on) { (void)h; return on ? -1 : 0; }
int scePadSetAngularVelocityDeadbandState(int h, bool on) { (void)h; return on ? -1 : 0; }
int scePadResetOrientation(int h) { (void)h; return 0; }
''' + declarations + r'''
static struct pad_sample input;
static int queued;
int scePadRead(int h, struct pad_sample *out, int max) {
    (void)h; (void)max;
    int n = queued; queued = 0;
    if (n > 0) *out = input;
    return n;
}
''' + functions + sensors + r'''
/* (gpu/headset) a head that looks a quarter to the left, or none */
static int headset_turned;
void hos_headset_sticks(int both) { (void)both; }
/* (and the PS VR2's own controllers) */
static struct headset_hands hands_now; static int with_hands_now;
int hos_headset_hands(struct headset_hands *h) { *h = hands_now; return with_hands_now; }
void hos_headset_stick(float *x, float *y, int lock) { (void)lock; if (headset_turned) { const float right = *x; *x = -*y, *y = right; } }
/* (and in first person the right one is the headset's: the game gets none of it) */
static float looked[2]; static int locked = -1;
void hos_headset_look(float *x, float *y, int lock) { looked[0] = *x, looked[1] = *y, locked = lock; if (headset_turned) *x = *y = 0; }
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
#define NEAR(a,b) (fabsf((a)-(b)) < 0.0001f)
static void sample(int connected, uint32_t buttons) {
    input.connected = connected; input.buttons = buttons;
    input.timestamp_us += 4000; clock_now += 0.004;
    queued = 1; hos_sdl_pads_update();
}
int main(int argc, char **argv) {
    (void)argv;
    for (int i=0; i<PAD_PLAYERS; ++i) pad_rest(&pad_states[i]);
    pad_service = true; pad_next_scan = 10000;
    pad_states[0].handle = 7; pad_states[0].connected = true;
    void *p = hos_sdl_pad_open(1);
    float a[3], g[3];
    if (argc > 1) {
        CHECK(!hos_sdl_pad_has_sensor(p, HOS_SDL_SENSOR_ACCEL));
        CHECK(!hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_GYRO, 1));
        CHECK(motion_calls == 0);
        return 0;
    }
    CHECK(hos_sdl_pad_has_sensor(p, HOS_SDL_SENSOR_ACCEL));
    CHECK(hos_sdl_pad_has_sensor(p, HOS_SDL_SENSOR_GYRO));
    CHECK(!hos_sdl_pad_has_sensor(p, 99));
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    fail_enable = 1;
    CHECK(!hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_ACCEL, 1));
    fail_enable = 0;
    CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_ACCEL, 1));
    int calls = motion_calls;
    CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_GYRO, 1));
    CHECK(motion_calls == calls && motion_on);
    const float raw_a[3] = {0,1,0}, raw_g[3] = {.5f,.25f,-.75f};
    memcpy((char *)&input + 0x1c, raw_a, sizeof raw_a);
    memcpy((char *)&input + 0x28, raw_g, sizeof raw_g);
    sample(1, 0);
    CHECK(hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_ACCEL, a, 3));
    CHECK(hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    CHECK(NEAR(a[0],0) && NEAR(a[1],9.80665f) && NEAR(a[2],0));
    CHECK(NEAR(g[0],0.5f) && NEAR(g[1],0.25f) && NEAR(g[2],-0.75f));
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, NULL, 3));
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 2));
    HosMotion filter; hos_motion_reset(&filter);
    CHECK(hos_motion_update(&filter, a, g, .005f, 1, 1, 0, 0));
    CHECK(NEAR(filter.out.accel[2],-1));
    CHECK(NEAR(filter.out.gyro[0],0.5f/HOS_MOTION_TAU));
    CHECK(NEAR(filter.out.gyro[1],0.75f/HOS_MOTION_TAU));
    CHECK(NEAR(filter.out.gyro[2],0.25f/HOS_MOTION_TAU));
    sample(1, PAD_INTERCEPTED);
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3) || NEAR(g[0],0));
    input.buttons = 0; queued = 1; hos_sdl_pads_update();
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    sample(1, 0);
    clock_now += .2; hos_sdl_pads_update();
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    queued = 1; hos_sdl_pads_update();
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    sample(1, 0);
    CHECK(hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    /* Disconnect and reconnect between the upper layer's one-second scans. */
    sample(0, 0);
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    motion_on = 0; calls = motion_calls;
    input.connected = 1; queued = 1; hos_sdl_pads_update();
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    sample(1, 0); sample(1, 0);
    CHECK(motion_on && motion_calls == calls + 1);
    CHECK(hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    queued = -1; hos_sdl_pads_update();
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    clock_now += .2; queued = 1; hos_sdl_pads_update();
    hos_sdl_pads_update();
    CHECK(!hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    sample(1, 0); sample(1, 0);
    CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_ACCEL, 0));
    CHECK(motion_on && !hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_ACCEL, a, 3));
    CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_GYRO, 0));
    CHECK(!motion_on && !hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_GYRO, 1));
    hos_sdl_pad_close(p);
    CHECK(!motion_on && !hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3));
    {   /* the left stick goes where the head looks, the right one to the headset in first person; without a headset both as they are */
        struct pad now;
        input.left_x = 128, input.left_y = 0, input.right_x = 200, input.right_y = 60;
        sample(1, 0); CHECK(pad_player(0, &now) && pad_states[0].last.left_x == 128 && pad_states[0].last.left_y == 0 && pad_states[0].last.right_x == 200 && pad_states[0].last.right_y == 60);
        headset_turned = 1;
        sample(1, 0); CHECK(pad_states[0].last.left_x == 0 && pad_states[0].last.left_y == 128 && pad_states[0].last.right_x == 128 && pad_states[0].last.right_y == 128);
        CHECK(fabsf(looked[0] - 72 / 127.f) < .001f && fabsf(looked[1] - 68 / 127.f) < .001f && locked == 0);
        input.l2 = 200; sample(1, 0); CHECK(locked == 1); input.l2 = 0;   /* (ZL: the target) */
        CHECK(pad_states[0].taken_count == 1 && pad_states[0].taken[0].left_x == 0 && pad_states[0].taken[0].left_y == 128);
        input.left_x = 0, input.left_y = 128;   /* (left: back, all the way) */
        sample(1, 0); CHECK(pad_states[0].last.left_x == 128 && pad_states[0].last.left_y == 255);
        input.left_x = 128, input.left_y = 128; sample(1, 0); CHECK(pad_states[0].last.left_x == 128 && pad_states[0].last.left_y == 128);
        headset_turned = 0;
    }
    {   /* the Sense controllers are player 0's pad: beside the DualSense, alone, and no more once the headset is off */
        struct pad now;
        input.left_x = input.left_y = input.right_x = input.right_y = 128; memset((char *)&input + 0x28, 0, 12);
        CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_GYRO, 1)); sample(1, PAD_CROSS); CHECK(pad_now.held == PAD_CROSS && !pad_states[0].hands);
        with_hands_now = 1, hands_now = (struct headset_hands){.buttons = PAD_SQUARE, .left = {0, 1}, .accel = {0, 1, 0}, .gyro = {0, 2, 0}, .motion = 1};
        sample(1, PAD_CROSS); CHECK(pad_now.held == (PAD_CROSS | PAD_SQUARE) && pad_now.left_y < -.99f && pad_now.left_y > -1.02f && pad_now.motion_valid && pad_now.gyro[1] == 2);
        CHECK(hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3) && g[1] == 2);
        hands_now.buttons = 0, hands_now.left[1] = 0; sample(1, 0); CHECK(pad_now.held == 0 && pad_now.gyro[1] == 2);   /* (the one used last turns) */
        sample(1, PAD_CROSS); CHECK(pad_now.held == PAD_CROSS && pad_now.gyro[1] == 0);
        hands_now.buttons = PAD_SQUARE; hos_sdl_pads_update(); CHECK(pad_now.held == (PAD_CROSS | PAD_SQUARE)); hands_now.buttons = 0; hos_sdl_pads_update(); CHECK(pad_now.held == PAD_CROSS);   /* (between two readings of the DualSense: nothing stays pressed) */
        sample(0, 0); CHECK(pad_now.held == 0 && pad_playing() && !(pad_players() & 1) && hos_sdl_pad_connected(p) && hos_sdl_pad_has_sensor(p, HOS_SDL_SENSOR_GYRO));   /* (the DualSense is off: its speaker and haptics are not asked for) */
        hands_now.buttons = PAD_SQUARE; for (int i = 0; i < 3; i++) { hos_sdl_pads_update(); CHECK(pad_now.held == PAD_SQUARE && pad_player(0, &now) && now.held == PAD_SQUARE && hos_sdl_pad_sensor(p, HOS_SDL_SENSOR_GYRO, g, 3)); }
        hands_now.buttons = 0, hos_sdl_pads_update(); CHECK(pad_now.held == 0 && pad_now.gyro[1] == 2);   /* (alone it is always theirs) */
        hands_now.buttons = PAD_SQUARE, hos_sdl_pads_update(); with_hands_now = 0; hos_sdl_pads_update(); CHECK(pad_now.held == 0 && !pad_playing() && !pad_players() && !hos_sdl_pad_connected(p));
        sample(1, PAD_CROSS); sample(1, PAD_CROSS); CHECK(pad_now.held == PAD_CROSS && pad_playing() && pad_players() == 1);
        with_hands_now = 1, hands_now.buttons = PAD_SQUARE; sample(1, PAD_CROSS); with_hands_now = 0; hos_sdl_pads_update(); CHECK(pad_now.held == PAD_CROSS && pad_players() == 1);
        headset_turned = 1, with_hands_now = 1, hands_now = (struct headset_hands){.left = {0, 1}, .right = {1, 0}}; sample(1, 0); CHECK(pad_states[0].last.left_x == 0 && pad_states[0].last.left_y == 128 && pad_now.right_x == 0 && looked[0] == 1);
        headset_turned = 0; sample(0, 0); fail_enable = 1; CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_ACCEL, 1)); fail_enable = 0;   /* (the DualSense is off and refuses: theirs are there) */
        with_hands_now = 0, hos_sdl_pads_update(); CHECK(hos_sdl_pad_sensor_enable(p, HOS_SDL_SENSOR_ACCEL, 0));
    }
    puts("PS5 native six-axis bridge: lifecycle, units, failures, interception, freshness and reconnect passed");
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as directory:
        c = Path(directory) / 'motion.c'
        exe = Path(directory) / 'motion'
        c.write_text(fixture)
        subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-variable',
                        '-I'+str(ROOT/'host'), str(c), '-lm', '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        import os
        subprocess.run([str(exe), 'disabled'], env={**os.environ, 'HOS_PS5_GYRO':'0'}, check=True)


if __name__ == '__main__':
    main()
