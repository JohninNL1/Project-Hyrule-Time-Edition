"""LF2 (nx2/guest_locals.py mark_groups): the page marks of a group of stores shared in functions whose registers are C locals.

What must hold is what the marks are for: whenever other code can look (a call, the function's end), every page a store has written
since the last look is marked, and a mark comes after the store it is for. So functions are made up here, as the lift writes them with
locals: stores of each size through locals and through registers left in the context, writes of the base registers, stores under a
condition, labels, calls. Each is compiled as it was and with its marks shared, and both are run: at each call the host notes the
memory and the marked pages, and clears the marks, as the renderer's collection does. The notes must be the same.
A mark spoiled by hand (gone, too short, on another register) must be noticed, or the check would say nothing.

python -I -B tests/test_mark_groups_locals.py
"""
import collections
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import kit  # noqa: E402,F401  (a64-kit on sys.path)
import a64_lift  # noqa: E402
import guest_locals  # noqa: E402

HOST = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t x[32]; } Ctx;
#define A64_NOESC
static uint8_t mem[1 << 16], page[16];
static unsigned long long note;
#define A64_MARK(a, n) (page[((a) & 0xFFFF) >> 12] = 1, page[(((a) + (n) - 1) & 0xFFFF) >> 12] = 1)
#define ST(name, type, n) \
    static void recomp_##name##_sp(Ctx *c, uint64_t a, uint64_t v) { type t = (type)v; (void)c; memcpy(mem + (a & 0xFFFF), &t, n); } \
    static void recomp_##name(Ctx *c, uint64_t a, uint64_t v) { recomp_##name##_sp(c, a, v); A64_MARK(a, n); }
ST(store8, uint8_t, 1) ST(store16, uint16_t, 2) ST(store32, uint32_t, 4) ST(store64, uint64_t, 8)
static void recomp_stp64_sp(Ctx *c, uint64_t a, uint64_t v, uint64_t w) { recomp_store64_sp(c, a, v); recomp_store64_sp(c, a + 8, w); }
static void recomp_stp64(Ctx *c, uint64_t a, uint64_t v, uint64_t w) { recomp_stp64_sp(c, a, v, w); A64_MARK(a, 16); }
static void look(void) {
    for (int i = 0; i < 16; i++) note = (note ^ page[i]) * 0x100000001b3ull;
    for (int i = 0; i < 1 << 16; i += 8) { uint64_t v; memcpy(&v, mem + i, 8); note = (note ^ v) * 0x100000001b3ull; }
    memset(page, 0, sizeof page);
}
static void f_90000000(Ctx *c) { look(); c->x[0] += 0x340; }
"""


def function(rng, name):
    """a function as nx2/lift.py writes it with locals: x0-x5 of it locals, x19 and x20 left in the context"""
    local = sorted(rng.sample(range(6), rng.randint(2, 5)))

    def reg(n):
        return "x%d_" % n if n in local else "c->x[%d]" % n
    regs = list(range(6)) + [19, 20]
    out = ["void f_%08x(Ctx *__restrict A64_NOESC c) {" % name,
           "    uint64_t " + ", ".join("x%d_ = c->x[%d]" % (n, n) for n in local) + ";"]
    label = 0
    for _ in range(rng.randint(8, 40)):
        base, value, at, kind = rng.choice(regs), reg(rng.choice(regs)), rng.randrange(0, 600), rng.random()
        store, size = rng.choice((("store8", 1), ("store16", 2), ("store32", 4), ("store64", 8)))
        if kind < .3:
            out.append("    recomp_%s(c,%s + %d,%s);" % (store, reg(base), at, value))
        elif kind < .45:
            out.append("    { recomp_%s(c,(%s+%dULL),%s); }" % (store, reg(base), at, value))
        elif kind < .65:
            out.append("    { uint64_t _b=%s; int64_t _o=%d; recomp_stp64(c,(_b+_o),%s,%s); recomp_stp64(c,(_b+_o)+16,%s,(uint64_t)0); }"
                       % (reg(base), at - 200, value, reg(1), value))
        elif kind < .72:
            out.append("    if (%s & 1) { recomp_%s(c,%s + %d,%s); }" % (value, store, reg(base), at, value))
        elif kind < .82:
            out.append("    { uint64_t _a=%s, _b=%dULL; uint64_t _r=_a+_b; %s=_r; }" % (reg(base), rng.randrange(1, 9000), reg(base)))
        elif kind < .92:
            label += 1
            out.append("if (%s & 2) { goto L_%08x; }" % (value, name + label))
            out.append("    recomp_%s(c,%s + %d,%s);" % (store, reg(base), at, value))
            out.append("L_%08x:;" % (name + label))
        else:
            out.append("".join("c->x[%d] = x%d_; " % (n, n) for n in local) + "f_90000000(c);" +
                       "".join("x%d_ = c->x[%d]; " % (n, n) for n in local))
    return "\n".join(out + ["".join("c->x[%d] = x%d_; " % (n, n) for n in local) + "return;", "}"]) + "\n"


def made(seed=1, count=60):
    rng = random.Random(seed)
    return "\n" + "\n".join(function(rng, 0x80000000 + i * 0x1000) for i in range(count))


def notes(texts):
    """what the host noted, a number per function, for each of the texts"""
    cc = shutil.which("clang") or shutil.which("gcc")
    out = []
    with tempfile.TemporaryDirectory(prefix="hyrule-marks-") as tmp:
        for text in texts:
            names = re.findall(r"^void (f_[0-9a-f]{8})\(", text, re.M)
            main = ("int main(void) { static void (*const f[])(Ctx *) = {" + ",".join(names) + "}; Ctx c;\n for (unsigned i = 0; i < %d; i++) {"
                    " note = 14695981039346656037ull; memset(mem, 0, sizeof mem); memset(page, 0, sizeof page);\n"
                    " for (unsigned k = 0; k < 4; k++) { for (unsigned r = 0; r < 32; r++) c.x[r] = 0x1000 + r * 0x9f3 + k * 0x7d1 + i;"
                    " f[i](&c); look(); }\n printf(\"%%llx\\n\", note); } }\n" % len(names))
            src, exe = os.path.join(tmp, "m.c"), os.path.join(tmp, "m.exe")
            Path(src).write_text(HOST + text + main, encoding="utf-8")
            build = subprocess.run([cc, "-std=gnu11", "-O0", "-w", src, "-o", exe], capture_output=True, text=True)
            if build.returncode:
                raise AssertionError(build.stderr[:2000])
            out.append(subprocess.run([exe], capture_output=True, text=True, check=True, timeout=60).stdout.split())
    return out


MARK = re.compile(r"    A64_MARK\(\((x\d+_|c->x\[\d+\]) \+ \(uint64_t\)\(int64_t\)\((-?\d+)\)\), (\d+)\);\n")


class Groups(unittest.TestCase):
    def setUp(self):
        self.was = os.environ.pop("A64_MARK_LOCALS", None)

    def tearDown(self):
        os.environ.pop("A64_MARK_LOCALS", None)
        if self.was is not None:
            os.environ["A64_MARK_LOCALS"] = self.was

    def test_one_group(self):
        text = ("\nvoid f_80000000(Ctx *__restrict A64_NOESC c) {\n    uint64_t x0_ = c->x[0], x8_ = c->x[8];\n"
                "    recomp_store32(c,x8_ + 16,x0_);\n    recomp_store64(c,c->x[19] + 8,x0_);\n    recomp_store64(c,x8_ + 24,x0_);\n"
                "    recomp_store8(c,c->x[19] + 3,x0_);\n    x8_=recomp_load64(c,x8_ + 0);\n    recomp_store32(c,x8_ + 4,x0_);\n    return;\n}\n")
        self.assertEqual(guest_locals.mark_groups(text), text.replace("recomp_store32(c,x8_ + 16", "recomp_store32_sp(c,x8_ + 16")
                         .replace("recomp_store64(", "recomp_store64_sp(").replace("recomp_store8(", "recomp_store8_sp(")
                         .replace("    x8_=", "    A64_MARK((x8_ + (uint64_t)(int64_t)(16)), 16);\n    x8_=")
                         .replace("    return;", "    A64_MARK((c->x[19] + (uint64_t)(int64_t)(3)), 13);\n    return;"))

    def test_off_and_functions_without_locals(self):
        text = made()
        os.environ["A64_MARK_LOCALS"] = "0"
        self.assertEqual(guest_locals.mark_groups(text), text)
        plain = re.sub(r"(?m)^    uint64_t x\d+_ = .*\n", "", text)
        plain = re.sub(r"\bx(\d+)_\b", r"c->x[\1]", plain)
        kits = a64_lift.mark_groups(plain)
        os.environ.pop("A64_MARK_LOCALS")
        self.assertNotEqual(kits, plain)
        self.assertEqual(guest_locals.mark_groups(plain), kits)   # (the kit's own work stays the kit's)

    def test_again_changes_nothing(self):
        once = guest_locals.mark_groups(made())
        self.assertEqual(guest_locals.mark_groups(once), once)

    def test_the_same_pages_at_every_look(self):
        if not (shutil.which("clang") or shutil.which("gcc")):
            self.skipTest("no C compiler")
        text = made(count=300)
        stats = collections.Counter()
        shared = guest_locals.mark_groups(text, stats)
        marks = list(MARK.finditer(shared))
        self.assertGreater(len(marks), 300)
        self.assertGreater(sum(m.group(1).startswith("x") for m in marks), 100)
        self.assertEqual(stats["groups"], len(marks))
        spoiled = []
        for change in ("gone", "short", "other"):
            def spoil(m):
                base, lo, n = m.group(1), int(m.group(2)), int(m.group(3))
                if change == "gone":
                    return ""
                if change == "short":
                    n = 1
                else:
                    base = "c->x[7]"
                return "    A64_MARK((%s + (uint64_t)(int64_t)(%d)), %d);\n" % (base, lo, n)
            spoiled.append(MARK.sub(spoil, shared))
        was, now, *wrong = notes([text, shared] + spoiled)
        self.assertEqual(len(was), 300)
        self.assertEqual(now, was)
        for change, other in zip(("gone", "short", "other"), wrong):
            self.assertGreater(sum(a != b for a, b in zip(was, other)), 5, change)


if __name__ == "__main__":
    unittest.main()
