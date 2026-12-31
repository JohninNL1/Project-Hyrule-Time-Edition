"""The guard of the edits of the game's code (nx2/lift_guard.py, nx2/lift_guard.txt), and the two groups of edits that came with it:
the null guards in the actor jobs (nx2/oot_patches.py PG1) and the handheld's savings while docked (HK1, host/nn_applet.c).

No game file is read. The guard is given counts: the listed ones, one too few, one too many, a new one. The list is held against the
tables of the edits, so a place added to a table without a new list fails here and not after a lift. The edits get functions made
from their own tables' texts: as expected, with a page mark of the lift's last step at the place, and with the place changed.

python -I -B tests/test_lift_guard.py
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
import kit  # noqa: E402,F401  (a64-kit on sys.path)
import a64_lift  # noqa: E402
import lift_guard  # noqa: E402
import oot_patches  # noqa: E402
from srccut import block  # noqa: E402

LISTED = lift_guard.read()
PLACES = {k[len("place "):]: v for k, v in LISTED.items() if k.startswith("place ")}
MARK = "    A64_MARK((c->x[20] + (uint64_t)(int64_t)(64)), 16);\n"


def stats(counts):
    return {lift_guard.KEY + k: v for k, v in counts.items()}


@contextlib.contextmanager
def mode(value):
    was = os.environ.pop("A64_LIFT_GUARD", None)
    if value is not None:
        os.environ["A64_LIFT_GUARD"] = value
    try:
        yield
    finally:
        os.environ.pop("A64_LIFT_GUARD", None)
        if was is not None:
            os.environ["A64_LIFT_GUARD"] = was


def report(places):
    """what nx2/oot_patches.py report() prints for these counts"""
    counts = {k: v for k, v in places.items() if k != "output size"}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        oot_patches.report([], [counts], True)
    return out.getvalue()


class Guard(unittest.TestCase):
    def test_as_listed(self):
        with mode(None):
            self.assertIn("all %d counts as listed" % len(LISTED), lift_guard.hold(stats(LISTED), True))

    def test_each_difference_stops_and_is_named(self):
        for name in LISTED:
            for change in (-1, 1):
                got = dict(LISTED)
                got[name] += change
                with mode(None), self.assertRaises(SystemExit) as stop:
                    lift_guard.hold(stats(got), True)
                self.assertIn("%s: %d, listed %d" % (name, got[name], LISTED[name]), str(stop.exception))
        with mode(None), self.assertRaises(SystemExit) as stop:   # (one nobody listed)
            lift_guard.hold(stats(dict(LISTED, **{"place a new one": 2})), True)
        self.assertIn("place a new one: 2, listed 0", str(stop.exception))

    def test_off_prints_and_goes_on(self):
        got = dict(LISTED)
        got["place proc guards"] -= 1
        with mode("0"):
            self.assertIn("place proc guards", lift_guard.hold(stats(got), True))

    def test_the_list_is_made_without_locals_only(self):
        with tempfile.TemporaryDirectory(prefix="hyrule-guard-") as tmp, mode("write"):
            path = os.path.join(tmp, "list.txt")
            with self.assertRaises(SystemExit):
                lift_guard.hold(stats(LISTED), True, path)
            self.assertFalse(os.path.exists(path))
            lift_guard.hold(stats(LISTED), False, path)
            self.assertEqual(lift_guard.read(path), LISTED)
            self.assertEqual(Path(path).read_bytes(), Path(lift_guard.LIST).read_bytes().replace(b"\r\n", b"\n"))

    def test_only_functions_are_counted(self):
        text = ("extern void hos_oot_proc_guard(int site);\n#include \"a64.h\"\nvoid f_80000000(Ctx *c);\n"
                "void f_80000000(Ctx *__restrict A64_NOESC c) {\n    hos_oot_proc_guard(1); hos_oot_proc_guard(2); hos_not_ours(c);\n}\n")
        got = {}
        lift_guard.count_host(text.replace("void f_80000000(Ctx *c);\n", ""), got)
        self.assertEqual(lift_guard.made(got), {"host hos_oot_proc_guard": 2})
        got = {}
        lift_guard.count_host("extern void hos_oot_proc_guard(int site);\n", got)
        self.assertEqual(lift_guard.made(got), {})


    def test_writes_of_fpcr(self):
        write = "    c->fpcr = (%s & 0xffffffffULL) | (c->fpcr & RECOMP_FPX_INHIBIT);"
        function = "void f_%s(Ctx *__restrict A64_NOESC c) {\n%s\n}\n"
        told = lifted([]) + "".join(function % (name, a64_lift.FPCR_SET.sub(a64_lift.FPCR_SYNC, write % reg))
                                    for name, reg in (("80000000", "c->x[8]"), ("80000100", "x8_")))
        read = function % ("80000200", "    c->x[8] = c->fpcr; if (c->fpcr == 1) { c->x[0] = c->fpcr & RECOMP_FPX_FPCR_MASK; }")
        got = {}
        lift_guard.count_host(told + read, got)
        self.assertEqual(lift_guard.made(got), {"fpcr told": 2})
        for reg in ("x8_", "c->x[8]", "(uint64_t)0"):   # (one that was missed is named, whatever its register is called)
            got = {}
            lift_guard.count_host(told + function % ("8169d350", write % reg) + read, got)
            self.assertEqual(lift_guard.made(got), {"fpcr told": 2, "fpcr not told in f_8169d350": 1})
        missed = dict(LISTED, **{"fpcr told": LISTED["fpcr told"] - 1, "fpcr not told in f_8169d350": 1})
        with mode(None), self.assertRaises(SystemExit) as stop:
            lift_guard.hold(stats(missed), True)
        self.assertIn("fpcr not told in f_8169d350: 1, listed 0", str(stop.exception))
        with tempfile.TemporaryDirectory(prefix="hyrule-guard-") as tmp, mode("write"), self.assertRaises(SystemExit):
            lift_guard.hold(stats(missed), False, os.path.join(tmp, "list.txt"))   # (never into a list)
        os.environ["A64_NATIVE_FP"] = "0"   # (that lift has no such call, and none is asked for)
        try:
            got = {}
            lift_guard.count_host(function % ("8169d350", write % "x8_"), got)
            self.assertEqual(got, {})
            with mode(None):
                self.assertIn("as listed", lift_guard.hold(stats({k: v for k, v in LISTED.items() if k != "fpcr told"}), True))
        finally:
            del os.environ["A64_NATIVE_FP"]


class List(unittest.TestCase):
    def test_the_listed_counts_are_what_the_report_wants(self):
        self.assertNotIn("WARNING", report(PLACES))
        for name in ("proc guards", "handheld parts", "job barrier waits", "texture compaction"):   # (and it does say when one is missing)
            self.assertIn("WARNING", report(dict(PLACES, **{name: PLACES[name] - 1})), name)

    def test_the_tables_and_the_list_agree(self):
        self.assertEqual(LISTED["place proc guards"], oot_patches.PG_PLACES)
        self.assertEqual(LISTED["host hos_oot_proc_guard"], oot_patches.PG_PLACES)
        self.assertEqual(LISTED["place handheld parts"], len(oot_patches.HK_SITES))
        for name in ("lod", "foliage", "fog"):
            self.assertEqual(LISTED["host hos_handheld_" + name], sum("hos_handheld_%s()" % name in s[2] for s in oot_patches.HK_SITES))


def lifted(functions):
    """a lifted file with these functions: (head, body)"""
    return '#include "a64.h"\n' + "".join("\n" + head + body + "}\n" for head, body in functions)


def guard_places():
    """(head, a body with the function's places). A place whose text begins with another's line follows that one directly"""
    for head, places in oot_patches.PG_SITES:
        lines = [line % oot_patches.PG_MARK for _, line in places]
        body = ""
        for old, _ in places:
            after = next((line for line in lines if old.startswith(line)), None)
            body += old[len(after):] if after else "    c->x[1] = 1ULL;\n" + old
        yield head, body


class NullGuards(unittest.TestCase):
    def test_sites(self):
        numbers = [int(n) for _, places in oot_patches.PG_SITES for _, line in places for n in re.findall(r"hos_oot_proc_guard\((\d+)\)", line)]
        self.assertEqual(sorted(numbers), list(range(1, 13)))
        for _, places in oot_patches.PG_SITES:   # (each skips on a null register, by a jump, before anything else)
            for _, line in places:
                self.assertRegex(line, r"^    if \(!c->x\[\d+\]\) \{ hos_oot_proc_guard\(\d+\); (c->x\[20\] = [^;]+; )?goto L_[0-9a-f]{8}; \}   %s\n$")
        counters = re.search(r"static volatile long n\[(\d+)\]", block(source("host/oot_heap_retry.c"), "void hos_oot_proc_guard(int site) {"))
        self.assertGreater(int(counters.group(1)), max(numbers))

    def test_found_once_and_not_again(self):
        text = lifted(guard_places())
        out, found = oot_patches.patch_proc_guard(text)
        self.assertEqual(found, oot_patches.PG_PLACES)
        self.assertEqual(oot_patches.patch_proc_guard(out), (out, found))
        marked = re.sub(r"(?m)^(    if \(!c->x\[\d+\]\) \{ hos_oot_proc_guard)", MARK.replace("\\", "\\\\") + r"\1", out)
        self.assertEqual(oot_patches.patch_proc_guard(marked), (marked, found))   # (after the lift's page marks)

    def test_a_changed_place_is_missing(self):
        for head, body in guard_places():
            text = lifted([(head, body.replace("c->x[", "c->y[").replace("L_", "M_"))])
            self.assertEqual(oot_patches.patch_proc_guard(text), (text, 0), head)


class Handheld(unittest.TestCase):
    def test_found_once_and_not_again(self):
        text = lifted((head, "    c->x[1] = 1ULL;\n" + before + after) for head, before, _, after in oot_patches.HK_SITES)
        out, found = oot_patches.patch_handheld_parts(text)
        self.assertEqual(found, len(oot_patches.HK_SITES))
        for head, before, line, after in oot_patches.HK_SITES:
            self.assertIn(before + line % oot_patches.HK_MARK + after, out)
        self.assertEqual(oot_patches.patch_handheld_parts(out), (out, found))
        marked = re.sub(r"(?m)^(    if \(hos_handheld_)", MARK + r"\1", out)
        self.assertEqual(oot_patches.patch_handheld_parts(marked), (marked, found))

    def test_a_changed_or_doubled_place_is_missing(self):
        for head, before, _, after in oot_patches.HK_SITES:
            for body in (before.replace("+ 32)", "+ 36)") + after, before + after + before + after):
                text = lifted([(head, body)])
                self.assertEqual(oot_patches.patch_handheld_parts(text), (text, 0), head)

    def test_the_host_answers_docked_unless_asked(self):
        cc = shutil.which("clang") or shutil.which("gcc")
        if not cc:
            self.skipTest("no C compiler")
        code = source("host/nn_applet.c")
        cut = block(code, "static int handheld_part(int *known, const char *name, int by_menu) {") + "\n" + "\n".join(
            re.findall(r"^int hos_handheld_\w+\(void\) \{.*\}$", code, re.M))
        program = ('#include <stdio.h>\n#include <stdlib.h>\n#define hos_log(...) (printf("log "), printf(__VA_ARGS__), printf("\\n"))\n'
                   '#include <string.h>\nstatic int hos_ini_option(const char *key, int otherwise) { const char *e = getenv("T_INI"); return e && !strcmp(key, "shorter_draw_distance") ? atoi(e) : otherwise; }\n' + cut +
                   '\nint main(void) { for (int i = 0; i < 2; i++) printf("%d%d%d\\n", hos_handheld_lod(), hos_handheld_foliage(), hos_handheld_fog()); }\n')
        with tempfile.TemporaryDirectory(prefix="hyrule-guard-") as tmp:
            src, exe = os.path.join(tmp, "h.c"), os.path.join(tmp, "h.exe")
            Path(src).write_text(program, encoding="utf-8")
            subprocess.run([cc, "-std=gnu11", "-O1", src, "-o", exe], check=True)
            names = ("HOS_HANDHELD_LOD", "HOS_HANDHELD_FOLIAGE", "HOS_HANDHELD_FOG")
            clean = {k: v for k, v in os.environ.items() if k not in names}

            def run(**env):
                return subprocess.run([exe], env=dict(clean, **env), capture_output=True, text=True, check=True, timeout=30).stdout.split("\n")[:-1]
            self.assertEqual(run(), ["000", "000"])
            self.assertEqual(run(**{n: "0" for n in names}), ["000", "000"])
            for i, name in enumerate(names):
                out = run(**{name: "1"})
                answer = "".join("1" if i == k else "0" for k in range(3))
                self.assertEqual([x for x in out if not x.startswith("log ")], [answer, answer])
                self.assertEqual([name in x for x in out if x.startswith("log ")], [True])   # (said once)
            # (hyrule) the menu's Shorter draw distance: detail and plants, not the fog, whose size is no distance; a line in the file is over it
            said = lambda **env: [x for x in run(**env) if not x.startswith("log ")]
            self.assertEqual(said(T_INI="1"), ["110", "110"])
            self.assertEqual(said(T_INI="0"), ["000", "000"])
            self.assertEqual(said(T_INI="1", HOS_HANDHELD_LOD="0", HOS_HANDHELD_FOG="1"), ["011", "011"])


def source(name):
    return (ROOT / name).read_text(encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
