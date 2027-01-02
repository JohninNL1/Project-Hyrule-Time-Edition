#!/usr/bin/env python3
"""nx2/link_arms.py: which of Link's triangles are his arms, and how each bone matrix of his models follows his skeleton: with small models of
the test's own in the game's file format. Nothing of the game is needed."""
import math
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nx2'))
import link_arms as la

IDENTITY = (0., 0., 0.)


class Maker:
    """A model file: bones (name, parent, angles, place, kind), pieces (vertices, triangles, influences)"""

    def __init__(self):
        self.d = bytearray(0x200)
        self.names = {}

    def room(self, n, align=8):
        while len(self.d) % align:
            self.d.append(0)
        at = len(self.d)
        self.d += bytes(n)
        return at

    def name(self, text):
        if text not in self.names:
            raw = text.encode()
            at = self.room(len(raw) + 3)
            struct.pack_into('<H', self.d, at, len(raw))
            self.d[at + 2:at + 2 + len(raw)] = raw
            self.names[text] = at
        return self.names[text]

    def put(self, form, at, *values):
        struct.pack_into('<' + form, self.d, at, *values)

    def make(self, bones, pieces):
        self.d[:4] = b'FRES'
        self.put('I', 8, 0xa0400)
        fmdl, fskl, pool = self.room(0x78), self.room(0x48), self.room(0x10)
        self.put('Q', 0x28, fmdl), self.put('Q', 0xb0, pool)
        self.d[fmdl:fmdl + 4], self.d[fskl:fskl + 4] = b'FMDL', b'FSKL'
        at = self.room(0x58 * len(bones))
        smooth = [i for i, b in enumerate(bones) if b[4] == 'smooth']
        rigid = [i for i, b in enumerate(bones) if b[4] == 'rigid']
        for i, (name, parent, turn, place, kind) in enumerate(bones):
            b = at + i * 0x58
            self.put('Q', b, self.name(name))
            self.put('Hhhh', b + 0x20, i, parent, smooth.index(i) if i in smooth else -1, rigid.index(i) if i in rigid else -1)
            self.put('3f', b + 0x30, 1, 1, 1), self.put('4f', b + 0x3c, *turn, 1), self.put('3f', b + 0x4c, *place)
        table = self.room(2 * len(bones) + 8)
        self.put('%dH' % len(smooth + rigid), table, *(smooth + rigid))
        self.put('QQQ', fskl + 0x10, at, table, 0), self.put('HHH', fskl + 0x38, len(bones), len(smooth), len(rigid))
        shapes, streams = self.room(0x60 * len(pieces)), self.room(0x58 * len(pieces))
        self.put('QQQ', fmdl + 0x18, fskl, streams, shapes), self.put('HH', fmdl + 0x68, len(pieces), len(pieces))
        data = []
        for p, (points, triangles, skin) in enumerate(pieces):   # points: (x, y, z, joints, weights)
            sh, vt = shapes + p * 0x60, streams + p * 0x58
            self.d[sh:sh + 4], self.d[vt:vt + 4] = b'FSHP', b'FVTX'
            attributes = [('_p0', 5 | 0x18 << 8, 0, 0)] + ([('_i0', 3 | 0x0b << 8, 0, 1)] if skin else []) + ([('_w0', 1 | 0x0b << 8, 4, 1)] if skin > 1 else [])
            sizes = [12 * len(points), 8 * len(points)][:2 if skin else 1]
            a, s, t, m = self.room(0x10 * len(attributes)), self.room(0x20), self.room(0x20), self.room(0x38)
            for k, (name, form, offset, buffer) in enumerate(attributes):
                self.put('QIHH', a + k * 0x10, self.name(name), form, offset, buffer)
            for k, n in enumerate(sizes):
                self.put('I', s + k * 0x10, n), self.put('I', t + k * 0x10, n // len(points))
            self.put('QQ', sh + 8, self.name('piece%d' % p), vt), self.put('Q', sh + 0x18, m), self.put('H', sh + 0x54, 0), self.put('BB', sh + 0x5a, skin, 1)
            self.put('Q', vt + 8, a), self.put('QQ', vt + 0x30, s, t), self.put('BB', vt + 0x4c, len(attributes), len(sizes)), self.put('I', vt + 0x50, len(points))
            data.append((vt, m, points, triangles, skin))
        base = self.room(0, 0x10)
        self.put('Q', pool + 8, base)
        for vt, m, points, triangles, skin in data:
            at = self.room(12 * len(points))
            self.put('I', vt + 0x48, at - base)
            for v, q in enumerate(points):
                self.put('3f', at + 12 * v, *q[:3])
            if skin:
                at = self.room(8 * len(points))
                for v, q in enumerate(points):
                    joints, weights = (list(q[3]) + [0] * 4)[:4], ([round(255 * w) for w in q[4]] + [0] * 4)[:4]
                    self.put('4B4B', at + 8 * v, *joints, *weights)
            at = self.room(2 * len(triangles))
            self.put('%dH' % len(triangles), at, *triangles)
            self.put('IIIII', m + 0x20, at - base, 3, 1, len(triangles), 0)
        return bytes(self.d)


def near(a, b, e=1e-5):
    assert len(a) == len(b) and all(abs(x - y) < e for x, y in zip(a, b)), (a, b)


def link_bones(arm):
    q = math.pi / 2
    bones = [('Root', -1, IDENTITY, (0, 0, 0), ''), ('Waist', 0, (0, .3, 0), (0, 1, 0), 'smooth'), ('Head', 1, IDENTITY, (0, .5, 0), 'rigid')]
    for side, x in (('L', 1), ('R', -1)):
        first = len(bones)
        bones += [('Clavicle_' + side, 1, IDENTITY, (.05 * x, .3, 0), 'smooth'), ('Arm_1_' + side, first, (0, 0, -q * x), (.1 * x, 0, 0), 'smooth'),
                  ('Arm_2_' + side, first + 1, IDENTITY, (0, arm, 0), 'smooth'), ('Wrist_' + side, first + 2, (q, 0, 0), (0, arm, 0), 'smooth'),
                  ('Weapon_' + side, first + 3, (0, .2 * x, 0), (.01, .02, .03), '')]
    return bones


def from_the_game():
    """Out of the player's own game file once; again when that is another or this script changed; a failure leaves no half file"""
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        assets, log, nup = work / 'assets', work / 'asked', work / 'nup.py'
        nup.write_text(f"""import sys
from pathlib import Path
a = sys.argv; out = Path(a[a.index('--extract') + 1]); open({str(log)!r}, 'a').write(' '.join(a[1:]) + '\\n')
(out / 'Game [v1]' / 'romfs').mkdir(parents=True); (out / 'Game [v1]' / 'romfs_zstd_heads.txt').write_text('head\\n' + 'bad\\n' * ('broken' in a[1]))
""")
        made = []
        la.make, was = (lambda romfs, out: (made.append(Path(romfs)), Path(romfs).is_dir() or 1 / 0, Path(out).write_bytes(b'arms'))), la.make
        try:
            for mark, game, times in (('one', 'my game.nup', 1), ('one', 'my game.nup', 1), ('two', 'my game.nup', 2)):
                la.of_game(work / game, assets, mark, nup=nup)
                assert len(made) == times and (assets / 'hyrule_arms.bin').read_bytes() == b'arms' and [p.name for p in assets.iterdir() if p.is_dir()] == []
            asked = log.read_text().splitlines()[0]
            assert all(x in asked for x in ('Model/Weapon_Range_SlingShot.Weapon_Range_SlingShot.bfres.zs', 'Model/Item_Hookshot.Item_Hookshot_Body.bfres.zs', 'Model/Armor_Child_Mask_Keaton.Armor_Child_Mask_Keaton.bfres.zs'))
            assert '--only romfs' in asked and 'Pack/ZsDic.pack.zs' in asked and 'Model/Player_Child.Player_Child.bfres.zs,' in asked and 'Model/Weapon_Sword_Biggoron.Weapon_Sword_BrokenBiggoron.bfres.zs' in asked
            try:
                la.of_game(work / 'broken.nup', assets, 'three', nup=nup)
            except ValueError as e:
                assert 'hashes' in str(e)
            else:
                raise AssertionError('a damaged game file was taken')
            assert not (assets / 'hyrule_arms.bin').exists() and len(made) == 2
        finally:
            la.make = was
    # both builders ask for it, go on without it, and put it in the title's folder
    linux, windows = (ROOT / 'ps5/build_linux.sh').read_text(), (ROOT / 'ps5/win_build.py').read_text()
    for text in (linux, windows):
        assert text.index('nx2/prompt_assets.py') < text.index('nx2/link_arms.py') < text.index('the title folder') < text.rindex('hyrule_arms.bin') and '--mark' in text


def main():
    from_the_game()
    # a skeleton's places, a model of his own, and one he wears with a bone of its own on his arm
    bones = link_bones(.25)
    smooth = [b[0] for b in bones if b[4] == 'smooth']
    arm, wrist, above, other = (smooth.index(n) for n in ('Arm_2_L', 'Wrist_L', 'Arm_1_L', 'Arm_2_R'))
    points = [(0, 0, 0, [arm], [1]), (1, 0, 0, [arm, wrist], [.3, .7]), (0, 1, 0, [arm, above], [.6, .4]), (1, 1, 0, [arm, above], [.4, .6]), (2, 0, 0, [above], [1]), (3, 0, 0, [arm, other], [.4, .4])]
    skin = (points, [0, 1, 2, 0, 1, 3, 2, 1, 0, 4, 1, 2, 5, 1, 2], 2)
    link = la.Model(Maker().make(bones, [skin, ([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [0, 1, 2], 0)]))
    assert [b.name for b in link.bones] == [b[0] for b in bones] and link.matrices == [(i, True) for i, b in enumerate(bones) if b[4] == 'smooth'] + [(2, False)]
    place = {b.name: b.rest for b in link.bones}
    near([place['Wrist_L'][k] for k in (3, 7, 11)], la.point(place['Waist'], (.05 + .1 + .5, .3, 0)))   # (the arm is stretched to the side)
    kept = [p.kept for p in la.pieces(link, 0)]
    assert kept == [[0, 1, 2, 2, 1, 0], []], kept                                            # (most of each corner is that forearm's and its hand's: not the upper arm, the shoulder or the body)
    ages = [la.skeleton(link), la.skeleton(link)]
    for row, (bone, is_smooth) in zip(la.follow(link, ages[0]), link.matrices):              # (at rest: each matrix is none, or the place of a rigid bone)
        assert row[0] == bone
        near(la.mul(link.bones[bone].rest, row[1]), la.IDENTITY if is_smooth else link.bones[bone].rest)
    worn = [('Root', -1, IDENTITY, (0, 0, 0), ''), ('Arm_2_L', 0, (0, 0, 1.), (4, 5, 6), 'smooth'), ('Wrist_L', 1, (math.pi / 2, 0, 0), (0, .25, 0), 'rigid'), ('Sleeve', 1, IDENTITY, (0, .1, .1), 'smooth')]
    worn = la.Model(Maker().make(worn, [([(0, 0, 0, [0], [1]), (1, 0, 0, [1], [1]), (0, 1, 0, [1], [1])], [0, 1, 2], 1)]))
    rows = la.follow(worn, ages[0])
    assert [bones[r[0]][0] for r in rows] == ['Arm_2_L', 'Arm_2_L', 'Wrist_L'], rows          # (the sleeve's own bone goes with the one it hangs from)
    near(la.mul(worn.bones[1].rest, rows[1][1]), la.IDENTITY)
    near(rows[2][1], la.IDENTITY)                                                            # (another pose at rest than his: his bone's place is what counts)
    assert [p.kept for p in la.pieces(worn, 0)] == [[0, 1, 2]]

    # a sword and a shield in either hand: the game's own place for the sword, and its mirror image
    left, right = la.sockets(ages[0], 'sword')
    near(la.mul(place['Wrist_L'], left), place['Weapon_L'])
    both = [la.mul(place['Wrist_' + s], m) for s, m in (('L', left), ('R', right))]
    turned = la.rows_of([[math.cos(.3), 0, math.sin(.3)], [0, 1, 0], [-math.sin(.3), 0, math.cos(.3)]], (0, 1, 0))   # (his waist's turn: the mirror is the model's own x)
    a, b = both
    near(b, la.mirrored(a))
    assert abs(la.det(b) - 1) < 1e-5 and turned
    left, right = la.sockets(ages[0], 'shield')
    near(la.mul(place['Wrist_R'], right), la.mul(la.mirrored(place['Weapon_L']), la.HALF_TURN))
    near(la.mul(place['Wrist_L'], left), la.mirrored(la.mul(place['Wrist_R'], right)))

    # the file, and what it refuses
    sword = la.Model(Maker().make([('Root', -1, IDENTITY, (0, 0, 0), ''), ('Skl_Root', 0, IDENTITY, (0, 0, .2), 'rigid')], [([(0, 0, 0, [0], [1])] * 3, [0, 1, 2], 1)]))
    blob = la.pack([link, link], [(worn, 1)], [(sword, 'sword', (0, 0, 0))])
    assert blob[:4] == la.MAGIC
    n_bones = struct.unpack_from('<I', blob, 4)[0]
    assert n_bones == len(bones) and struct.unpack_from('<32s', blob, 8)[0].rstrip(b'\0') == b'Root'
    ages_read, models, meshes, things = la.unpack(blob)
    assert len(ages_read) == 2 and [m[0] for m in models] == [0, 1, 1] and [len(m[1]) for m in models] == [len(link.matrices)] * 2 + [3]
    assert [(m[0], m[1], m[2], len(m[3])) for m in meshes] == [(0, 72, 15, 6), (0, 36, 3, 0), (1, 72, 15, 6), (1, 36, 3, 0), (2, 36, 3, 3)], meshes
    assert [(t[0], t[1], t[2], t[3]) for t in things] == [(36, 1, la.KINDS['sword'], 0)]
    near(things[0][4][0][0], la.mul(la.sockets(ages[0], 'sword')[0], (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, .2)))
    near(things[0][4][1][1], la.mul(la.sockets(ages[0], 'sword')[1], (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, .2)))
    # what he shoots and throws with is in his left hand too; what only hangs on him may be missing from a game
    assert [(n, k) for n, k, _ in la.THINGS if k == 'ranged'] == [('Weapon_Range_SlingShot', 'ranged'), ('Weapon_Range_Bow', 'ranged')] and {'Item_Hookshot.Item_Hookshot_Body', 'Item_Boomerang'} <= {n for n, k, _ in la.THINGS if k == 'held'}
    assert la.MAGIC == b'HYA2' and la.sockets(ages[0], 'ranged') == la.sockets(ages[0], 'sword') and all(k in ('worn', 'ocarina') for _, k in la.HUNG) and len({la.file_of(n) for n, *_ in la.THINGS + la.HUNG}) == len(la.THINGS + la.HUNG)
    for bad in (b'', b'FRES' + bytes(0x200), bytes(0x400)):
        try:
            la.Model(bad)
        except ValueError:
            continue
        raise AssertionError('an unreadable model was taken')
    with tempfile.TemporaryDirectory() as d:   # (a game without one of them: said, and no file)
        try:
            la.make(Path(d), Path(d) / 'arms.bin')
        except (ValueError, OSError):
            pass
        else:
            raise AssertionError('made of nothing')
        assert not (Path(d) / 'arms.bin').exists()
    print("PASS: Link's arms: his bones, the triangles that are his arms, what he wears on them, and the sword and shield in either hand")


if __name__ == '__main__':
    main()
