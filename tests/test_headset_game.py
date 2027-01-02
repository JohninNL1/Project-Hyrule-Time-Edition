"""What first person in the PS VR2 changes inside the game (host/oot_link_fade.h, oot_near.h, oot_aim.h, oot_blade.h), with a memory of the test's own: no file of the game is read."""
from pathlib import Path
import shutil, subprocess, sys, tempfile
ROOT = Path(__file__).resolve().parents[1]
COMMON = r'''
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { uint64_t x[32]; uint8_t vreg[32][16]; } Ctx;
typedef void (*A64Fn)(Ctx *c);
static uint8_t memory[0x80000];
#define HOS_HEAP_BASE 0x1000ULL
static void *hos_guest_range(uint64_t a, uint64_t n) { return a >= 0x1000 && a + n <= sizeof memory ? memory + a : NULL; }
#define AT(a, n) (assert((a) >= 0x1000 && (a) + (n) <= sizeof memory), memory + (a))
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, AT(a, 8), 8); return v; }
static uint32_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, AT(a, 4), 4); return v; }
static uint8_t recomp_load8(Ctx *c, uint64_t a) { (void)c; return *AT(a, 1); }
static int writes;
static void recomp_store64(Ctx *c, uint64_t a, uint64_t v) { (void)c; writes++; memcpy(AT(a, 8), &v, 8); }
static void recomp_store32(Ctx *c, uint64_t a, uint32_t v) { (void)c; writes++; memcpy(AT(a, 4), &v, 4); }
static void recomp_store8(Ctx *c, uint64_t a, uint8_t v) { (void)c; writes++; *AT(a, 1) = v; }
static void a64_vset64(uint8_t *v, uint64_t n) { memset(v, 0, 16), memcpy(v, &n, 8); }
static int64_t clock_ns = 1000000000; static int64_t hos_now_ns(void) { return clock_ns; }
static char said[65536]; static void hos_log(const char *f, ...) { va_list ap; va_start(ap, f); const size_t n = strlen(said); vsnprintf(said + n, sizeof said - n, f, ap); va_end(ap); strncat(said, "\n", sizeof said - strlen(said) - 1); }
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
static int locked; static void AcquireSRWLockExclusive(SRWLOCK *l) { (void)l; assert(!locked++); } static void ReleaseSRWLockExclusive(SRWLOCK *l) { (void)l; assert(locked-- == 1); }
static void put64(uint64_t a, uint64_t v) { memcpy(AT(a, 8), &v, 8); }
static void put32(uint64_t a, uint32_t v) { memcpy(AT(a, 4), &v, 4); }
static void putf(uint64_t a, float v) { memcpy(AT(a, 4), &v, 4); }
static float getf(uint64_t a) { float v; memcpy(&v, AT(a, 4), 4); return v; }
static int near(float a, float b) { return fabsf(a - b) < 1e-4f; }
static Ctx c;
'''
FADE = r'''
#include "host/oot_link_fade.h"
enum { LINK = 0x2000, TABLE = 0x3000, FADE = 0x4000, OTHER = 0x5000 };
int main(void) {
    static struct oot_fade f;
    put64(LINK + 0x270, TABLE), put64(TABLE + 0x108, FADE), putf(FADE + 0x44, .25f), memory[FADE + 0x48] = 0x81;
    oot_link_fade(&c, &f, LINK, 0); assert(!writes && !said[0]);                                             /* third person: the game's own */
    oot_link_fade(&c, &f, LINK, 1); assert(getf(FADE + 0x44) == 1 && memory[FADE + 0x48] == 0x80 && strstr(said, "0.25"));   /* from his eyes: off, and whole */
    writes = 0, oot_link_fade(&c, &f, LINK, 1); assert(!writes);
    putf(FADE + 0x44, 0), memory[FADE + 0x48] = 0x81, oot_link_fade(&c, &f, LINK, 1); assert(getf(FADE + 0x44) == 1 && memory[FADE + 0x48] == 0x80);   /* (an event switched it on again) */
    oot_link_fade(&c, &f, LINK, 0); assert(memory[FADE + 0x48] == 0x81); writes = 0, oot_link_fade(&c, &f, LINK, 0); assert(!writes);   /* and back as it was */
    memory[FADE + 0x48] = 0x80, oot_link_fade(&c, &f, LINK, 1), oot_link_fade(&c, &f, LINK, 0); assert(memory[FADE + 0x48] == 0x80);    /* (it was off: off it stays) */
    putf(FADE + 0x44, NAN), memory[FADE + 0x48] = 0x81, writes = 0, oot_link_fade(&c, &f, LINK, 1); assert(!writes); putf(FADE + 0x44, 7), oot_link_fade(&c, &f, LINK, 1); assert(!writes);   /* not a share: not what we know */
    putf(FADE + 0x44, .5f), oot_link_fade(&c, &f, LINK, 1); assert(memory[FADE + 0x48] == 0x80);
    putf(OTHER + 0x44, .5f), memory[OTHER + 0x48] = 1, put64(TABLE + 0x108, OTHER), oot_link_fade(&c, &f, LINK, 1); assert(memory[FADE + 0x48] == 0x80 && memory[OTHER + 0x48] == 0 && getf(OTHER + 0x44) == 1);   /* another Link: the old one's memory is not written */
    put64(TABLE + 0x108, 0), writes = 0, oot_link_fade(&c, &f, LINK, 1), oot_link_fade(&c, &f, LINK, 0), oot_link_fade(&c, &f, 0, 1), oot_link_fade(&c, &f, 0x7ffffff0, 1); assert(!writes);   /* none */
    puts("fade: ok"); return 0;
}
'''
BLADE = r'''
#include "host/headset_hands.h"
#define HEADSET_TAKE_SWORD 1u
#define HEADSET_STOW_SWORD 2u
#define HEADSET_TAKE_SHIELD 4u
#define HEADSET_STOW_SHIELD 8u
#define HEADSET_STOW_THING 16u
#define HEADSET_STOW_ALL 32u
enum { LINK = 0x2000, PARTS = 0x3000, USER = 0x4000, SWORD = 0x5000, SPARTS = 0x6000, ENTRY = 0x7000, SHIELD = 0x8000, HPARTS = 0x9000, SENSOR = 0xa000, OWN = 0xb000, PLAYER = 0xc000, PHYSICS = 0xe000, ACTION = 0xf000, SELECTOR = 0x10000,
       REQUEST = 0x11000, EQUIP = 0x12000, FOE = 0x14000, DOOR = 0x15000, NAMES = 0x16000, STACK = 0x70000 };
static struct headset_hold hand[2]; static int tracked[2], eyes = 1, buzzed;
static int headset_hold(int side, struct headset_hold *h) { *h = hand[side]; return eyes && tracked[side]; }
static void headset_buzz(int side) { assert(side == 0); buzzed++; }
static int refuses, set_up, rests, wakes, child_to = -1; static uint32_t last_type; static float placed[3], placed_z[3]; static int places;
static void f_place(Ctx *k) { assert(k->x[0] == PHYSICS && k->x[3] == 1); for (int i = 0; i < 3; i++) placed[i] = getf(k->x[1] + 4 * i), placed_z[i] = getf(k->x[2] + 12 * i + 8); places++; memset(k, 0xee, sizeof *k); }
static void f_attack(Ctx *k) { uint32_t w[8]; assert(k->x[0] == SENSOR); memcpy(w, AT(k->x[1], 32), 32); assert(w[0] == 2 && w[2] == 0 && w[3] == 0x3f800000 && w[4] == 1 && !w[5] && w[6] == 18 && !w[7]); last_type = w[1]; set_up++; if (!refuses) memory[SENSOR + 0x20] = 1; }
static void f_rest(Ctx *k) { assert(k->x[0] == OWN && k->x[1] == 4); rests++; } static void f_off(Ctx *k) { assert(k->x[0] == OWN && k->x[1] == 0); rests++; } static void f_wake(Ctx *k) { assert(k->x[0] == OWN && k->x[1] == 4); wakes++; }
static void f_child(Ctx *k) { assert(k->x[0] == SELECTOR); child_to = (int)k->x[1]; }
static A64Fn a64_lookup(uint64_t a) { return a == 0x804e6630 ? f_place : a == 0x808f29c0 ? f_attack : a == 0x808f6340 ? f_rest : a == 0x808f56f0 ? f_off : a == 0x82ec6230 ? f_wake : a == 0x8076cf90 ? f_child : NULL; }
#include "host/oot_gear.h"
#include "host/oot_blade.h"
static void named(uint64_t actor, uint64_t at, const char *name) { strcpy((char *)AT(at, 64), name), put64(actor + 0x260, at); }
static void slot(int place, uint64_t actor, uint64_t parts) { const uint64_t e = ENTRY + 0x80 * place, h = USER + 0x20 + 0x18 * place; put64(h + 8, e), put32(h + 0x10, 5), put32(e + 0x48, 5), put64(e + 0x40, actor), put64(actor + 0x270, parts); }
static void stands(uint64_t actor, float x, float y, float z) { putf(actor + 796, x), putf(actor + 800, y), putf(actor + 804, z); }
static uint32_t link_does(uint32_t asked, uint32_t drawn, int ours) { const Ctx was = c; clock_ns += 16000000; const uint32_t r = oot_blade_link(&c, LINK, PARTS, asked, drawn, ours); assert(!memcmp(&was, &c, sizeof c) && !locked); return r; }
static void calc(uint64_t sh) { c.x[0] = sh; const Ctx was = c; hos_oot_blade_calc(&c); assert(!memcmp(&was, &c, sizeof c) && !locked); memory[SENSOR + 0x20] = 0; }
static uint32_t asks(uint32_t slot, uint32_t verb) { put32(REQUEST + 0x48, slot), put32(REQUEST + 0x4c, verb); c.x[0] = ACTION, c.x[1] = REQUEST; hos_oot_blade_request(&c); uint32_t v; memcpy(&v, AT(REQUEST + 0x4c, 4), 4); return v; }
/* the left hand at x beside the middle, 1 m up, z before; the fist's axis level and ahead of the player: the blade then points ahead and down by 5 degrees, as the one drawn in the fist does; turned up by `up` radians */
static void left(float x, float z, float up) { hand[0] = (struct headset_hold){{10 + x, 21, 10 + z}, {sinf(up / 2), 0, 0, cosf(up / 2)}, {x, -.4f, z}, {sinf(up / 2), 0, 0, cosf(up / 2)}, 0}; }
/* one of the game's frames: Link's AI and sensors, his movement, then everybody else's */
static void frame(uint32_t asked, uint32_t drawn) { calc(SENSOR); link_does(asked, drawn, 1); oot_blade_actor(&c, FOE), oot_blade_actor(&c, DOOR), oot_blade_actor(&c, SWORD); assert(!locked); }
static void swing(float from, float to, float speed) { const int n = (int)ceilf(fabsf(to - from) / (speed * .016f)); for (int i = 1; i <= n; i++) left(from + (to - from) * i / n, -.3f, .0902f), frame(0, 1); }
int main(void) {
    c.x[31] = STACK; put64(LINK + 0x270, PARTS), put64(PARTS + 0x200, USER), put64(PARTS + 0x3b8, SENSOR), put64(PARTS + 0x358, PLAYER), put64(PARTS + 0x188, ACTION); stands(LINK, 10, 20, 10);
    for (int i = 0; i < 8; i++) put32(USER + 0x30 + 0x18 * i, UINT32_MAX);
    slot(0, SWORD, SPARTS), slot(4, SHIELD, HPARTS); put64(SPARTS + 0x3b8, OWN), put64(SPARTS + 80, PHYSICS); named(SWORD, NAMES, "Weapon_Sword_Kokiri"); put64(FOE + 0x270, PARTS), named(FOE, NAMES + 64, "Enemy_Dekubaba"), named(DOOR, NAMES + 128, "Obj_Door_A");
    stands(FOE, 10, 20, 9), stands(DOOR, 10, 20, 9.2f); putf(PLAYER + 0x1528, 3); memory[SELECTOR + 0x1e] = 2, memory[SELECTOR + 0x21] = 1;
    /* nothing taken: his requests, his sword and his sensors are the game's */
    tracked[0] = 1, left(-.5f, -.3f, .0902f); assert(link_does(0, 0, 1) == 0); c.x[0] = SELECTOR, hos_oot_blade_selector(&c); calc(SENSOR); oot_blade_actor(&c, SWORD); assert(asks(1, 0) == 0 && asks(1, 0x3a) == 0x3a && asks(0, 0x43) == 0x43 && !places && child_to < 0 && getf(PLAYER + 0x1528) == 3);
    /* the left hand takes the sword: it is asked for, stays drawn, and is where the hand is, its z along the blade */
    assert(link_does(HEADSET_TAKE_SWORD, 0, 1) == HEADSET_TAKE_SWORD && getf(PLAYER + 0x1528) == 200); calc(SENSOR); assert(child_to == 1 && asks(1, 0) == 0x39 && asks(1, 0x38) == 0x39 && asks(1, 0x77) == 0x77 && asks(0, 0x43) == 0x28 && asks(0, 0x70) == 0x28 && asks(0, 0x28) == 0x28 && asks(2, 0) == 0);
    c.x[0] = OWN, put32(REQUEST + 0x48, 1), put32(REQUEST + 0x4c, 0), c.x[1] = REQUEST, hos_oot_blade_request(&c); uint32_t v; memcpy(&v, AT(REQUEST + 0x4c, 4), 4); assert(!v);   /* (somebody else's) */
    frame(0, 1); assert(places == 1 && near(placed[0], 9.5f) && near(placed[1], 21) && near(placed[2], 9.7f) && fabsf(placed_z[2] + 1) < .01f && fabsf(placed_z[1]) < .01f);
    /* moved slowly through what stands there: no attack. Swung: the game's, from the touch on, once; the sword's own sensor rests meanwhile; the blade stays where it touched */
    swing(-.5f, .5f, .8f); assert(!set_up && !buzzed); for (int i = 0; i < 30; i++) frame(0, 1);
    swing(.5f, -.5f, 4); for (int i = 0; i < 6; i++) frame(0, 1); assert(buzzed == 1 && set_up >= 2 && set_up <= 8 && last_type == 13 && rests == 2 && wakes == 1 && strstr(said, "touches Enemy_Dekubaba") && oot_blade.hit.state == OOT_BLADE_NONE);
    /* back at once, still in it: none; out of it and a new stroke: one more */
    for (int i = 0; i < 20; i++) frame(0, 1); swing(-.5f, .5f, 4); for (int i = 0; i < 6; i++) frame(0, 1); assert(buzzed == 2 && wakes == rests / 2);
    /* in the air it is the jump's */
    for (int i = 0; i < 20; i++) frame(0, 1); for (int i = 0; i < 12; i++) stands(LINK, 10, 20 + i * .05f, 10), frame(0, 1); { float y = .6f; const int n = 15; for (int i = 1; i <= n; i++) y += .05f, stands(LINK, 10, 20 + y, 10), left(.5f - i * 1.f / n, -.3f, .0902f), frame(0, 1); } assert(last_type == 22); stands(LINK, 10, 20, 10); for (int i = 0; i < 30; i++) frame(0, 1);
    /* refused by the game: said, and over */
    refuses = 1, set_up = 0; swing(-.5f, .5f, 4); assert(set_up && strstr(said, "refused") && oot_blade.hit.state != OOT_BLADE_ON); refuses = 0; for (int i = 0; i < 30; i++) frame(0, 1);
    /* the hand is not followed for a moment: the game has its sword, still drawn; the shield raised: his hands are the game's */
    tracked[0] = 0, places = 0, frame(0, 1); assert(!places && asks(1, 0) == 0x39 && asks(0, 0x43) == 0x43); tracked[0] = 1, hand[0].guard = 1, frame(0, 1), child_to = -1, calc(SENSOR); assert(asks(1, 0) == 0 && child_to < 0 && places == 1); hand[0].guard = 0;
    /* the shield comes out with it, unasked: put back, three times at most, then it stays */
    link_does(HEADSET_STOW_SWORD, 1, 1); for (int i = 0; i < 130; i++) assert(!link_does(0, 0, 1)); assert(!oot_blade.want && asks(1, 0) == 0); link_does(HEADSET_TAKE_SWORD, 0, 1); int back = 0; for (int i = 0; i < 100; i++) { const uint32_t r = link_does(0, 17, 1); assert(!(r & ~HEADSET_STOW_SHIELD)); back += r != 0; } assert(back == 3 && oot_blade.want == 17);
    /* asked for again while it does not come, and given up in time; what the game took out itself stays too */
    link_does(HEADSET_STOW_ALL, 17, 1); assert(!oot_blade.want); for (int i = 0; i < 130; i++) link_does(0, 0, 1); int again = 0; link_does(HEADSET_TAKE_SHIELD, 0, 1); for (int i = 0; i < 130; i++) again += link_does(0, 0, 1) == HEADSET_TAKE_SHIELD; assert(again >= 4 && again <= 6 && !oot_blade.want); link_does(0, 1, 1); assert(oot_blade.want == 1);
    /* it insists on putting them away, for something he does: after two seconds it may. But the verb it always asks for is none of that */
    for (int i = 0; i < 80; i++) link_does(0, 1, 1), asks(1, 0); for (int i = 0; i < 90; i++) link_does(0, 1, 1), assert(asks(1, 0x3a) == 0x39); for (int i = 0; i < 40; i++) link_does(0, 1, 1), asks(1, 0x3a); assert(asks(1, 0x3a) == 0x3a && !oot_blade.want);
    for (int i = 0; i < 130; i++) link_does(0, 0, 1); link_does(HEADSET_TAKE_SWORD, 0, 1); for (int i = 0; i < 400; i++) link_does(0, 1, 1), assert(asks(1, 0x3a) == 0x39);
    /* a cutscene or a door, and third person without hands: all the game's */
    link_does(0, 1, 0); places = 0, child_to = -1, calc(SENSOR), oot_blade_actor(&c, SWORD); assert(asks(1, 0) == 0 && asks(0, 0x43) == 0x43 && !places && child_to < 0);
    /* third person with the hands: it stays drawn, and he swings it himself */
    eyes = 0; link_does(HEADSET_TAKE_SWORD, 0, 1), link_does(0, 1, 1); oot_blade_actor(&c, SWORD); assert(asks(1, 0) == 0x39 && asks(0, 0x43) == 0x43 && !places);
    /* nothing of it reads past what is there */
    put64(PARTS + 0x200, 0x7ffffff0), put64(PARTS + 0x3b8, 8), put64(PARTS + 0x358, 0), link_does(0, 0, 1), calc(SENSOR), oot_blade_actor(&c, 0x7ffffff8), oot_blade_actor(&c, 0);
    puts("blade: ok"); return 0;
}
'''
AIM = BLADE[:BLADE.index('static void named(')].replace('enum { LINK', 'static float aim_from[3], aim_way[3]; static int aim_how; static int headset_aim(float f[3], float w[3]) { memcpy(f, aim_from, 12), memcpy(w, aim_way, 12); return aim_how; }\nenum { LINK') + r'''
#include "host/oot_aim.h"
#include "host/oot_near.h"
static void is(uint64_t a, float x, float y, float z) { if (!(near(getf(a), x) && near(getf(a + 4), y) && near(getf(a + 8), z))) { fprintf(stderr, "%g %g %g, not %g %g %g\n", getf(a), getf(a + 4), getf(a + 8), x, y, z); abort(); } }
static void three(uint64_t a, float x, float y, float z) { putf(a, x), putf(a + 4, y), putf(a + 8, z); }
static void aims(float x, float y, float z, float wx, float wy, float wz, int how) { aim_from[0] = x, aim_from[1] = y, aim_from[2] = z, aim_way[0] = wx, aim_way[1] = wy, aim_way[2] = wz, aim_how = how; }
static float reg(int v) { float f; memcpy(&f, c.vreg[v], 4); return f; } static void set(int v, float f) { memset(c.vreg[v], 0, 16), memcpy(c.vreg[v], &f, 4); }
enum { PART = 0x20000, LAUNCH = 0x22000, LINE = 0x25000, VIEW = 0x26000, MODEL = 0x27000, BALL = 0x28000, FLAG = 0x29000 };
static void launch(void) { three(LAUNCH + 0x193c, 10, 21, 10), three(LAUNCH + 0x1948, 0, 0, -2), three(LAUNCH + 0x1954, 10, 21, -10); }
static void view(float h) {   /* (looking along -z from h above his feet; 90 degrees both ways, .3 to 100 m) */
    const float e[3] = {10, 20 + h, 10}, s = .70710678f, n[6][3] = {{s, 0, -s}, {-s, 0, -s}, {0, s, -s}, {0, -s, -s}, {0, 0, -1}, {0, 0, 1}}, off[6] = {0, 0, 0, 0, -.3f, 100};
    for (int i = 0; i < 6; i++) { three(VIEW + 0x1f0 + 16 * i, n[i][0], n[i][1], n[i][2]); float d = off[i]; for (int k = 0; k < 3; k++) d -= n[i][k] * e[k]; putf(VIEW + 0x1fc + 16 * i, d); }
    for (int i = 0; i < 4; i++) three(VIEW + 8 + 16 * i, n[i][0], n[i][1], n[i][2]), putf(VIEW + 0x14 + 16 * i, 0);
    for (int k = 0; k < 3; k++) putf(VIEW + 0xe4 + 16 * k, e[k]), putf(VIEW + 0xe0 + 16 * k, k == 2);
    putf(VIEW + 0x1c8, .3f), putf(VIEW + 0x1cc, 100), three(VIEW + 0x250, -90, -80, -90), three(VIEW + 0x25c, 110, 120, 9.7f);
}
static float inside(int i, float x, float y, float z) { return getf(VIEW + 0x1f0 + 16 * i) * x + getf(VIEW + 0x1f4 + 16 * i) * y + getf(VIEW + 0x1f8 + 16 * i) * z + getf(VIEW + 0x1fc + 16 * i); }
int main(void) {
    c.x[31] = STACK; put64(PART + 0x18, LINK);
    /* third person: the game's shot */
    launch(), aims(10.5f, 21.2f, 9.5f, 1, 0, 0, 2); oot_aim_link(LINK, 1, 8, 0); hos_oot_shot(&c, PART, 0), hos_oot_shot(&c, LAUNCH, 1); is(LAUNCH + 0x1948, 0, 0, -2);
    /* from the hand: that is where it starts, with the speed and to as far as the game has it; each of the two times; once felt */
    oot_aim_link(LINK, 1, 8, 1); hos_oot_shot(&c, PART, 0), hos_oot_shot(&c, LAUNCH, 1); is(LAUNCH + 0x193c, 10.5f, 21.2f, 9.5f), is(LAUNCH + 0x1948, 2, 0, 0), is(LAUNCH + 0x1954, 30.5f, 21.2f, 9.5f); launch(), hos_oot_shot(&c, LAUNCH, 2); is(LAUNCH + 0x1948, 2, 0, 0); assert(buzzed == 1);
    /* from the eyes, or a hand that cannot be his: from the game's place, to what is ten metres along the line */
    launch(), aims(10, 21, 10, 1, 0, 0, 1), hos_oot_shot(&c, LAUNCH, 2); is(LAUNCH + 0x193c, 10, 21, 10), is(LAUNCH + 0x1948, 2, 0, 0); launch(), aims(13, 21, 10, 0, 0, -1, 2), hos_oot_shot(&c, LAUNCH, 2); is(LAUNCH + 0x193c, 10, 21, 10); assert(getf(LAUNCH + 0x1948) > .5f && getf(LAUNCH + 0x1950) < -1.8f);
    /* somebody else's, one long after his, and numbers that are none: as they are */
    aims(10.5f, 21.2f, 9.5f, 1, 0, 0, 2); put64(PART + 0x18, FOE), launch(), hos_oot_shot(&c, PART, 0), hos_oot_shot(&c, LAUNCH, 1); is(LAUNCH + 0x1948, 0, 0, -2); put64(PART + 0x18, LINK), hos_oot_shot(&c, PART, 0), clock_ns += 50000000, hos_oot_shot(&c, LAUNCH, 1); is(LAUNCH + 0x1948, 0, 0, -2);
    hos_oot_shot(&c, PART, 0), three(LAUNCH + 0x1948, 0, NAN, 0), writes = 0, hos_oot_shot(&c, LAUNCH, 1), hos_oot_shot(&c, 0x7fff0, 1), aim_how = 0, launch(), hos_oot_shot(&c, LAUNCH, 1); assert(!writes);
    /* the hookshot's line, while he aims with it; another object's line is its own */
    aims(1, 2, 3, 0, 1, 0, 2); c.x[19] = LINE, set(11, 7); oot_aim_link(LINK, 1, 8, 1), hos_oot_hook_query(&c), hos_oot_hook_aim(&c); assert(reg(11) == 7); oot_aim_link(LINK, 1, 2, 1), hos_oot_hook_query(&c), hos_oot_hook_aim(&c), hos_oot_hook_start(&c); assert(reg(11) == 1 && reg(12) == 2 && reg(10) == 3 && reg(0) == 0 && reg(1) == 1 && reg(2) == 0); is(LINE + 164, 1, 2, 3);
    c.x[19] = LINE + 0x800, set(11, 7), hos_oot_hook_aim(&c); assert(reg(11) == 7); c.x[19] = LINE, clock_ns += 300000000, hos_oot_hook_aim(&c); assert(reg(11) == 7);
    /* the boomerang as it is let go, and not on its way back */
    strcpy((char *)AT(NAMES, 64), "Weapon_Boomerang"), put64(SWORD + 0x260, NAMES), three(SWORD + 796, 10, 21, 10), three(STACK + 0x14, 10, 21, -5), c.x[21] = SWORD; hos_oot_boomerang(&c); is(STACK + 0x14, 1, 17, 3); three(STACK + 0x14, 10, 21, -5), hos_oot_boomerang(&c); is(STACK + 0x14, 1, 17, 3);
    clock_ns += 200000000, three(STACK + 0x14, 10, 21, -5), hos_oot_boomerang(&c); is(STACK + 0x14, 10, 21, -5); strcpy((char *)AT(NAMES, 64), "Enemy_Dekubaba"), clock_ns += 2000000000, oot_aim_link(LINK, 1, 2, 1), hos_oot_boomerang(&c); is(STACK + 0x14, 10, 21, -5);

    /* what is close: the gear he has drawn, found by its model */
    put64(LINK + 0x270, PARTS), put64(PARTS + 0x200, USER); for (int i = 0; i < 8; i++) put32(USER + 0x30 + 0x18 * i, UINT32_MAX);
    put64(USER + 0x28, ENTRY), put32(USER + 0x30, 5), put32(ENTRY + 0x48, 5), put64(ENTRY + 0x40, SWORD), put64(SWORD + 0x270, SPARTS), put64(SPARTS + 8, 0x30000), put64(0x30000, 0x84c81020), put64(0x30018, 0x31000), put64(0x31000, 0x84c288a0), put64(0x31018, 0x32000), put64(0x32000, MODEL), put64(MODEL, 0x84c28cc8);
    three(LINK + 796, 10, 20, 10), putf(BALL + 12, .2f); c.x[19] = MODEL, c.x[9] = VIEW, c.x[25] = BALL;
    view(1.25f), set(3, .3f), set(1, .05f); hos_oot_near_test(&c); assert(reg(3) == .3f); oot_near_link(&c, LINK, PARTS, 1, 1); hos_oot_near_test(&c); assert(reg(3) == -1.5f); set(3, .3f), set(1, -3), hos_oot_near_test(&c); assert(reg(3) == .3f); set(1, 5), hos_oot_near_test(&c); assert(reg(3) == .3f);   /* (before it, or far behind: as it is) */
    set(1, .05f), c.x[19] = MODEL + 0x100, hos_oot_near_test(&c); assert(reg(3) == .3f); c.x[19] = MODEL, view(9), hos_oot_near_test(&c); assert(reg(3) == .3f);   /* (another's; another camera) */
    /* the planes: what is round his eyes is inside, what is far away as before */
    view(9), c.x[19] = VIEW, writes = 0, hos_oot_cull_view(&c); assert(!writes); view(1.25f); assert(inside(0, 10, 21.25f, 11) < 0 && inside(0, -30, 21.25f, 0) < 0); hos_oot_cull_view(&c); for (int i = 0; i < 6; i++) assert(inside(i, 10, 21.25f, 11) > 0 && inside(i, 9, 20.5f, 10.5f) > 0); assert(inside(0, -30, 21.25f, 0) < 0 && inside(5, 10, 21, -95) < 0 == (inside(5, 10, 21, -95) < 0));
    assert(getf(VIEW + 0x264) >= 11.5f && near(getf(VIEW + 0x250), -90)); for (int i = 0; i < 4; i++) assert(getf(VIEW + 0x14 + 16 * i) <= -1.49f); writes = 0, hos_oot_cull_view(&c); assert(!writes);
    for (int i = 0; i < 6; i++) { view(1.25f), putf(VIEW + 0x1fc + 16 * i, NAN), writes = 0, hos_oot_cull_view(&c); assert(!writes); }
    /* an animation that hides the drawn sword does not */
    c.x[0] = USER, c.x[1] = FLAG, c.x[2] = 0, memory[FLAG] = 0, hos_oot_gear_visible(&c); assert(memory[FLAG] == 1); c.x[2] = 4, memory[FLAG] = 0, hos_oot_gear_visible(&c); assert(!memory[FLAG]); c.x[2] = 0, c.x[0] = USER + 8, hos_oot_gear_visible(&c); assert(!memory[FLAG]); c.x[0] = USER;
    oot_near_link(&c, LINK, PARTS, 1, 0), hos_oot_gear_visible(&c); assert(!memory[FLAG]); view(1.25f), c.x[19] = VIEW, writes = 0, hos_oot_cull_view(&c); assert(!writes);
    puts("aim and near: ok"); return 0;
}
'''
def run(code):
    with tempfile.TemporaryDirectory() as d:
        s = Path(d) / 't.c'; s.write_text(COMMON + code); exe = Path(d) / 't'
        subprocess.run([shutil.which('clang') or shutil.which('gcc'), '-std=gnu11', '-g', '-O1', '-Wall', '-Wno-unused-function', '-Wno-unused-variable', '-Wno-misleading-indentation', '-fsanitize=address,undefined', '-iquote', str(ROOT), str(s), '-lm', '-o', str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        assert not r.returncode, r.stdout + r.stderr[-3000:]
        print(r.stdout.strip())
def between(text, start, end):
    i = text.index(start); return text[i:text.index(end, i) + len(end)]
def main():
    run(FADE), run(BLADE), run(AIM)
    print('PASS: first person inside the game')
if __name__ == '__main__':
    main()
