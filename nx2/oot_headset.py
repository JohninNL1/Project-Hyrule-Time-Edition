#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""(hyrule) First person in the PS VR2, inside the game: C calls after fourteen of its instructions, into host/oot_blade.h (the sword in the player's hand),
host/oot_aim.h (what Link shoots and throws) and host/oot_near.h (what is close to his eyes). Each looks at hos_headset_inside first, which host/hos_main.c
keeps 0 without the headset: then the game does just what it did. The places are after LongshotVR's vr/vr_game_hooks.py and vr/items/bow/vr_bow_patch.py
(GPL-3.0, SqueezyLemonade), each found with its game running; the words are of the game 1.1.1, and at another one the place is left out.

Offsets are into main, as in nx2/oot_wide.py."""
MAIN = 0x80020000


def call(name, more=""):
    return ("{ extern volatile int hos_headset_inside; if (hos_headset_inside) { extern void %s(Ctx *c%s); %s(c%s); } }   /* (nx2/oot_headset.py) */"
            % (name, ", uint64_t x, int phase" if more else "", name, more))


SITES = (
    (0xc08f0, 0xd503237f, call("hos_oot_blade_request")),         # his AI asks an action of him: x0 his action part, x1 the request (entry of f_800e08f0)
    (0x2b435b0, 0xd503237f, call("hos_oot_blade_selector")),      # what his hands do is chosen: x0 the selector (entry of f_82b635b0)
    (0x2ea3ef0, 0xd503237f, call("hos_oot_blade_calc")),          # the attacks of an actor are set up, before they are tested: x0 its SensorHit (entry of f_82ec3ef0)
    (0x2dff2d0, 0xd503237f, call("hos_oot_shot", ", c->x[0], 0")),     # something is shot: x0 the shooter's part (entry of f_82e1f2d0)
    (0x2e035f0, 0x394073a8, call("hos_oot_shot", ", c->x[19], 1")),    # its start, speed and target are there: x19
    (0x2e036d0, 0x52832c08, call("hos_oot_shot", ", c->x[19], 2")),    # and again, for what flies
    (0x60a074, 0x79412a68, call("hos_oot_hook_query")),           # the hookshot's line, as it is copied into his aim: x19 the object that checks it
    (0x2fec420, 0x1e2a3842, call("hos_oot_hook_aim")),            # in that object's update: s11, s12, s10 where the line starts, s0 to s2 its way
    (0x2fed8a4, 0x2d150a61, call("hos_oot_hook_start")),          # and where it is drawn from, just stored at x19+164
    (0x2a0b2a8, 0x91008260, call("hos_oot_boomerang")),           # what flies asks for its target: x21 the actor, the place at sp+0x14
    (0x33b674, 0xbd024e60, call("hos_oot_cull_view")),            # a camera's planes are ready: x19
    (0x7f47c, 0xbd41c923, call("hos_oot_near_test")),             # a model against the near plane: s3 its distance, s1 the model's, x19 the model, x25 its ball
    (0x7df54, 0xbd41c923, call("hos_oot_near_test")),             # the same, for those drawn in numbers
    (0x2dfe260, 0xd503237f, call("hos_oot_gear_visible")),        # a piece of somebody's equipment is shown or hidden: x0 whose, x1 the flag, x2 the place
)


def install(lifter, img):
    """The sites into lifter.after, behind what another patch has at the same place; a site whose word differs (another game version) is left out"""
    n = 0
    for off, word, text in SITES:
        pc = MAIN + off
        try:
            have = img.word(pc)
        except Exception:
            have = None
        if have != word:
            print("headset: main+%#x holds %s, not %08x: left out" % (off, "?" if have is None else "%08x" % have, word))
            continue
        lifter.after[pc] = lifter.after[pc] + "\n    " + text if pc in lifter.after else text
        n += 1
    print("headset: %d of %d sites" % (n, len(SITES)))
    return n
