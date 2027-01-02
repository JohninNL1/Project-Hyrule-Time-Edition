"""(after Longshot Oberon's LF1 guard) The build stops when an edit of the game's code no longer finds its place.

nx2/oot_patches.py finds its places by the lifted text; nx2/oot_site_fixes.py, oot_wide.py, oot_fov.py, oot_shadow.py and oot_jitter.py
by the game's instruction words. One that finds nothing only printed a line, deep in the lift's log, and the title was built without it: a
crash guard that is not there, a hook that is never called. nx2/lift.py asks here, after the last edit of the written C, whether it
holds what nx2/lift_guard.txt lists, and stops with the names if it does not. Three kinds of line there, each with its number:

    place <name>   the places nx2/oot_patches.py counted over the files (patch_file's counts, and the output size's edits)
    host <name>    how often the functions as written name something of the host's that those modules put in: a hook, a switch
    fpcr told      the writes of FPCR that tell the host at once (a64_lift.py FPCR_SYNC: MXCSR follows the game's flush-to-zero)

A write of FPCR that does not is named by its function and is never listed. The game's own switch, f_8169d350, was missed for its register
in a C local: the host's floats did not flush on the game's threads, and the host's rasterizer took no call. (Not with A64_NATIVE_FP=0,
which puts no such call in.)

The numbers have to be the same, not only as high: a hook in the file twice is as wrong as one missing. So a patch added, moved or removed
needs the list made again, by a lift with registers and flags left in the context, where no place can hide from a patch
(nx2/guest_locals.py). The ordinary lift, with locals, is then held to it:

    A64_LIFT_GUARD=write A64_LOCAL_REGS=0 A64_LOCAL_FLAGS=0 python nx2/lift.py --standalone --write ...

A64_LIFT_GUARD=0: the differences are printed and the lift goes on. Only the whole lift of the supported build is looked at."""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LIST = os.path.join(HERE, "lift_guard.txt")
SOURCES = ("oot_patches", "oot_site_fixes", "oot_wide", "oot_fov", "oot_shadow", "oot_jitter", "oot_headset")
KEY = "guard "   # (its own among the lift's stats)
HOST = re.compile(r"\b(?:hos|entry_sym)_\w+")
FPCR = re.compile(r"c->fpcr\s*=(?!=)[^;\n]*;( \{ extern void hos_fpcr_sync\(Ctx \*A64_NOESC\); hos_fpcr_sync\(c\); \})?")
FPCR_TOLD = "fpcr told"
FUNCTION = re.compile(r"^void (f_[0-9a-f]+)\(Ctx ", re.M)
BODY = re.compile(r"^void f_[0-9a-f]+\(Ctx ", re.M)   # (a file's declarations stand before its first function)

_names = None


def names():
    """what of the host's the edits name: hos_... in the sources above. (nx2/entry_hooks.py's entry_sym_... are taken by their form)"""
    global _names
    if _names is None:
        _names = set()
        for source in SOURCES:
            with open(os.path.join(HERE, source + ".py"), encoding="utf-8") as f:
                _names.update(HOST.findall(f.read()))
    return _names


def native_fp():
    return os.environ.get("A64_NATIVE_FP", "1") != "0"   # (as a64_lift.py NATIVE_FP)


def count_host(text, stats):
    """one written file: the host's names in its functions and the writes of FPCR, into stats (nx2/chunks.py _edit_marks, a process per
    file)"""
    first = BODY.search(text)
    if not first:
        return
    known = names()
    for m in HOST.finditer(text, first.start()):
        name = m.group(0)
        if name in known or name.startswith("entry_sym_"):
            stats[KEY + "host " + name] = stats.get(KEY + "host " + name, 0) + 1
    if native_fp() and "c->fpcr" in text:
        for m in FPCR.finditer(text, first.start()):
            name = FPCR_TOLD
            if not m.group(1):
                for f in FUNCTION.finditer(text, first.start(), m.start()):
                    name = "fpcr not told in " + f.group(1)
            stats[KEY + name] = stats.get(KEY + name, 0) + 1


def add_places(stats, counts, output_size):
    """nx2/chunks.py edit_c: the files' patch counts and the output size's, into stats"""
    for c in counts:
        for name, n in c.items():
            if n:
                stats[KEY + "place " + name] = stats.get(KEY + "place " + name, 0) + n
    stats[KEY + "place output size"] = sum(output_size)


def made(stats):
    return {k[len(KEY):]: v for k, v in stats.items() if k.startswith(KEY) and v}


def read(path=LIST):
    want = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                name, n = line.rstrip("\n").rsplit("\t", 1)
                want[name] = int(n)
    return want


def write(got, path=LIST):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# (nx2/lift_guard.py) what the edits of the game's code make of the supported build, from a lift without locals\n")
        for name in sorted(got):
            f.write("%s\t%d\n" % (name, got[name]))


def differences(got, want):
    return ["%s: %d, listed %d" % (name, got.get(name, 0), want.get(name, 0))
            for name in sorted(set(got) | set(want)) if got.get(name, 0) != want.get(name, 0)]


def hold(stats, local, path=LIST):
    """the lift's stats against the list: the line to print, or SystemExit. local: registers or flags are C locals in this lift"""
    mode = os.environ.get("A64_LIFT_GUARD", "1").strip().lower()
    got = made(stats)
    if mode == "write":
        if local:
            raise SystemExit("lift guard: the list is made by a lift with A64_LOCAL_REGS=0 A64_LOCAL_FLAGS=0, not by this one")
        untold = [name for name in got if name.startswith("fpcr ") and name != FPCR_TOLD]
        if untold or not native_fp():
            raise SystemExit("lift guard: no list is made of a lift whose FPCR writes do not tell the host: " +
                             (", ".join(sorted(untold)) or "A64_NATIVE_FP=0"))
        write(got, path)
        return "lift guard: %d lines written to %s" % (len(got), path)
    want = read(path)
    if not native_fp():
        want.pop(FPCR_TOLD, None)
    bad = differences(got, want)
    if not bad:
        return "lift guard: all %d counts as listed: every edit of the game's code is in%s" % (
            len(got), ", and every write of FPCR tells the host" if native_fp() else "")
    text = "lift guard: the edits of the game's code are not the listed ones (nx2/lift_guard.txt):\n  " + "\n  ".join(bad)
    if mode in ("0", "off", "false", "no"):
        return text + "\n(A64_LIFT_GUARD=0: the lift goes on)"
    raise SystemExit(text + "\nAn edit that did not find its place is not in this build. After a wanted change of the edits, make the "
                     "list again (nx2/lift_guard.py says how); A64_LIFT_GUARD=0 builds without this check.")
