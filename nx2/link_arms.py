#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Link's arms for first person in the PS VR2 (gpu/headset/arms.h), from the player's own game: his skeletons, which triangles of each
of his pieces are his forearms and hands, how each bone matrix of a piece follows the skeleton, and how what he holds lies in each hand.

The file it makes holds vertex numbers and places of bones of this copy of the game. It goes in the player's package and nowhere else.

The model format and the rule for what an arm is are after OcarinaVR's tools/vr-corps.py (GPL-3.0-or-later, the ReTraced project); the
weapons' places, and that the child's own place for the shield is that of a swimming Link, after LongshotVR's hand_sockets.py (GPL-3.0).

    python3 nx2/link_arms.py --romfs work/romfs --out work/assets/hyrule_arms.bin"""
import argparse
import hashlib
import math
import os
import shutil
import struct
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

MAGIC = b"HYA2"
AGES = ("Player_Child", "Player_Adult")
WORN = (("Armor_Adult_Goron", 1), ("Armor_Adult_Zora", 1), ("Armor_Adult_Gauntlet_Silver", 1), ("Armor_Adult_Gauntlet_Gold", 1),
        ("Armor_Adult_HeavyBoot", 1), ("Armor_Adult_HoverBoot", 1))
# what he holds: a sword, a shield; what hangs on his body, which is not drawn when only his arms are; a thing held like a sword, but no weapon of
# his; what he shoots with; and his ocarina, which hangs on him until he plays it
KINDS = {"sword": 1, "shield": 2, "worn": 3, "held": 4, "ranged": 5, "ocarina": 6}
# (the last numbers: where the hand holds it, from the model's own middle: LongshotVR measured both)
THINGS = (("Weapon_Sword_Kokiri", "sword", (0, 0, 0)), ("Weapon_Sword_Master", "sword", (0, 0, 0)), ("Weapon_Sword_Master_Dark", "sword", (0, 0, 0)),
          ("Weapon_Sword_Biggoron", "sword", (0, 0, 0)), ("Weapon_Sword_Biggoron.Weapon_Sword_BrokenBiggoron", "sword", (0, 0, 0)),
          ("Item_DekuStick", "held", (0, .011, -.22)), ("Item_Hammer", "held", (0, 0, -.08)),
          ("Item_Hookshot.Item_Hookshot_Body", "held", (0, 0, 0)), ("Item_Boomerang", "held", (0, 0, 0)),
          ("Weapon_Range_SlingShot", "ranged", (0, 0, 0)), ("Weapon_Range_Bow", "ranged", (0, 0, 0)),
          ("Weapon_Shield_Deku", "shield", (0, 0, 0)), ("Weapon_Shield_Hylian", "shield", (0, 0, 0)), ("Weapon_Shield_Hylian_Dark", "shield", (0, 0, 0)),
          ("Weapon_Shield_Mirror", "shield", (0, 0, 0)),
          ("Weapon_Sheath_Kokiri", "worn", (0, 0, 0)), ("Weapon_Sheath_Master", "worn", (0, 0, 0)), ("Weapon_Sheath_Master_Dark", "worn", (0, 0, 0)),
          ("Weapon_Sheath_Biggoron", "worn", (0, 0, 0)), ("Weapon_Quiver_001", "worn", (0, 0, 0)), ("Item_Gauntlet_Goron", "worn", (0, 0, 0)),
          ("Item_OcarinaHolder_Fairy", "worn", (0, 0, 0)), ("Item_OcarinaHolder_Time", "worn", (0, 0, 0)))

# what else hangs on him, each only if the game has it: bags, scales, pouches, his hat, glasses and masks (the list is LongshotVR's worn_items.py)
HUNG = tuple((n, "worn") for n in (
    *("Item_%s_%s" % (bag, size) for bag in ("BombBag", "BulletBag", "NutBag", "StickBag", "Quiver", "Wallet") for size in ("Small", "Medium", "Large")),
    "Item_Scale_Silver", "Item_Scale_Gold", "Item_Bottle.Item_Bottle_Pouch", "Item_Bottle_Fairy.Item_Bottle_Fairy_Pouch", "Item_Bottle_Poe.Item_Bottle_Poe_Pouch",
    "Item_AgonyStone", "Armor_Adult_GlassTruth", "Armor_Child_GlassTruth", "Armor_Adult_Default_Head", "Armor_Child_Default_Head",
    *("Armor_Child_Mask_" + m for m in ("Bunny", "Gerudo", "Goron", "Keaton", "Skull", "Spooky", "Truth", "Zora", "Amiibo0", "Amiibo1")))) + (
    ("Item_Ocarina_Fairy", "ocarina"), ("Item_Ocarina_Fairy.Item_Ocarina_Fairy_Saria", "ocarina"), ("Item_Ocarina_Time", "ocarina"))

# ---- a place: 3 rows of 4 ----
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0.)
HALF_TURN = (-1., 0., 0., 0., 0., -1., 0., 0., 0., 0., 1., 0.)   # (about the blade)


def mul(a, b):
    return tuple(a[r] * b[c] + a[r + 1] * b[4 + c] + a[r + 2] * b[8 + c] + (a[r + 3] if c == 3 else 0.) for r in (0, 4, 8) for c in range(4))


def point(a, p):
    return [a[r] * p[0] + a[r + 1] * p[1] + a[r + 2] * p[2] + a[r + 3] for r in (0, 4, 8)]


def det(m):
    return (m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8]))


def inverse(m):
    d = det(m)
    if abs(d) < 1e-12:
        raise ValueError("a bone without a size")
    r = [(m[5] * m[10] - m[6] * m[9]) / d, (m[2] * m[9] - m[1] * m[10]) / d, (m[1] * m[6] - m[2] * m[5]) / d,
         (m[6] * m[8] - m[4] * m[10]) / d, (m[0] * m[10] - m[2] * m[8]) / d, (m[2] * m[4] - m[0] * m[6]) / d,
         (m[4] * m[9] - m[5] * m[8]) / d, (m[1] * m[8] - m[0] * m[9]) / d, (m[0] * m[5] - m[1] * m[4]) / d]
    t = (m[3], m[7], m[11])
    return tuple(v for k in (0, 3, 6) for v in (r[k], r[k + 1], r[k + 2], -(r[k] * t[0] + r[k + 1] * t[1] + r[k + 2] * t[2])))


def rows_of(turn, place):
    return tuple(v for k in range(3) for v in (*turn[k], place[k]))


def mirrored(m):
    """The same place on the other side of his body: a turn stays a turn"""
    return (m[0], -m[1], -m[2], -m[3], -m[4], m[5], m[6], m[7], -m[8], m[9], m[10], m[11])


Bone = namedtuple("Bone", "name parent local rest")
Piece = namedtuple("Piece", "points count kept")   # (points: the bytes of its first vertex stream, as the game binds it)


class Model:
    """A model file of the game (FRES), as far as it is needed"""

    def __init__(self, data):
        self.d = data
        try:
            self._read()
        except (struct.error, IndexError, UnicodeDecodeError) as error:
            raise ValueError("an unreadable model: %s" % error) from None

    def _at(self, form, at):
        return struct.unpack_from("<" + form, self.d, at)

    def _q(self, at):
        return self._at("Q", at)[0]

    def _name(self, at):
        n = self._at("H", at)[0]
        return self.d[at + 2:at + 2 + n].decode("ascii")

    def _tag(self, at, tag):
        if self.d[at:at + 4] != tag:
            raise ValueError("no %s in the model" % tag.decode())
        return at

    def _read(self):
        self._tag(0, b"FRES")
        model = self._tag(self._q(0x28), b"FMDL")
        self.pool = self._q(self._q(0xb0) + 8)
        skeleton = self._tag(self._q(model + 0x18), b"FSKL")
        self.shapes_at, self.n_shapes = self._q(model + 0x28), self._at("H", model + 0x6a)[0]
        bones, table = self._q(skeleton + 0x10), self._q(skeleton + 0x18)
        n, smooth, rigid = self._at("HHH", skeleton + 0x38)
        self.bones = []
        for i in range(n):
            b = bones + i * 0x58
            parent = self._at("h", b + 0x22)[0]
            if parent >= i:
                raise ValueError("a bone before its parent")
            size, (x, y, z), place = self._at("3f", b + 0x30), self._at("3f", b + 0x3c), self._at("3f", b + 0x4c)
            cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
            turn = ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx), (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx), (-sy, cy * sx, cy * cx))
            local = rows_of([[v * s for v, s in zip(row, size)] for row in turn], place)
            self.bones.append(Bone(self._name(self._q(b)), parent, local, mul(self.bones[parent].rest, local) if parent >= 0 else local))
        self.matrices = [(b, i < smooth) for i, b in enumerate(self._at("%dH" % (smooth + rigid), table))]
        if any(b >= n for b, _ in self.matrices):
            raise ValueError("a matrix of no bone")

    def sizes(self):
        """The bytes of each piece's first vertex stream"""
        return [self._at("I", self._q(self._q(self.shapes_at + s * 0x60 + 0x10) + 0x30))[0] for s in range(self.n_shapes)]

    # (an attribute's layout, and its kind in the low byte: 1 a share, 3 a whole number: how it is read)
    _FORMS = {0x0203: "B", 0x0903: "2B", 0x0b03: "4B", 0x0a03: "H", 0x1203: "2H", 0x1503: "4H", 0x0201: "B", 0x0901: "2B", 0x0b01: "4B",
              0x0a01: "H", 0x1201: "2H", 0x1501: "4H"}

    def shapes(self):
        """(its first bone, how many bones a vertex follows, the vertices, {attribute: how to read it}, its meshes) for each piece"""
        for s in range(self.n_shapes):
            sh = self._tag(self.shapes_at + s * 0x60, b"FSHP")
            vt = self._tag(self._q(sh + 0x10), b"FVTX")
            skin, n_mesh = self._at("BB", sh + 0x5a)
            attributes, sizes, strides = self._q(vt + 8), self._q(vt + 0x30), self._q(vt + 0x38)
            n_attributes, n_streams = self._at("BB", vt + 0x4c)
            at, starts = self.pool + self._at("I", vt + 0x48)[0], []
            for k in range(n_streams):
                starts.append(at)
                at = at + self._at("I", sizes + k * 0x10)[0] + 7 & ~7
            where = {}
            for a in range(n_attributes):
                name, form, offset, stream = self._at("QIHH", attributes + a * 0x10)
                where[self._name(name)] = (form & 0xffff, starts[stream] + offset, self._at("I", strides + stream * 0x10)[0])
            meshes = []
            for m in range(n_mesh):
                first_index, kind, form, count, first = self._at("IIIII", self._q(sh + 0x18) + m * 0x38 + 0x20)
                if kind != 3 or form > 2:
                    raise ValueError("a piece that is not of triangles")
                meshes.append((first, self._at("%d%s" % (count, "BHI"[form]), self.pool + first_index)))
            yield self._at("H", sh + 0x54)[0], skin, self._at("I", vt + 0x50)[0], where, self._at("I", sizes)[0], meshes

    def column(self, where, name, n):
        """An attribute of every vertex"""
        form, at, stride = where[name]
        if form not in self._FORMS:
            raise ValueError("%s is of a kind not known here (%#x)" % (name, form))
        read = struct.Struct("<" + self._FORMS[form])
        unit = (255. if self._FORMS[form][-1] == "B" else 65535.) if form & 255 == 1 else 0
        rows = [read.unpack_from(self.d, at + v * stride) for v in range(n)]
        return [[x / unit for x in r] for r in rows] if unit else rows


def arm_of(model):
    """For each bone the forearm and hand it is of: 0 left, 1 right, or -1"""
    arm = []
    for b in model.bones:
        side = {"_L": 0, "_R": 1}.get(b.name[-2:], -1)
        above = arm[b.parent] if b.parent >= 0 else -1
        arm.append(side if b.name[:-2] in ("Arm_2", "Wrist") else above)   # (what he wears may begin at his hand)
    return arm


def pieces(model, _age=0):
    """For each mesh its triangles that are a forearm's or a hand's: of each corner at least half follows that one. The upper arm and the shoulder are
    left out with his body: where the player's own are nobody knows, and seen from inside they hang before the eyes"""
    arm = arm_of(model)
    out = []
    for bone, skin, n, where, points, meshes in model.shapes():
        side = [-1] * n
        if not skin:
            side = [arm[bone]] * n
        else:
            joints = list(zip(*[model.column(where, a, n) for a in ("_i0", "_i1") if a in where]))
            weights = list(zip(*[model.column(where, a, n) for a in ("_w0", "_w1") if a in where]))
            for v in range(n):
                follows = [j for part in joints[v] for j in part][:skin]
                share = [w for part in weights[v] for w in part][:skin] if weights else [1.] + [0.] * (skin - 1)
                own = [0., 0.]
                for j, w in zip(follows, share):
                    if w and j < len(model.matrices):
                        b = model.matrices[j][0]
                        if arm[b] >= 0:
                            own[arm[b]] += w
                all_of_it = sum(share) or 1.
                for s in (0, 1):
                    if own[s] >= .5 * all_of_it:
                        side[v] = s
        for first, index in meshes:
            kept = []
            for t in range(0, len(index) - 2, 3):
                a, b, c = index[t], index[t + 1], index[t + 2]
                if max(a, b, c) + first < n and side[a + first] >= 0 and side[a + first] == side[b + first] == side[c + first]:
                    kept += (a, b, c)
            out.append(Piece(points, len(index), kept))
    return out


def skeleton(model):
    return {b.name: (i, b) for i, b in enumerate(model.bones)}


def follow(model, link):
    """For each matrix of the model (Link's bone it goes with, what to multiply that bone's place by). A bone he does not have goes with
    the nearest above it that he has"""
    out = []
    for b, smooth in model.matrices:
        at = b
        while at > 0 and model.bones[at].name not in link:
            at = model.bones[at].parent
        if at < 0 or model.bones[at].name not in link:
            raise ValueError("%s hangs from no bone of Link's" % model.bones[b].name)
        m = inverse(model.bones[at].rest)
        out.append((link[model.bones[at].name][0], m if smooth else mul(m, model.bones[b].rest)))
    return out


def sockets(link, kind):
    """How a thing lies against his left and his right wrist. The sword's place is the left hand's; the shield's, half a turn on, the right
    hand's: so it is for the adult, and the child's own is that of a swimming Link"""
    left = link["Weapon_L"][1].rest
    places = [left, mirrored(left)]
    if kind == "shield":
        right = mul(mirrored(left), HALF_TURN)
        places = [mirrored(right), right]
    return [mul(inverse(link["Wrist_" + s][1].rest), p) for s, p in zip("LR", places)]


def pack(ages, worn, things):
    """The file: both of Link's models (child, adult), [(what he wears, whose)], [(what he holds, its kind, where it is held)]"""
    links = [skeleton(m) for m in ages]
    out = [MAGIC]
    for m in ages:
        out.append(struct.pack("<I", len(m.bones)))
        out += [struct.pack("<32si12f", b.name.encode(), b.parent, *b.local) for b in m.bones]
    models = [(m, age) for age, m in enumerate(ages)] + list(worn)
    out.append(struct.pack("<I", len(models)))
    meshes, known = [], set()
    for i, (m, age) in enumerate(models):
        rows = follow(m, links[age])
        out.append(struct.pack("<II", age, len(rows)))
        out += [struct.pack("<i12f", bone, *k) for bone, k in rows]
        for p in pieces(m, age):
            key = (len(rows), p.points, p.count)
            if (age, key) in known:   # (two that look the same when they are drawn: only if they are kept alike)
                if [x for x in meshes if (x[1].points, x[1].count) == key[1:] and x[1].kept != p.kept and models[x[0]][1] == age]:
                    raise ValueError("two pieces of Link cannot be told apart (%d bytes, %d)" % key[1:])
                continue
            known.add((age, key)), meshes.append((i, p))
    out.append(struct.pack("<I", len(meshes)))
    for i, p in meshes:
        out.append(struct.pack("<IIII%dI" % len(p.kept), i, p.points, p.count, len(p.kept), *p.kept))
    rows = []
    for m, kind, held in things:
        root = next((k for k, (b, _) in enumerate(m.matrices) if m.bones[b].name == "Skl_Root"), 0) if m.matrices else 0
        if kind not in ("worn", "ocarina") and not m.matrices:
            raise ValueError("a thing to hold without a bone")
        bone = None if kind in ("worn", "ocarina") else m.matrices[root]
        back = (1., 0., 0., -held[0], 0., 1., 0., -held[1], 0., 0., 1., -held[2])
        places = [[mul(mul(s, back), IDENTITY if bone is None or bone[1] else m.bones[bone[0]].rest) for s in sockets(link, kind)] for link in links]
        rows += [struct.pack("<IIIi48f", size, len(m.matrices), KINDS[kind], root, *(v for age in places for hand in age for v in hand)) for size in sorted(set(m.sizes()))]
    out.append(struct.pack("<I", len(rows)))
    return b"".join(out + rows)


def unpack(blob):
    """What is in it, for the tests"""
    at = 4

    def take(form):
        nonlocal at
        v = struct.unpack_from("<" + form, blob, at)
        at += struct.calcsize("<" + form)
        return v
    ages = [[take("32si12f") for _ in range(take("I")[0])] for _ in range(2)]
    models = []
    for _ in range(take("I")[0]):
        age, n = take("II")
        models.append((age, [take("i12f") for _ in range(n)]))
    meshes = []
    for _ in range(take("I")[0]):
        i, points, count, n = take("IIII")
        meshes.append((i, points, count, take("%dI" % n)))
    things = []
    for _ in range(take("I")[0]):
        size, n, kind, root = take("IIIi")
        v = take("48f")
        things.append((size, n, kind, root, [[v[24 * a + 12 * h:24 * a + 12 * h + 12] for h in (0, 1)] for a in (0, 1)]))
    if at != len(blob):
        raise ValueError("more in the file than there should be")
    return ages, models, meshes, things


def make(romfs, out):
    import zstandard
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from text_assets import zs_dictionary
    dictionary = zs_dictionary(str(romfs))

    def model(name):
        with open(os.path.join(str(romfs), file_of(name)), "rb") as f:
            return Model(zstandard.ZstdDecompressor(dict_data=dictionary).decompress(f.read(), max_output_size=1 << 29))
    blob = pack([model(n) for n in AGES], [(model(n), age) for n, age in WORN], [(model(n), kind, held) for n, kind, held in THINGS] +
                [(model(n), kind, (0, 0, 0)) for n, kind in HUNG if os.path.isfile(os.path.join(str(romfs), file_of(n)))])
    with open(str(out) + ".part", "wb") as f:
        f.write(blob)
    os.replace(str(out) + ".part", str(out))
    return blob


def file_of(name):
    return "Model/" + (name if "." in name else name + "." + name) + ".bfres.zs"


def of_game(game, assets, mark, nup=None):
    """Made from the player's game file (.nup) into assets, unless it is there from that file (mark) and this script. True: made now"""
    assets = Path(assets)
    out, done, work = assets / "hyrule_arms.bin", assets / ".arms", assets / "arms-romfs"
    with open(os.path.abspath(__file__), "rb") as f:
        want = mark + " " + hashlib.sha256(f.read()).hexdigest()[:16]
    if out.is_file() and done.is_file() and done.read_text(encoding="utf-8") == want:
        return False
    for old in (out, done):
        old.unlink(missing_ok=True)
    shutil.rmtree(work, ignore_errors=True)
    assets.mkdir(parents=True, exist_ok=True)
    names = ["Pack/ZsDic.pack.zs"] + [file_of(x if isinstance(x, str) else x[0]) for x in AGES + WORN + THINGS + HUNG]
    try:
        subprocess.run([sys.executable, "-I", "-u", "-X", "utf8", str(nup or Path(__file__).resolve().parent / "nup.py"), str(game), "--only", "romfs",
                        "--extract", str(work), "--romfs-parts", ",".join(names)], check=True)
        romfs = [work / "romfs"] + sorted(work.glob("[!.]*/romfs"))
        romfs = next((x for x in romfs if x.is_dir()), None)
        if romfs is None:
            raise ValueError("the game's files were not extracted")
        heads = romfs.parent / "romfs_zstd_heads.txt"
        if heads.is_file() and len(heads.read_text(encoding="utf-8").splitlines()) > 1:
            raise ValueError("game files failed their hashes as they were extracted")
        make(romfs, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    done.write_text(want, encoding="utf-8")
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--romfs", help="the game's extracted files")
    p.add_argument("--out")
    p.add_argument("--game", help="or the game file itself (.nup), for a build: into --assets, once for each --mark")
    p.add_argument("--assets")
    p.add_argument("--mark", default="")
    a = p.parse_args()
    if a.game and a.assets:
        of_game(a.game, a.assets, a.mark)
        blob = (Path(a.assets) / "hyrule_arms.bin").read_bytes()
    elif a.romfs and a.out:
        blob = make(a.romfs, a.out)
    else:
        p.error("--romfs and --out, or --game and --assets")
    _, models, meshes, things = unpack(blob)
    print("Link's arms: %d models, %d meshes (%d of %d triangles are his forearms and hands), %d things he holds or wears" % (
        len(models), len(meshes), sum(len(m[3]) for m in meshes) // 3, sum(m[2] for m in meshes) // 3, len(things)))


if __name__ == "__main__":
    main()
