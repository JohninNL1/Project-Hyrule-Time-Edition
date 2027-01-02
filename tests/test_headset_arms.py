#!/usr/bin/env python3
"""gpu/headset/arms.h and arms.cpp: Link's arms at the player's hands, what he holds in them, and what becomes of each piece the game draws: with a skeleton of the test's own, made into a file by
nx2/link_arms.py. HYRULE_ARMS_FILE=<a hyrule_arms.bin of the real game>: that one too."""
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'nx2'), str(ROOT / 'tests')]
import link_arms as la
from test_link_arms import IDENTITY, Maker

CODE = r'''
#include "gpu/headset/arms.h"
#include <cassert>
#include <cstdio>
#include <fstream>
#include <iterator>
using namespace headset;
static double far(const float* a, const float* b) { double s = 0; for (int i = 0; i < 3; i++) s += (a[i] - b[i]) * (a[i] - b[i]); return std::sqrt(s); }
static void at(const float* m, float x, float y, float z, float* p) { for (int r = 0; r < 3; r++) p[r] = m[r * 4] * x + m[r * 4 + 1] * y + m[r * 4 + 2] * z + m[r * 4 + 3]; }
static void quat(float* q, float ax, float ay, float az, float turn) { const float s = std::sin(turn / 2); q[0] = ax * s, q[1] = ay * s, q[2] = az * s, q[3] = std::cos(turn / 2); }
int main(int argc, char** argv) {
    {   // a player's hand: lost, it stays where it was for half a second; a controller that lies on the table is none until it is taken up again or touched
        Reach r; Pose p{{.2f, 1, -.3f}, {0, 0, 0, 1}}; uint64_t t = 1000000; const auto go = [&](int ms, bool seen, bool there = true, bool touched = false) { for (int i = 0; i < ms; i += 10) t += 10000, r.update(there, seen, p, .5f, touched, touched, t); return r.hand.there; };
        assert(!r.hand.there && !go(50, false) && go(10, true) && r.hand.trigger == .5f && r.hand.grip == 0); p.pos[0] = .3f; assert(go(10, true) && r.hand.at.pos[0] == .3f);
        p.pos[0] = 9; assert(go(450, false) && r.hand.at.pos[0] == .3f && !go(100, false)); p.pos[0] = .3f; assert(go(9000, true) && !go(1500, true));
        p.pos[1] += .004f; assert(!go(100, true)); p.pos[1] += .02f; assert(go(10, true)); assert(!go(11000, true) && go(10, true, true, true) && r.hand.grip > 0 && r.hand.grip < 1); assert(go(100, true, true, true) && r.hand.grip == 1);
        assert(go(9000, true) && r.hand.grip == 0); quat(p.quat, 0, 1, 0, .2f); assert(go(9000, true)); assert(!go(10, true, false) && !r.hand.grip); assert(go(10, true));
    }
    for (int file = 1; file < argc; file++) {
        std::ifstream f(argv[file], std::ios::binary); const std::vector<char> b((std::istreambuf_iterator<char>(f)), {});
        const uint8_t* bytes = (const uint8_t*)b.data();
        const bool real = file > 1;
        { Arms none; assert(!none.load(nullptr, 0) && !none.load(bytes, 3) && !none.load(bytes, b.size() - 1) && !none.ready()); std::vector<char> wrong = b; wrong[0] = 'X'; assert(!none.load((const uint8_t*)wrong.data(), wrong.size()));
          for (size_t n = 4; n < b.size(); n += b.size() / 97 + 1) { const std::vector<uint8_t> part(bytes, bytes + n); assert(!none.load(part.data(), n)); }   // (no byte past its end is read)
          wrong = b, wrong.push_back(0); assert(!none.load((const uint8_t*)wrong.data(), wrong.size())); wrong = b, wrong[40] = 5, wrong[41] = wrong[42] = wrong[43] = 0; assert(!none.load((const uint8_t*)wrong.data(), wrong.size())); }   // (a bone that hangs on a later one)
        Arms a; assert(a.load(bytes, b.size()) && a.ready());
        if (!real) { assert(a.mesh(72, 15, 99, 0) == nullptr && a.mesh(72, 14, a.matrices(0), 0) == nullptr); const Arms::Mesh* m = a.mesh(72, 15, a.matrices(0), 0); assert(m && m->model == 0 && m->kept == 6 && a.indices()[m->first] < 6 && a.mesh(72, 15, a.matrices(1), 1)->model == 1);
            assert(a.thing(36, 1) && a.thing(36, 1)->kind == Arms::Sword && !a.thing(36, 2) && a.thing(48, 1)->kind == Arms::Shield && a.thing(60, 1)->kind == Arms::Worn); }
        for (int age = 0; age < 2; age++) for (int side = 0; side < 2; side++) for (float turned : {0.f, 1.1f}) {
            // the player stands somewhere in the world and looks another way; one hand in front, fist with the thumb up
            Stance s; s.age = age; const float c = std::cos(turned), n = std::sin(turned), x = side ? .22f : -.22f;
            s.head.pos[0] = 100, s.head.pos[1] = 21.5f, s.head.pos[2] = -40; quat(s.head.quat, 0, 1, 0, turned);
            const auto world = [&](float px, float py, float pz, float* p) { p[0] = 100 + c * px + n * pz, p[1] = 21.5f + py, p[2] = -40 - n * px + c * pz; };
            world(x, -.3f, -.35f, s.hand[side].at.pos); float up[4], turn[4]; quat(up, 1, 0, 0, 1.5707963f), quat(turn, 0, 1, 0, turned); s.hand[side].there = true;
            s.hand[side].at.quat[0] = turn[3] * up[0], s.hand[side].at.quat[1] = turn[1] * up[3], s.hand[side].at.quat[2] = -turn[1] * up[0], s.hand[side].at.quat[3] = turn[3] * up[3];   // (-z to the ceiling)
            Posed p; a.pose(s, &p); assert(p.hand[side] && !p.hand[1 - side] && p.age == age);
            float shoulder[12], elbow[12], wrist[12], palm[3], m[3], ahead[3], thumb[3];
            const char* const S = side ? "_R" : "_L"; const auto bone = [&](const std::string& name, float* o) { assert(a.bone(p, name + S, o)); };
            bone("Arm_1", shoulder), bone("Arm_2", elbow), bone("Wrist", wrist);
            const auto place = [](const float* q, float* o) { o[0] = q[3], o[1] = q[7], o[2] = q[11]; };
            float w[3], e[3], h[3]; place(wrist, w), place(elbow, e), place(shoulder, h);
            float middle[12], little[12], fore[12]; bone("Finger_C_1", middle), bone("Finger_E_1", little), bone("Finger_B_1", fore);
            place(middle, m); for (int i = 0; i < 3; i++) palm[i] = w[i] + .62f * (m[i] - w[i]);
            assert(far(palm, s.hand[side].at.pos) < 2e-3);                                        // (the grip is in the middle of the palm)
            world(0, 0, -1, ahead); for (int i = 0; i < 3; i++) ahead[i] -= s.head.pos[i];
            float k = 0; for (int i = 0; i < 3; i++) k += (m[i] - w[i]) * ahead[i]; assert(k > .9f * far(m, w));   // (the fingers' roots are ahead of the wrist)
            place(fore, thumb), place(little, m); assert(thumb[1] - m[1] > .8f * far(thumb, m));     // (and the thumb's side is up)
            const double upper = far(h, e), lower = far(e, w); assert(std::fabs(upper + lower - .5) < 2e-3);   // (an arm of the player's length)
            assert(e[1] < .5f * (h[1] + w[1]) && far(h, w) < upper + lower);                     // (the elbow hangs)
            float beside[3]; world(side ? 1 : -1, 0, 0, beside); k = 0; for (int i = 0; i < 3; i++) k += (h[i] - s.head.pos[i]) * (beside[i] - s.head.pos[i]); assert(k > .1f && k < .25f && h[1] < s.head.pos[1] - .1f);   // (his own shoulder)
            // the block of a piece: a point of the arm at rest goes with its bone; the offset is taken off; the other arm is nothing, out of sight
            const float off[3] = {64, 0, -32}; std::vector<float> in(a.matrices(age) * 12, 7.f), out(in.size(), 0.f);
            assert(!a.write(p, age, off, out.data(), a.matrices(age) - 1) && a.write(p, age, off, out.data(), a.matrices(age)));
            float rest[12], mine[3], want[3]; int matrix = a.matrix_of(age, std::string("Wrist") + S); assert(matrix >= 0 && a.rest(age, std::string("Wrist") + S, rest));
            at(&out[matrix * 12], rest[3], rest[7], rest[11], mine); for (int i = 0; i < 3; i++) want[i] = w[i] - off[i]; assert(far(mine, want) < 1e-3);
            matrix = a.matrix_of(age, std::string("Wrist") + (side ? "_L" : "_R")); at(&out[matrix * 12], 0, 0, 0, mine), at(&out[matrix * 12], 1, 2, 3, want); assert(far(mine, want) < 1e-6);
            for (float v : out) assert(std::isfinite(v) && v != 7.f);
            // what he holds: the blade comes out of the fist on the thumb's side, its handle in the palm; all matrices of a thing move as one
            const Arms::Thing* sword = real ? a.thing(86880, 1) : a.thing(36, 1); assert(sword);
            float game[24] = {0, 0, 1, 3, 1, 0, 0, 4, 0, 1, 0, 5, 0, 0, 1, 3.5f, 1, 0, 0, 4, 0, 1, 0, 5}, put[24]; assert(a.put(p, *sword, side, off, game, put, 1)); assert(!a.put(p, *sword, 1 - side, off, game, put, 1));
            const double size = std::sqrt(put[2] * put[2] + put[6] * put[6] + put[10] * put[10]); assert(put[6] > .9 * size && std::fabs(size - p.size) < 1e-3);   // (its own z)
            { float handle[3], hand[3]; at(put, 0, 0, -.204f, handle); for (int i = 0; i < 3; i++) hand[i] = s.hand[side].at.pos[i] - off[i]; if (real) assert(far(handle, hand) < .05 * p.size); }
            assert(a.put(p, *sword, side, off, game, put, 2)); float one[3], two[3]; at(put, 0, 0, 0, one), at(put + 12, 0, 0, 0, two); assert(std::fabs(far(one, two) - .5 * p.size) < 1e-3);
            // closing the hand bends the fingers; too far away the hand is still where the player's is
            Stance fist = s; fist.hand[side].grip = fist.hand[side].trigger = 1; Posed q; a.pose(fist, &q); float tip[12], open[12]; assert(a.bone(q, std::string("Finger_C_3") + S, tip) && a.bone(p, std::string("Finger_C_3") + S, open)); float t[3], o[3]; place(tip, t), place(open, o); assert(far(t, w) < far(o, w) - .005);
            const float inward[3] = {side ? -1.f : 1.f, 0, 0}; float to[3]; rotate(s.hand[side].at.quat, inward, to); k = 0; for (int i = 0; i < 3; i++) k += (t[i] - o[i]) * to[i]; assert(k > .01f);   // (to the palm)
            assert(a.bone(q, std::string("Finger_A_3") + S, tip) && a.bone(p, std::string("Finger_A_3") + S, open)); place(tip, t), place(open, o); assert(far(t, o) > .003);
            Stance away = s; world(x, -.3f, -2.5f, away.hand[side].at.pos); a.pose(away, &q); assert(a.bone(q, std::string("Wrist") + S, wrist) && a.bone(q, std::string("Finger_C_1") + S, middle)); place(wrist, w), place(middle, m); for (int i = 0; i < 3; i++) palm[i] = w[i] + .62f * (m[i] - w[i]); assert(far(palm, away.hand[side].at.pos) < 5e-3);
            assert(a.bone(q, std::string("Arm_1") + S, shoulder) && a.bone(q, std::string("Arm_2") + S, elbow)); place(shoulder, h), place(elbow, e); assert(std::fabs(far(h, e) + far(e, w) - far(h, w)) < .02 && far(h, w) < .7 && std::fabs(far(h, e) / far(e, w) - upper / lower) < .01);   // (a straight arm, no longer than that)
            // a hand on the shoulder, and numbers that are none
            Stance close = s; std::copy(h, h + 3, close.hand[side].at.pos); a.pose(close, &q); assert(q.hand[side] && a.bone(q, std::string("Arm_2") + S, elbow)); for (float v : elbow) assert(std::isfinite(v));
            Stance bad = s; bad.hand[side].at.pos[1] = NAN; a.pose(bad, &q); assert(!q.hand[side]);
        }
        if (real) printf("the real file: ok\n");
    }
    puts("arms: ok"); return 0;
}
'''

PIECES = r"""
#include "gpu/headset/arms.h"
#include "gpu/headset/world.h"
#include <cassert>
#include <cstdio>
#include <cstring>
using namespace headset;
extern "C" void ps5xr_log(const char*, ...) {}
static Sample now_; static bool same = true;
namespace headset { bool find(const float*, const float*, Sample* s) { *s = now_; return same; } bool first_arms() { return now_.arms; } }
int main(int, char** v) {
    Piece p; std::vector<float> rows; float proj[16]{}, vp[16]{1}, place[3] = {50, 20, 30}, game[24] = {1, 0, 0, .2f, 0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 0, .2f, 0, 1, 0, 1, 0, 0, 1, 0};
    PieceAsked a{72, 15, 0, 7, proj, vp, place, game};
    assert(!arms_load("/nowhere") && !arms_may(72, 48, 0)); assert(arms_load(v[1]) && arms_rows(0) > 1); const uint32_t n = a.matrices = arms_rows(0);
    // only what may be his or what he holds is looked at further: by the bytes of its points, or by a palette as large as his
    assert(!arms_may(72, n * 48, 0)); now_.arms = true; std::copy(place, place + 3, now_.feet); now_.stance.head.pos[1] = 21; for (int i = 0; i < 2; i++) now_.stance.hand[i].there = true, now_.stance.hand[i].at.pos[0] = i ? .2f : -.2f, now_.stance.hand[i].at.pos[1] = 20.7f, now_.stance.hand[i].at.pos[2] = -.3f;
    assert(arms_may(72, 0, n * 48) && arms_may(36, 48, 0) && arms_may(5555, n * 48, 0) && arms_may(5555, 7, n * 48) && !arms_may(5555, 48, 0));
    // a piece with a part of his arms: that part, by his bones at the player's hands; the same ones for every pass of a frame, though the hand has gone on
    p = arms_piece(a, rows); assert(p.what == Piece::Ours && p.kept == 6 && arms_indices(nullptr)[p.first] < 6 && rows.size() == n * 12); const std::vector<float> was = rows; const uint64_t serial = p.serial;
    now_.stance.hand[1].at.pos[1] += .1f; p = arms_piece(a, rows); assert(p.serial == serial && rows == was); a.frame++; p = arms_piece(a, rows); assert(p.serial != serial && rows != was);
    { const uint64_t one = p.serial; vp[3] = .5f; p = arms_piece(a, rows); assert(p.serial != one); }   // (another camera in the same frame)
    a.points = 108, a.count = 3, p = arms_piece(a, rows); assert(p.what == Piece::None); a.count = 15;                      // (a piece of him without any of his arms)
    // one the list has not, with his bones: left out too. Somebody else's: as it is
    a.points = 5555; assert(arms_piece(a, rows).what == Piece::None); a.matrices = n + 1; assert(arms_piece(a, rows).what == Piece::As); a.points = 72, a.matrices = n;
    // the sword: in the left hand while it is drawn, else not seen; the shield in the right one; what he wears: not seen
    const auto thing = [&](uint64_t points, uint32_t drawn) { a.points = points, a.matrices = 1, a.count = 3, now_.drawn = drawn, a.frame++; return arms_piece(a, rows).what; };
    assert(thing(48, 16) == Piece::Ours && rows.size() == 12); const float right = rows[3]; assert(thing(36, 1) == Piece::Ours && rows[3] < right - .2f);
    assert(thing(36, 0) == Piece::None && thing(36, 2) == Piece::None && thing(48, 1) == Piece::None && thing(60, 17) == Piece::None);
    // the Hylian Shield is on the child's back, in the adult's hand
    assert(thing(138320, 16) == Piece::None); now_.stance.age = 1; assert(thing(138320, 16) == Piece::Ours); now_.stance.age = 0;
    // a stick held like one, by the bit of what is in his hands; lying about, it is the game's
    assert(thing(84, 2) == Piece::Ours && thing(84, 1) == Piece::As);
    // a slingshot or a bow in the left hand, by the bit of what he shoots with; the ocarina at his belt is not seen, but for the notes he plays on it
    assert(thing(108, 8) == Piece::Ours && rows[3] < right - .2f && thing(108, 2) == Piece::As && thing(120, 0) == Piece::None && thing(120, 1u << 31) == Piece::As);
    // no hand of the player's is followed (they play with a DualSense): his forearms and what he holds as the game moves them, and still nothing else of him
    now_.stance.hand[0].there = now_.stance.hand[1].there = false; assert(thing(36, 1) == Piece::As && thing(48, 16) == Piece::As && thing(108, 8) == Piece::As && thing(36, 0) == Piece::None && thing(48, 1) == Piece::None && thing(60, 0) == Piece::None);
    a.points = 72, a.matrices = n, a.count = 15, p = arms_piece(a, rows); assert(p.what == Piece::Part && p.kept == 6 && rows.empty()); a.points = 108, a.count = 3; assert(arms_piece(a, rows).what == Piece::None); now_.stance.hand[0].there = now_.stance.hand[1].there = true;
    // that hand is not followed: nothing of it. What is drawn is his to the end of an arm; one in a shop beside him: the game's
    now_.stance.hand[0].there = false; assert(thing(36, 1) == Piece::None && thing(48, 16) == Piece::Ours); now_.stance.hand[0].there = true; game[3] = 1.1f; assert(thing(36, 1) == Piece::Ours && thing(36, 0) == Piece::As); game[3] = 1.5f; assert(thing(36, 1) == Piece::As && thing(36, 0) == Piece::As); game[3] = .2f;
    // not from his eyes, or a picture of another camera: as the game has it
    now_.arms = false; assert(thing(36, 1) == Piece::As); now_.arms = true; same = false; assert(thing(36, 1) == Piece::As); same = true; assert(thing(36, 1) == Piece::Ours);
    puts("pieces: ok"); return 0;
}
"""


def full_link(upper):
    """A figure built as Link is: the arms hang at 45 degrees, the palms to his legs"""
    bones = [('Root', -1, IDENTITY, (0, 0, 0), ''), ('Waist', 0, IDENTITY, (0, .6, 0), 'smooth'), ('Neck', 1, IDENTITY, (0, .3, 0), 'smooth'), ('Head', 2, IDENTITY, (0, .1, 0), 'rigid')]
    q = math.pi / 2
    for side, x in (('L', 1), ('R', -1)):
        first = len(bones)
        bones += [('Clavicle_' + side, 1, IDENTITY, (.03 * x, .28, 0), 'smooth'), ('Arm_1_' + side, first, (0, 0, -.75 * math.pi * x), (.1 * x, 0, 0), 'smooth'),   # (its own y goes down the arm)
                  ('Arm_2_' + side, first + 1, IDENTITY, (0, upper, 0), 'smooth'), ('Ph_Wrist_Assist_A_' + side, first + 2, IDENTITY, (0, upper / 2, 0), 'smooth'), ('Wrist_' + side, first + 2, IDENTITY, (0, upper, 0), 'smooth'),
                  ('Weapon_' + side, first + 4, (0, 0, .75 * math.pi * x), (0, .07, 0), '')]
        wrist = first + 4
        for letter, z in zip('ABCDE', (.03, .025, .01, -.01, -.025)):
            at = len(bones)
            bones += [('Finger_%s_1_%s' % (letter, side), wrist, IDENTITY, (0, .07 if letter != 'A' else .02, z), 'smooth'), ('Finger_%s_2_%s' % (letter, side), at, IDENTITY, (0, .03, 0), 'smooth'),
                      ('Finger_%s_3_%s' % (letter, side), at + 1, IDENTITY, (0, .02, 0), 'smooth')]
    return bones


def file_of_its_own():
    ages = []
    for upper in (.13, .24):
        bones = full_link(upper)
        smooth = [b[0] for b in bones if b[4] == 'smooth']
        arm, waist = smooth.index('Arm_2_L'), smooth.index('Waist')
        points = [(0, 0, 0, [arm], [1])] * 3 + [(2, 0, 0, [waist], [1])] * 3
        ages.append(la.Model(Maker().make(bones, [(points, [0, 1, 2, 0, 1, 3, 2, 1, 0, 4, 1, 2, 5, 1, 2], 2), ([(0, 0, 0, [waist], [1])] * 9, [0, 1, 2], 2)])))
    def thing(n):
        return la.Model(Maker().make([('Root', -1, IDENTITY, (0, 0, 0), ''), ('Skl_Root', 0, IDENTITY, (0, 0, .2), 'rigid')], [([(0, 0, 0, [0], [1])] * n, [0, 1, 2], 1)]))
    hylian = thing(8)
    hylian.sizes = lambda: [138320]
    return la.pack(ages, [], [(hylian, 'shield', (0, 0, 0)), (thing(3), 'sword', (0, 0, 0)), (thing(4), 'shield', (0, 0, 0)), (thing(5), 'worn', (0, 0, 0)), (thing(7), 'held', (0, 0, 0)), (thing(9), 'ranged', (0, 0, 0)), (thing(10), 'ocarina', (0, 0, 0))])


def main():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'arms.bin').write_bytes(file_of_its_own()), (Path(d) / 't.cpp').write_text(CODE), (Path(d) / 'p.cpp').write_text(PIECES)
        cxx = shutil.which('clang++') or shutil.which('g++')
        subprocess.run([cxx, '-std=c++20', '-g', '-O1', '-Wall', '-Wno-misleading-indentation', '-Wno-unused-value', '-fsanitize=address,undefined', '-iquote', str(ROOT), str(Path(d) / 't.cpp'), '-o', str(Path(d) / 't')], check=True)
        real = os.environ.get('HYRULE_ARMS_FILE')
        print(subprocess.run([str(Path(d) / 't'), str(Path(d) / 'arms.bin')] + ([real] if real else []), check=True, stdout=subprocess.PIPE, text=True, timeout=120).stdout.strip())
        subprocess.run([cxx, '-std=c++20', '-g', '-O1', '-Wall', '-Wno-misleading-indentation', '-Wno-unused-value', '-DHYRULE_HEADSET', '-fsanitize=address,undefined', '-iquote', str(ROOT), str(Path(d) / 'p.cpp'), str(ROOT / 'gpu/headset/arms.cpp'),
                        '-o', str(Path(d) / 'p')], check=True)
        print(subprocess.run([str(Path(d) / 'p'), str(Path(d) / 'arms.bin')], check=True, stdout=subprocess.PIPE, text=True, timeout=120).stdout.strip())
    print("PASS: Link's arms at the player's hands, the elbow, the fingers, and the sword in the fist")


if __name__ == '__main__':
    main()
