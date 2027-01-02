/* SPDX-License-Identifier: GPL-3.0-or-later
   First person in the PS VR2 with a Sense controller in the left hand: the sword is where the hand is, and what its blade strikes is hit, with no swing of
   the game's own. After LongshotVR's vr/items/sword/sword_host.c and blade_hits.inc (GPL-3.0, SqueezyLemonade), which found all of the game's part in
   version 1.1.1. Three things:
   - the sword's actor is put on the hand at each of its updates, its z along the blade;
   - a stroke of the hand asks for the game's own attack, set up at Link's SensorHit calc as his animations do it, and the blade stays where it touched
     while that lasts;
   - what a hand took stays drawn: Link's "sub" action is kept at Drawn, which else puts it back two frames later, and his AI's own slash, with which it
     answers, becomes his movement.
   Included by host/hos_main.c after oot_gear.h, and by tests/test_headset_game.py */
#pragma once
#include <math.h>
#include <string.h>

/* ---- the weapons: along the actor's own z from its origin, the blade as it is drawn. And what can be struck, by name: an upright capsule over its feet */
struct oot_blade_kind { const char *name; float guard, tip, thick; };
static const struct oot_blade_kind oot_blade_kinds[] = {
    {"Weapon_Sword_Kokiri", .08f, .53f, .04f}, {"Weapon_Sword_Master", .12f, 1.09f, .05f}, {"Weapon_Sword_Giant", .15f, 1.55f, .07f},
    {"Weapon_Sword_BrokenGiant", .15f, .45f, .07f}, {"Weapon_Sword_Biggoron", .15f, 1.55f, .07f}};
struct oot_blade_shape { const char *begins; float low, high, radius; };
static const struct oot_blade_shape oot_blade_shapes[] = {   /* (the first that fits) */
    {"Enemy_Dekubaba", 0, 1.3f, .30f}, {"Enemy_Skullwalltula", -.4f, .4f, .40f}, {"Enemy_Skulltula", -.5f, .5f, .45f}, {"Enemy_", -.2f, 1.6f, .50f},
    {"Animal_", 0, .5f, .35f}, {"Obj_", 0, .8f, .40f}, {"FldObj_", 0, .8f, .40f}};
static int oot_blade_shape_of(const char *name) {
    if (strstr(name, "Door") || strstr(name, "Shutter") || strstr(name, "Wall") || strstr(name, "Area") || strstr(name, "_Dictionary"))
        if (strncmp(name, "Enemy_", 6)) return -1;
    for (unsigned i = 0; i < sizeof oot_blade_shapes / sizeof *oot_blade_shapes; i++)
        if (!strncmp(name, oot_blade_shapes[i].begins, strlen(oot_blade_shapes[i].begins))) return (int)i;
    return -1;
}

/* ---- a stroke: a point of the blade in the player's room, sampled at each of the sword's updates */
#define OOT_BLADE_ARC .25f        /* (m one way before it counts) */
#define OOT_BLADE_FAST 2.6f       /* (m/s it must have reached) */
#define OOT_BLADE_KEEP 1.2f       /* (slower: it is over) */
struct oot_blade_stroke { int have, active, number, pull; int64_t then; float was[3], from[3], way[3], travel, peak, speed; };
/* 1 when one has just begun, -1 when one has just ended. axis: the blade's own way; a run that starts along it, tip last, draws back: no stroke */
static int oot_blade_step(struct oot_blade_stroke *s, const float p[3], const float axis[3], int64_t now) {
    const float dt = (float)(now - s->then) * 1e-9f;
    if (!s->have || dt > .2f || dt < 0) {
        const int ended = s->active ? -1 : 0;
        memcpy(s->was, p, sizeof s->was), s->then = now, s->have = 1, s->active = s->pull = 0, s->travel = s->peak = s->speed = 0;
        return ended;
    }
    if (dt < .001f) return 0;   /* (a second update in the same moment) */
    float d[3], far = 0;
    for (int k = 0; k < 3; k++) d[k] = p[k] - s->was[k], far += d[k] * d[k];
    far = sqrtf(far), s->speed = far / dt;
    int out = 0;
    if (s->speed < OOT_BLADE_KEEP || far < 1e-5f) {
        if (s->active) out = -1;
        s->active = 0, s->travel = s->peak = 0;
    } else {
        float turn = 0, along = 0, n = 0, chord = 0;
        for (int k = 0; k < 3; k++) d[k] /= far, turn += d[k] * s->way[k], along += d[k] * axis[k];
        if (s->travel > 0 && turn < 0) {   /* (turned back: a new run) */
            if (s->active) out = -1;
            s->active = 0, s->travel = s->peak = 0;
        }
        if (s->travel == 0) memcpy(s->from, s->was, sizeof s->from), memcpy(s->way, d, sizeof s->way), s->pull = along <= -.6f;
        else {
            for (int k = 0; k < 3; k++) s->way[k] = .5f * (s->way[k] + d[k]), n += s->way[k] * s->way[k];
            n = sqrtf(n);
            for (int k = 0; k < 3; k++) s->way[k] = n > 1e-6f ? s->way[k] / n : d[k];
        }
        s->travel += far, s->peak = fmaxf(s->peak, s->speed);
        for (int k = 0; k < 3; k++) chord += (p[k] - s->from[k]) * (p[k] - s->from[k]);
        if (!s->active && !s->pull && s->travel >= OOT_BLADE_ARC && s->peak >= OOT_BLADE_FAST && sqrtf(chord) >= .6f * s->travel) s->active = 1, s->number++, out = 1;
    }
    memcpy(s->was, p, sizeof s->was), s->then = now;
    return out;
}

/* ---- the contact */
/* how near two lines from a0 to a1 and from b0 to b1 come */
static float oot_blade_gap(const float a0[3], const float a1[3], const float b0[3], const float b1[3]) {
    float u[3], v[3], w[3], a = 0, b = 0, e = 0, d = 0, f = 0, g = 0;
    for (int k = 0; k < 3; k++) u[k] = a1[k] - a0[k], v[k] = b1[k] - b0[k], w[k] = a0[k] - b0[k], a += u[k] * u[k], b += u[k] * v[k], e += v[k] * v[k], d += u[k] * w[k], f += v[k] * w[k];
    const float den = a * e - b * b;
    float s = fminf(1, fmaxf(0, den > 1e-9f ? (b * f - e * d) / den : 0)), t = e > 1e-9f ? (b * s + f) / e : 0;
    if (t < 0 || t > 1) t = fminf(1, fmaxf(0, t)), s = a > 1e-9f ? fminf(1, fmaxf(0, (b * t - d) / a)) : 0;
    for (int k = 0; k < 3; k++) { const float x = w[k] + u[k] * s - v[k] * t; g += x * x; }
    return sqrtf(g);
}
struct oot_blade_pose { float at[3], rot[9]; };   /* (rot: the actor's axes as columns, as the game keeps it) */
/* square axes from a z and an x that is nearly across it; 0: they say none */
static int oot_blade_square(float z[3], float x[3], float rot[9]) {
    float n = 0, m = 0, xz = 0;
    for (int k = 0; k < 3; k++) n += z[k] * z[k];
    n = sqrtf(n);
    if (!(n > 1e-6f)) return 0;
    for (int k = 0; k < 3; k++) z[k] /= n, xz += x[k] * z[k];
    for (int k = 0; k < 3; k++) x[k] -= z[k] * xz, m += x[k] * x[k];
    m = sqrtf(m);
    if (!(m > 1e-6f)) return 0;
    for (int k = 0; k < 3; k++) x[k] /= m;
    const float y[3] = {z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]};
    for (int k = 0; k < 3; k++) rot[3 * k] = x[k], rot[3 * k + 1] = y[k], rot[3 * k + 2] = z[k];
    return 1;
}
static void oot_blade_mix(const struct oot_blade_pose *a, const struct oot_blade_pose *b, float f, struct oot_blade_pose *o) {
    float z[3], x[3];
    for (int k = 0; k < 3; k++) o->at[k] = a->at[k] + (b->at[k] - a->at[k]) * f, z[k] = a->rot[3 * k + 2] + (b->rot[3 * k + 2] - a->rot[3 * k + 2]) * f, x[k] = a->rot[3 * k] + (b->rot[3 * k] - a->rot[3 * k]) * f;
    if (!oot_blade_square(z, x, o->rot)) memcpy(o->rot, f < .5f ? a->rot : b->rot, sizeof o->rot);
}
/* on the way from the last pose to this one: the one that comes nearest to the capsule, and how near (0 or less: it touches) */
static float oot_blade_sweep(const struct oot_blade_kind *w, const struct oot_blade_pose *a, const struct oot_blade_pose *b, const float at[3], const struct oot_blade_shape *s, struct oot_blade_pose *o) {
    float far = 0, best = 1e9f;
    for (int k = 0; k < 3; k++) { const float d = b->at[k] + b->rot[3 * k + 2] * w->tip - a->at[k] - a->rot[3 * k + 2] * w->tip; far += d * d; }
    const int n = (int)fminf(16, fmaxf(1, ceilf(sqrtf(far) / .04f)));
    const float low[3] = {at[0], at[1] + s->low, at[2]}, high[3] = {at[0], at[1] + s->high, at[2]};
    for (int i = 0; i <= n; i++) {
        struct oot_blade_pose p;
        float g0[3], g1[3];
        oot_blade_mix(a, b, (float)i / (float)n, &p);
        for (int k = 0; k < 3; k++) g0[k] = p.at[k] + p.rot[3 * k + 2] * w->guard, g1[k] = p.at[k] + p.rot[3 * k + 2] * w->tip;
        const float gap = oot_blade_gap(g0, g1, low, high) - w->thick - s->radius;
        if (gap < best) best = gap, *o = p;
    }
    return best;
}
/* the sword in a fist: the blade 5 degrees before the fist's own axis, which is the grip's -z, as the one that is drawn lies in Link's; the grip's x is the palm's (gpu/headset/arms.h holds its
   model the same way). Of it at, which the caller puts in */
static void oot_blade_in_hand(const float q[4], float rot[9]) {
    const float s = .09008f, k = .99593f, local[2][3] = {{0, -s, -k}, {1, 0, 0}};
    float out[2][3];
    for (int i = 0; i < 2; i++) {
        const float *v = local[i], t[3] = {2 * (q[1] * v[2] - q[2] * v[1]), 2 * (q[2] * v[0] - q[0] * v[2]), 2 * (q[0] * v[1] - q[1] * v[0])};
        out[i][0] = v[0] + q[3] * t[0] + q[1] * t[2] - q[2] * t[1], out[i][1] = v[1] + q[3] * t[1] + q[2] * t[0] - q[0] * t[2], out[i][2] = v[2] + q[3] * t[2] + q[0] * t[1] - q[1] * t[0];
    }
    if (!oot_blade_square(out[0], out[1], rot)) memset(rot, 0, 9 * sizeof *rot), rot[0] = rot[4] = rot[8] = 1;
}

/* ---- what is going on, for Link's update, the sword's, every other actor's, and the three hooks inside Link's own (nx2/oot_headset.py): all the game's threads */
#define OOT_BLADE_TARGETS 48
#define OOT_BLADE_OTHERS 256
#define OOT_BLADE_MS 1000000LL
struct oot_blade_target { uint64_t actor; int64_t seen, hit_at; float at[3], hit[3], far; int shape, locked, left, back, armed; char name[40]; };
enum { OOT_BLADE_NONE, OOT_BLADE_ASKED, OOT_BLADE_ON };
static struct {
    SRWLOCK lock;
    volatile int on, stance, guard, quiet, live;   /* (the hand has the sword; what was taken stays drawn; the shield is up; his own slashes are none; an attack of ours to set up) */
    uint64_t link, sensor, action, sword;
    volatile uint64_t selector;
    int64_t link_at, pose_at, weapon_at;
    float link_pos[3], vy;
    const struct oot_blade_kind *kind;
    struct oot_blade_stroke stroke;
    struct oot_blade_pose pose;
    struct oot_blade_target target[OOT_BLADE_TARGETS];
    volatile uint64_t other[OOT_BLADE_OTHERS];
    struct { int state, stroke, asked_for, updates, ended, sets; uint64_t target, weapon_sensor; uint32_t type; int64_t asked_at, on_at; float gap; struct oot_blade_pose pose; char name[40]; } hit;
    int contact_stroke, open_stroke;
    /* what the hands took: bit 0 the sword, bit 4 the shield (oot_gear_drawn's) */
    uint32_t want;
    int64_t taken_at[2], let_at[2], seen_at[2], asked_at[2];
    int tries;
    uint32_t usual, verbs[8];
    int64_t insists_at, insists_last;
} oot_blade = {.lock = SRWLOCK_INIT};
static _Thread_local int oot_blade_calling;   /* (our own call into the game runs on this thread: the hooks leave it alone) */

static float oot_blade_f(Ctx *c, uint64_t a) { const uint32_t w = recomp_load32(c, a); float f; memcpy(&f, &w, 4); return f; }
static void oot_blade_put(Ctx *c, uint64_t a, float f) { uint32_t w; memcpy(&w, &f, 4); recomp_store32(c, a, w); }
/* an actor's name: letters, or nothing */
static void oot_blade_name(Ctx *c, uint64_t actor, char name[64]) {
    static const int at[2] = {0x260, 0x20};
    name[0] = 0;
    for (int i = 0; i < 2 && !name[0]; i++) {
        const uint64_t p = hos_guest_range(actor + at[i], 8) ? recomp_load64(c, actor + at[i]) : 0;
        int n = 0;
        for (; n < 63 && p && hos_guest_range(p + n, 1); n++) {
            const char ch = (char)recomp_load8(c, p + n);
            if (ch < 33 || ch > 126) break;
            name[n] = ch;
        }
        name[n] = 0;
    }
}
static uint64_t oot_blade_sensor(Ctx *c, uint64_t actor) {   /* (its SensorHit) */
    const uint64_t parts = oot_gear_at(actor, 0x278) ? recomp_load64(c, actor + 0x270) : 0, sh = oot_gear_at(parts, 0x3c0) ? recomp_load64(c, parts + 0x3b8) : 0;
    return oot_gear_at(sh, 0x100) ? sh : 0;
}
/* a function of the game's with up to 32 bytes in memory of its own for x1, and 9 floats for x2 */
static uint64_t oot_blade_call(Ctx *c, uint64_t fn, uint64_t x0, const void *b1, int n1, const float *b2, uint64_t x1, uint64_t x2, uint64_t x3) {
    const A64Fn f = a64_lookup(fn);
    if (!f) return 0;
    const Ctx saved = *c;
    c->x[31] = (c->x[31] - 0x200) & ~0xfULL;
    const uint64_t scratch = c->x[31] + 0x100;
    for (int i = 0; b1 && i < n1; i++) recomp_store8(c, scratch + i, ((const uint8_t *)b1)[i]);
    for (int i = 0; b2 && i < 36; i++) recomp_store8(c, scratch + 0x20 + i, ((const uint8_t *)b2)[i]);
    c->x[0] = x0, c->x[1] = b1 ? scratch : x1, c->x[2] = b2 ? scratch + 0x20 : x2, c->x[3] = x3, a64_vset64(c->vreg[0], 0);
    oot_blade_calling++, f(c), oot_blade_calling--;
    const uint64_t answer = c->x[0];
    *c = saved;
    return answer;
}

/* ---- what stays drawn. asked: what the hands want now (headset_hooks.h HEADSET_TAKE_SWORD and the others), drawn: what is. What oot_gear_ask is to do */
static uint32_t oot_blade_keep(uint32_t asked, uint32_t drawn, int ours, int64_t now) {
    static const uint32_t bit[2] = {1u, 16u}, take[2] = {HEADSET_TAKE_SWORD, HEADSET_TAKE_SHIELD}, stow[2] = {HEADSET_STOW_SWORD, HEADSET_STOW_SHIELD};
    if (!ours) return oot_blade.want = 0, asked;   /* (no hands that took anything, a cutscene, a door: as the game has it) */
    for (int i = 0; i < 2; i++) {
        if (asked & (stow[i] | HEADSET_STOW_ALL)) oot_blade.want &= ~bit[i], oot_blade.let_at[i] = oot_blade.asked_at[i] = now, oot_blade.tries = 0;
        else if (asked & take[i]) oot_blade.want |= bit[i], oot_blade.taken_at[i] = oot_blade.asked_at[i] = now, oot_blade.let_at[i] = 0, oot_blade.tries = 0, oot_blade.usual = 0;
    }
    uint32_t more = asked;
    for (int i = 0; i < 2; i++) {
        const int is = (drawn & bit[i]) != 0, other = (oot_blade.want & bit[1 - i]) != 0;
        if (is) oot_blade.seen_at[i] = now;
        if ((oot_blade.want & bit[i]) && !is && !(asked & take[i])) {
            const int64_t last = oot_blade.seen_at[i] > oot_blade.taken_at[i] ? oot_blade.seen_at[i] : oot_blade.taken_at[i];
            if (now - last > 1500 * OOT_BLADE_MS) oot_blade.want &= ~bit[i], hos_log("headset: the game keeps the %s on his back", i ? "shield" : "sword");
            else if (now - oot_blade.asked_at[i] > 250 * OOT_BLADE_MS) oot_blade.asked_at[i] = now, more |= take[i];
        } else if (!(oot_blade.want & bit[i]) && is && !(asked & (stow[i] | HEADSET_STOW_ALL))) {
            const int64_t last = oot_blade.let_at[i] > oot_blade.taken_at[1 - i] ? oot_blade.let_at[i] : oot_blade.taken_at[1 - i];
            if (other && !oot_blade.guard && oot_blade.tries < 3 && now - last < 2000 * OOT_BLADE_MS) {   /* (it came out with the other one, or again: nobody asked for it) */
                if (now - (oot_blade.asked_at[i] > last ? oot_blade.asked_at[i] : last) > 200 * OOT_BLADE_MS) oot_blade.asked_at[i] = now, oot_blade.tries++, more |= stow[i];
            } else if (now - oot_blade.let_at[i] > 1500 * OOT_BLADE_MS) {
                oot_blade.want |= bit[i], oot_blade.taken_at[i] = now;   /* (the game took it out: it is in the hand until that puts it back) */
                if (other && oot_blade.tries >= 3) hos_log("headset: the %s comes out with the %s and stays", i ? "shield" : "sword", i ? "sword" : "shield");
            }
        }
    }
    return more;
}

/* ---- at Link's SensorHit calc (after his AI, before the sensors are tested): the stance, and our attack set up, each frame while it is on */
void hos_oot_blade_calc(Ctx *c) {
    const uint64_t sh = c->x[0];
    if (!(oot_blade.stance || oot_blade.live) || oot_blade_calling || sh != __atomic_load_n(&oot_blade.sensor, __ATOMIC_RELAXED)) return;
    const uint64_t selector = __atomic_load_n(&oot_blade.selector, __ATOMIC_RELAXED);
    if (oot_blade.stance && !oot_blade.guard && oot_gear_at(selector, 0x28)) {
        const unsigned now_at = recomp_load8(c, selector + 0x1e), drawn = recomp_load8(c, selector + 0x21);
        static unsigned told;
        if (now_at != drawn) {
            if (told++ < 40) hos_log("headset: Link's hands go from %u to %u, drawn", now_at, drawn);
            oot_blade_call(c, 0x8076cf90ULL, selector, NULL, 0, NULL, drawn, 0, 0);
        }
    }
    if (!oot_blade.live) return;
    AcquireSRWLockExclusive(&oot_blade.lock);
    if (oot_blade.hit.state == OOT_BLADE_ON) {
        struct { uint32_t way, type, more; float rate; uint64_t sensors; uint32_t eighteen, none; } info = {2, oot_blade.hit.type, 0, 1, 1, 18, 0};
        oot_blade_call(c, 0x808f29c0ULL, sh, &info, sizeof info, NULL, 0, 0, 0);
        const unsigned taken = recomp_load8(c, sh + 0x20);
        if (!oot_blade.hit.sets++) {
            static unsigned told;
            if (told++ < 200) hos_log("headset: stroke %d: attack %u %s, %s", oot_blade.hit.stroke, oot_blade.hit.type, taken ? "on" : "refused by the game", oot_blade.hit.target ? oot_blade.hit.name : "nothing touched yet");
            const uint64_t own = taken ? oot_blade_sensor(c, oot_blade.sword) : 0;
            if (!taken) oot_blade.hit.state = OOT_BLADE_NONE, oot_blade.live = 0;
            else if (own && own != sh) {   /* (the sword's own sensor is put to rest meanwhile, as the game's slash does it) */
                oot_blade_call(c, 0x808f6340ULL, own, NULL, 0, NULL, 4, 0, 0), oot_blade_call(c, 0x808f56f0ULL, own, NULL, 0, NULL, 0, 0, 0);
                oot_blade.hit.weapon_sensor = own;
            }
        }
    }
    ReleaseSRWLockExclusive(&oot_blade.lock);
}
/* his "sub" selector, as its own request handler gets it */
void hos_oot_blade_selector(Ctx *c) {
    const uint64_t s = c->x[0];
    if (oot_gear_at(s, 0x28) && s != __atomic_exchange_n(&oot_blade.selector, s, __ATOMIC_RELAXED)) hos_log("headset: Link's hands are chosen at %#llx", (unsigned long long)s);
}
/* what his AI asks of him: a slot (0 what he does, 1 what his hands do) and a verb. x0 his action part, x1 the request */
void hos_oot_blade_request(Ctx *c) {
    const uint64_t r = c->x[1];
    if (!oot_blade.link || oot_blade_calling || c->x[0] != oot_blade.action || !oot_gear_at(r, 0x60)) return;
    const uint32_t slot = recomp_load32(c, r + 0x48), verb = recomp_load32(c, r + 0x4c);
    uint32_t want = verb;
    const int64_t now = hos_now_ns();
    if (slot == 1 && oot_blade.stance && !oot_blade.guard && (verb == 0 || verb == 0x38 || verb == 0x3a)) {
        want = 0x39;   /* (nothing, put away, sheathed: drawn) */
        const int64_t taken = oot_blade.taken_at[0] > oot_blade.taken_at[1] ? oot_blade.taken_at[0] : oot_blade.taken_at[1];
        if (now - taken < 1000 * OOT_BLADE_MS) oot_blade.usual = verb;
        if (!verb || verb == oot_blade.usual) oot_blade.insists_at = 0;
        else {   /* (it wants that for something, and would wait for it for ever) */
            if (!oot_blade.insists_at || now - oot_blade.insists_last > 300 * OOT_BLADE_MS) oot_blade.insists_at = now;
            oot_blade.insists_last = now;
            if (now - oot_blade.insists_at > 2000 * OOT_BLADE_MS) want = verb, oot_blade.want = 0, oot_blade.stance = 0, oot_blade.let_at[0] = oot_blade.let_at[1] = now, oot_blade.insists_at = 0, hos_log("headset: the game insists (%#x): what he has drawn goes back", verb);
        }
    }
    if (slot == 0 && oot_blade.quiet && (verb == 0x43 || verb == 0x70)) want = 0x28;   /* (his slash, and what follows it: his movement) */
    if (slot < 8 && oot_blade.verbs[slot] != verb + 1) {
        static unsigned told;
        oot_blade.verbs[slot] = verb + 1;
        if (told < 300) told++, hos_log("headset: Link is asked for %#x in slot %u%s", verb, slot, want != verb ? ", and gets what the hands want" : "");
    }
    if (want != verb) recomp_store32(c, r + 0x4c, want);
}

static void oot_blade_end(Ctx *c, const char *why) {   /* (under the lock, in Link's update) */
    static unsigned told;
    if (oot_blade.hit.state == OOT_BLADE_ON && oot_blade.hit.weapon_sensor) oot_blade_call(c, 0x82ec6230ULL, oot_blade.hit.weapon_sensor, NULL, 0, NULL, 4, 0, 0);
    if (oot_blade.hit.state != OOT_BLADE_NONE && told++ < 200) hos_log("headset: stroke %d over after %d updates: %s", oot_blade.hit.stroke, oot_blade.hit.updates, why);
    oot_blade.hit.state = OOT_BLADE_NONE, oot_blade.hit.weapon_sensor = 0, oot_blade.live = 0;
}
/* ---- in Link's update (ours: the player's hands take and put back, and no event plays; in third person too). asked, drawn: as above; what oot_gear_ask is to do */
static uint32_t oot_blade_link(Ctx *c, uint64_t actor, uint64_t components, uint32_t asked, uint32_t drawn, int ours) {
    const int64_t now = hos_now_ns();
    if (!ours && !oot_blade.link) return asked;
    AcquireSRWLockExclusive(&oot_blade.lock);
    const int fresh = actor == oot_blade.link && now - oot_blade.link_at < 500 * OOT_BLADE_MS;
    if (!fresh) {   /* (another Link, or after a gap: what was known by its address may be something else now) */
        oot_blade.hit.state = OOT_BLADE_NONE, oot_blade.hit.weapon_sensor = 0, oot_blade.live = 0, oot_blade.selector = 0, oot_blade.vy = 0;
        memset(oot_blade.target, 0, sizeof oot_blade.target), memset((void *)oot_blade.other, 0, sizeof oot_blade.other);
    }
    float at[3];
    for (int k = 0; k < 3; k++) at[k] = oot_blade_f(c, actor + 796 + 4 * k);
    const float dt = (float)(now - oot_blade.link_at) * 1e-9f;
    if (fresh && dt > .001f) oot_blade.vy += ((at[1] - oot_blade.link_pos[1]) / dt - oot_blade.vy) * fminf(1, dt / .05f);
    memcpy(oot_blade.link_pos, at, sizeof at);
    const int64_t gap = now - oot_blade.link_at;
    oot_blade.link = ours ? actor : 0, oot_blade.link_at = now;
    asked = oot_blade_keep(asked, drawn, ours, now);
    struct headset_hold left, right;
    const int l = ours && headset_hold(0, &left), r = ours && headset_hold(1, &right);
    const uint64_t user = oot_gear_at(components, 0x208) ? recomp_load64(c, components + 0x200) : 0, player = oot_gear_at(components, 0x360) ? recomp_load64(c, components + 0x358) : 0;
    const uint64_t sword = oot_gear_actor(c, user, 0);
    oot_blade.action = oot_gear_at(components, 0x190) ? recomp_load64(c, components + 0x188) : 0;
    oot_blade.sensor = ours ? oot_blade_sensor(c, actor) : 0;
    oot_blade.guard = (l && left.guard) || (r && right.guard);
    oot_blade.stance = ours && oot_blade.want;
    oot_blade.on = l && (oot_blade.want & 1) && sword;
    oot_blade.quiet = oot_blade.on;
    if (sword != oot_blade.sword) {
        char name[64] = "";
        if (sword) oot_blade_name(c, sword, name);
        oot_blade.kind = NULL, oot_blade.pose_at = 0, oot_blade.stroke.have = 0;
        for (unsigned i = 0; i < sizeof oot_blade_kinds / sizeof *oot_blade_kinds; i++) if (!strcmp(name, oot_blade_kinds[i].name)) oot_blade.kind = &oot_blade_kinds[i];
        if (sword) hos_log("headset: his sword is %s%s", name[0] ? name : "without a name", oot_blade.kind ? "" : ": its blade is not known, so it does not hit by itself");
        oot_blade.sword = sword;
    }
    if (oot_blade.stance && oot_gear_at(player, 0x1550) && oot_blade_f(c, player + 0x1528) < 200) recomp_store32(c, player + 0x1528, 0x43480000u);   /* (200: how long he keeps his weapon out still) */
    if (oot_blade.hit.state == OOT_BLADE_ON) {
        oot_blade.hit.updates++;
        const int open = !oot_blade.hit.target;   /* (nothing touched yet: on for as long as the stroke goes, for what is no actor near him) */
        const char *why = !oot_blade.on ? "no sword in the hand" : gap > 100 * OOT_BLADE_MS ? "Link stood still" : now - oot_blade.weapon_at > 100 * OOT_BLADE_MS ? "the sword stood still" :
                          now - oot_blade.hit.on_at > 300 * OOT_BLADE_MS ? "long enough" : !open && oot_blade.hit.updates >= 3 ? "it has hit" : oot_blade.hit.ended && oot_blade.hit.updates >= (open ? 1 : 2) ? "the hand stopped" : NULL;
        if (why) oot_blade_end(c, why);
    }
    if (oot_blade.hit.state == OOT_BLADE_ASKED) {
        if (!oot_blade.sensor || !oot_blade.on || now - oot_blade.hit.asked_at > 150 * OOT_BLADE_MS) oot_blade_end(c, "too late");
        else {
            oot_blade.hit.type = fabsf(oot_blade.vy) > 1.5f && oot_blade.kind && oot_blade.kind->tip < 1.2f ? 22 : 13;   /* (in the air: his jump's) */
            oot_blade.hit.state = OOT_BLADE_ON, oot_blade.hit.on_at = now, oot_blade.hit.updates = oot_blade.hit.sets = 0, oot_blade.hit.weapon_sensor = 0, oot_blade.live = 1;
        }
    }
    ReleaseSRWLockExclusive(&oot_blade.lock);
    return asked;
}

/* (the sword's own update, under the lock) where it is in the hand, what that strikes, and where it is put: o */
static int oot_blade_weapon(Ctx *c, struct oot_blade_pose *o) {
    struct headset_hold h;
    if (!headset_hold(0, &h)) return 0;
    const int64_t now = hos_now_ns();
    struct oot_blade_pose room, touch = {{0}, {0}};
    memcpy(o->at, h.pos, sizeof o->at), oot_blade_in_hand(h.quat, o->rot), memcpy(room.at, h.room_pos, sizeof room.at), oot_blade_in_hand(h.room_quat, room.rot);
    oot_blade.weapon_at = now;
    const struct oot_blade_kind *w = oot_blade.kind;
    if (!w) return 1;
    float p[3], q[3], axis[3], best = 1e9f;
    for (int k = 0; k < 3; k++) axis[k] = room.rot[3 * k + 2], p[k] = room.at[k] + axis[k] * fminf(w->tip, .6f), q[k] = room.at[k] + axis[k] * w->guard;
    const int began = oot_blade_step(&oot_blade.stroke, p, axis, now) > 0, moving = oot_blade.stroke.active, number = oot_blade.stroke.number;
    const uint64_t held = oot_blade.hit.state != OOT_BLADE_NONE ? oot_blade.hit.target : 0;
    struct oot_blade_target *near_one = NULL;
    int inside = 0;
    for (int i = 0; oot_blade.pose_at && now - oot_blade.pose_at < 100 * OOT_BLADE_MS && i < OOT_BLADE_TARGETS; i++) {
        struct oot_blade_target *t = &oot_blade.target[i];
        if (!t->actor || now - t->seen > 2000 * OOT_BLADE_MS) continue;
        struct oot_blade_pose at;
        const float gap = oot_blade_sweep(w, &oot_blade.pose, o, t->at, &oot_blade_shapes[t->shape], &at);
        if (t->locked) {   /* (struck before: again after the hand was wound up, or for a stroke that began outside it) */
            float far = 0;
            for (int k = 0; k < 3; k++) far += (q[k] - t->hit[k]) * (q[k] - t->hit[k]);
            far = sqrtf(far);
            const int waited = now - t->hit_at >= 250 * OOT_BLADE_MS;
            if (t->armed) { if (far >= .10f && t->actor != held) t->locked = 0; }
            else {
                t->far = fmaxf(t->far, far);
                if (t->far - far >= .03f) t->back = 1;
                if (t->far >= .40f && t->back && waited) t->armed = 1, memcpy(t->hit, q, sizeof t->hit);
            }
            if (t->locked && t->actor != held) {
                t->left = gap > .10f;
                if (t->left && began && waited) t->locked = 0;
                else { inside |= gap <= .10f; continue; }
            }
        }
        if (gap < best) best = gap, touch = at, near_one = t;
    }
    oot_blade.pose = *o, oot_blade.pose_at = now;
    const int touching = near_one && best <= 0;
    if (oot_blade.hit.state != OOT_BLADE_NONE) {
        if (touching && (!oot_blade.hit.target || oot_blade.hit.target == near_one->actor) && best < oot_blade.hit.gap) {
            if (!oot_blade.hit.target) oot_blade.hit.target = near_one->actor, oot_blade.contact_stroke = number, oot_blade.hit.updates = 0, oot_blade.hit.on_at = now, oot_blade.hit.asked_for = 1;
            oot_blade.hit.gap = best, oot_blade.hit.pose = touch;
        }
        if (!moving || number != oot_blade.hit.stroke) oot_blade.hit.ended = 1;
    } else if (moving && oot_blade.contact_stroke != number && (touching || oot_blade.open_stroke != number)) {
        oot_blade.open_stroke = number;
        if (touching || !inside) {   /* (one that began in what was struck last asks for nothing) */
            oot_blade.hit.state = OOT_BLADE_ASKED, oot_blade.hit.stroke = number, oot_blade.hit.ended = 0, oot_blade.hit.asked_at = now, oot_blade.hit.target = touching ? near_one->actor : 0;
            oot_blade.hit.gap = touching ? best : 1e9f, oot_blade.hit.pose = touch, oot_blade.hit.asked_for = touching;
            if (touching) oot_blade.contact_stroke = number;
        }
    }
    if (oot_blade.hit.asked_for && near_one && near_one->actor == oot_blade.hit.target) {   /* (touched just now) */
        static unsigned told;
        oot_blade.hit.asked_for = 0;
        near_one->locked = 1, near_one->left = near_one->back = near_one->armed = 0, near_one->far = 0, near_one->hit_at = now, memcpy(near_one->hit, q, sizeof q);
        memcpy(oot_blade.hit.name, near_one->name, sizeof oot_blade.hit.name), headset_buzz(0);
        if (told++ < 200) hos_log("headset: stroke %d touches %s, %.1f metres a second", number, near_one->name, oot_blade.stroke.speed);
    }
    if (oot_blade.hit.state != OOT_BLADE_NONE && oot_blade.hit.target) *o = oot_blade.hit.pose;
    return 1;
}
/* ---- in every other actor's update */
static void oot_blade_actor(Ctx *c, uint64_t actor) {
    if (!oot_blade.on || !oot_gear_at(actor, 0x340)) return;
    const int64_t now = hos_now_ns();
    if (actor == oot_blade.sword) {
        struct oot_blade_pose o;
        AcquireSRWLockExclusive(&oot_blade.lock);
        const int put = now - oot_blade.link_at < 300 * OOT_BLADE_MS && oot_blade_weapon(c, &o);
        ReleaseSRWLockExclusive(&oot_blade.lock);
        const uint64_t parts = recomp_load64(c, actor + 624), physics = put && oot_gear_at(parts, 88) ? recomp_load64(c, parts + 80) : 0;
        const float at[4] = {o.at[0], o.at[1], o.at[2], 0};
        if (physics >= HOS_HEAP_BASE) oot_blade_call(c, 0x804e6630ULL, physics, at, sizeof at, o.rot, 0, 0, 1);
        return;
    }
    float at[3];
    for (int k = 0; k < 3; k++) at[k] = oot_blade_f(c, actor + 796 + 4 * k);
    const float x = at[0] - oot_blade.link_pos[0], y = at[1] - oot_blade.link_pos[1], z = at[2] - oot_blade.link_pos[2];
    if (!(x * x + z * z < 16) || !(fabsf(y) < 4)) return;
    volatile uint64_t *known = &oot_blade.other[(actor >> 4) % OOT_BLADE_OTHERS];
    if (*known == actor) return;
    AcquireSRWLockExclusive(&oot_blade.lock);
    struct oot_blade_target *t = NULL, *place = NULL;
    for (int i = 0; i < OOT_BLADE_TARGETS && !t; i++) {
        struct oot_blade_target *e = &oot_blade.target[i];
        if (e->actor == actor) t = e;
        else if (!place && (!e->actor || now - e->seen > 2000 * OOT_BLADE_MS)) place = e;
    }
    if (!t) {
        char name[64];
        oot_blade_name(c, actor, name);
        const int shape = oot_blade_shape_of(name);
        if (shape < 0) *known = actor;
        else if (place) t = place, memset(t, 0, sizeof *t), t->actor = actor, t->shape = shape, memcpy(t->name, name, sizeof t->name - 1);
    }
    if (t) t->seen = now, memcpy(t->at, at, sizeof at);
    ReleaseSRWLockExclusive(&oot_blade.lock);
}
