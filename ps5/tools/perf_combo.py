"""Lighter shadows, made from your own game file (after Longshot Oberon's PerfCombo mod). Off unless you run this and turn it on.

    python3 -I ps5/tools/perf_combo.py <oot.nup>         writes title/mods/_PerfCombo: there, but switched off
    python3 -I ps5/tools/perf_combo.py <oot.nup> --on    writes title/mods/PerfCombo: the next title you build uses it

Four numbers in two of the game's parameter files change: the sun's shadows reach 200 in place of 3000, in two cascades in place of
three, and the characters' shadows fade out at 13 to 16 in place of 25 to 30. Distant shadows go missing for it. The two files are
read out of the .nup, nothing else is, and the .nup is only read. Each must be byte for byte the one of version 1.1.1 (its SHA-256
is below) and hold the numbers this expects under the names it expects; anything else is refused and nothing is written.

The files made are the game's data, changed: they are for your own title. title/mods/ is ignored by git. A mod's folder is off
while its name starts with _ or - (host/mods.c), so renaming it, on the console too, turns it on or off.
Exit 0: written, or there already. Exit 1: refused.
"""
import argparse
import hashlib
import io
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_nup import TITLE_ID, UPDATE_ID, VERSION, nupmod  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
NAME = "PerfCombo"
S32, F32 = 0xD1, 0xD2   # (BYML's value types; both take four bytes in place)
FORMAT = {S32: "<i", F32: "<f"}
# (path in the romfs, SHA-256 in 1.1.1, (name at the file's root, type, the game's number, the new one))
FILES = (
    ("gsys/ModelSceneConfigParam/Main.gsys__ModelSceneConfigParam.bgyml",
     "db3d2701540dddf68ea2b40533d64341fd646f38d6755bbce648bc767c86c723",
     (("DepthShadowCascadeNum0", S32, 3, 2), ("DepthShadowFar0", F32, 3000.0, 200.0))),
    ("System/GameGraphics/LocalDepthShadowParam/Default.game__gfx__LocalDepthShadowParam.bgyml",
     "3f8bc2e78faf15933bad915411570b69a54c43e41a8047289da2b0b56dd9923a",
     (("NPCFadeStart", F32, 25.0, 13.0), ("NPCFadeEnd", F32, 30.0, 16.0))),
)


class Refused(Exception):
    pass


def root_values(data):
    """{name: (type, offset of its four bytes)} of a little-endian BYML file whose root is a dictionary"""
    try:
        magic, _, keys, _, root = struct.unpack_from("<2sHIII", data, 0)
        if magic != b"YB" or data[keys] != 0xC2 or data[root] != 0xC1:
            raise Refused("it is not a parameter file this tool can read")
        names = []
        for i in range(int.from_bytes(data[keys + 1:keys + 4], "little")):
            at = keys + struct.unpack_from("<I", data, keys + 4 + 4 * i)[0]
            names.append(data[at:data.index(b"\0", at)].decode("utf-8"))
        values = {}
        for i in range(int.from_bytes(data[root + 1:root + 4], "little")):
            at = root + 4 + 8 * i
            struct.unpack_from("<II", data, at)   # (the whole entry is in the file)
            values[names[int.from_bytes(data[at:at + 3], "little")]] = (data[at + 3], at + 4)
        return values
    except (struct.error, IndexError, ValueError):
        raise Refused("it is damaged") from None


def changed(data, sha256, edits):
    """data with the edits made; Refused unless it is the file they were written for"""
    if hashlib.sha256(data).hexdigest() != sha256:
        raise Refused("it is not the file of version 1.1.1 (its SHA-256 differs)")
    values, out = root_values(data), bytearray(data)
    for name, kind, old, new in edits:
        found, at = values.get(name, (None, 0))
        if found != kind or data[at:at + 4] != struct.pack(FORMAT[kind], old):
            raise Refused("%s is not %g there" % (name, old))
        struct.pack_into(FORMAT[kind], out, at, new)
    return bytes(out)


def read_files(path):
    """{path in the romfs: its bytes} of FILES' files, from the newest title in the .nup"""
    package = nupmod.Nup(path, strict=True)
    title = max(package.titles, key=lambda t: t["version"])
    if title["id"] not in (TITLE_ID, UPDATE_ID) or title["version"] != VERSION:
        raise Refused("this .nup is title %016X v%d, not Ocarina of Time 1.1.1 (v%d)" % (title["id"], title["version"], VERSION))
    wanted, found = {rel for rel, _, _ in FILES}, {}
    for rel, record in package.verify_walk(title["romfs"]):
        if rel in wanted:
            sink = io.BytesIO()
            package.copy_to(record, sink, rel, packed=record[5] == 1)
            found[rel] = sink.getvalue()
    return found


def others(mods, rel):
    """The switched-on mods, other than this one, that replace the same file (host/mods.c: the last by name would win)"""
    for base, folders, _ in os.walk(mods):
        folders[:] = sorted(f for f in folders if f[0] not in "._-")
        at = os.path.relpath(base, mods)
        if at != NAME and os.path.isfile(os.path.join(base, "romfs", *rel.split("/"))):
            yield at


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lighter shadows from your own game file, as an optional mod")
    parser.add_argument("nup", help="your own oot.nup, version 1.1.1")
    parser.add_argument("--on", action="store_true", help="switched on in the next title you build (default: written, but off)")
    parser.add_argument("--mods", default=os.path.normpath(os.path.join(ROOT, "title", "mods")), help="the mods folder (default: title/mods)")
    args = parser.parse_args(argv)
    folder = os.path.join(args.mods, NAME if args.on else "_" + NAME)
    try:
        data, made = read_files(args.nup), []
        for rel, sha256, edits in FILES:   # (all of them are made and looked at before the first is written)
            if rel not in data:
                raise Refused("%s is not in this .nup" % rel)
            try:
                new = changed(data[rel], sha256, edits)
            except Refused as why:
                raise Refused("%s: %s" % (rel, why)) from None
            path = os.path.join(folder, "romfs", *rel.split("/"))
            if os.path.lexists(path):
                with open(path, "rb") as f:
                    if f.read() != new:
                        raise Refused("%s is there already and is another file: move it away first" % path)
            if args.on:
                for other in others(args.mods, rel):
                    raise Refused("the mod %s replaces %s too: turn it off first (put _ before its name)" % (other, rel))
            made.append((path, new))
        for path, new in made:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "wb") as f:
                f.write(new)
            os.replace(path + ".tmp", path)
    except (Refused, ValueError, OSError) as why:
        print("perf_combo: refused, nothing written: %s" % why)
        return 1
    print("perf_combo: %s: %s" % (folder, "on in the next title you build" if args.on else
                                  "off; run this with --on, or take the _ off its name, to use it"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
