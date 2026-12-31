"""The game fixes put in the lift by nx2/oot_site_fixes.py (by the game's instruction words), nx2/oot_patches.py (by the lifted text)
and nx2/insn.py, and their halves in host/: Longshot #2895 (a character's shadow map keeps one size), #3474 (the sound stop queue
under its mutex), #4640 (room for a full pouch's text flags), #3177 (the texts read aloud keep their pace), #4280 and #4749 (the
ocarina's note buttons with the frogs and Pierre), #4454 (CNTFRQ_EL0), #2903 (the occlusion rasterizer's place in the lift).

No game file is read: each place is made from the words and lines the fix looks for. The site fixes are asked of a stand-in image
that holds them, then of one where a single word, the build or the function is another: nothing may be put in then. The text patches
get the lifted lines of their places, once as expected and once changed. The host's functions are cut from their sources and run with
stand-ins for the guest's memory and mutexes, with each switch unset, 0 and set.

python -I -B tests/test_oot_gameplay_fixes.py
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
import oot_patches  # noqa: E402
import oot_site_fixes as fixes  # noqa: E402
from srccut import block  # noqa: E402


def source(name):
    return (ROOT / name).read_text(encoding="utf-8")


def compiler():
    return shutil.which("clang") or shutil.which("gcc")


def run_c(case, program, **env):
    """The program's output with those switches set, the others unset"""
    with tempfile.TemporaryDirectory(prefix="hyrule-fixes-") as tmp:
        src, binary = Path(tmp) / "fix.c", Path(tmp) / "fix.exe"
        src.write_text(program, encoding="utf-8")
        build = subprocess.run([compiler(), "-std=gnu11", "-Wall", "-Wno-unused-function", "-Wno-unknown-attributes", "-O1", "-I",
                                str(ROOT / "host"), str(src), "-o", str(binary)], text=True, capture_output=True)
        case.assertEqual(build.returncode, 0, build.stderr)
        full = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
        full.update(env)
        run = subprocess.run([str(binary)], text=True, capture_output=True, timeout=30, env=full)
        case.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout


class Image:
    """A game image of a few words"""
    def __init__(self, words):
        self.words = dict(words)

    def word(self, at):
        return self.words.get(at, 0xd503201f)   # (nop)


class Lifter:
    def __init__(self, entries):
        self.after, self.no_local, self.entries = {}, set(), set(entries)
        self.eh_starts = sorted(self.entries)


def bl(at, to):
    return 0x94000000 | ((to - at) >> 2 & 0x3ffffff)


def game():
    """(the words of every place the site fixes look for, the functions they are in)"""
    words = {}
    for _, _, places, _ in fixes.FIXES:
        for at, ws in places:
            words.update({at + 4 * i: w for i, w in enumerate(ws)})
    f = fixes.FLAGS_FUNC
    words.update({f + 0x18 + 4 * i: w for i, w in enumerate(fixes.FLAGS_WORDS)})
    words[f + 0x40] = bl(f + 0x40, fixes.FLAGS_ALLOCATOR)
    # (cbz x1, +0x20; ldr w8, [x0, #0x12c]; cmp w8, w2; b.ne +8; ldr x8, [x0]; cbz x8, +0x10)
    for i, w in enumerate((0xb4000101, 0xb9412c08, 0x6b02011f, 0x54000041, 0xf9400008, 0xb4000088)):
        words[fixes.SOUND_AT + 4 * i] = w
    return words, [f, fixes.FLAGS_ALLOCATOR, fixes.SOUND_FUNC, fixes.SOUND_FUNC + 0x100]


def install(words, entries, build=fixes.BUILD_ID):
    lifter = Lifter(entries)
    with contextlib.redirect_stdout(io.StringIO()) as said:
        n = fixes.install(lifter, Image(words), build)
    return lifter, n, said.getvalue()


class SiteTests(unittest.TestCase):
    ALL = len(fixes.FIXES) + len(fixes.HEADS)

    def test_the_supported_game(self):
        lifter, n, said = install(*game())
        self.assertEqual(n, self.ALL, said)
        self.assertEqual(lifter.after[0x8049f1ec], fixes.SIDE_HOOK)
        self.assertEqual(lifter.entry_hooks, {0x8119d100: fixes.FLAGS_HOOK, 0x833316a0: fixes.SOUND_HOOK})
        self.assertLessEqual({0x8119d100, 0x833316a0}, lifter.no_local)   # (their registers stay in the context)

    def test_another_build(self):
        words, entries = game()
        lifter, n, said = install(words, entries, "0" * 40)
        self.assertEqual((n, lifter.after, getattr(lifter, "entry_hooks", {}), lifter.no_local), (0, {}, {}, set()))
        self.assertEqual(said.count("left out"), self.ALL)

    def test_one_word_differs(self):
        words, entries = game()
        for at in sorted(words):
            changed = dict(words)
            changed[at] ^= 1 << 30   # (another instruction: no bit any mask leaves open)
            lifter, n, said = install(changed, entries)
            self.assertEqual((n, said.count("left out")), (self.ALL - 1, 1), "%#x: %s" % (at, said))

    def test_a_function_that_is_not_there(self):
        words, _ = game()
        lifter, n, _ = install(words, [0x80000000])
        self.assertEqual((n, getattr(lifter, "entry_hooks", {})), (len(fixes.FIXES), {}))

    def test_the_open_bits(self):   # (the places upstream's signature leaves open: a branch's distance, a field's place)
        words, entries = game()
        words[fixes.SOUND_AT] = 0xb4000201
        words[fixes.SOUND_AT + 4] = 0xb9400c08
        self.assertEqual(install(words, entries)[1], self.ALL)

    def test_the_words_of_another_flag(self):   # (the same code with another allocator: a dozen other kinds of flag)
        words, entries = game()
        words[fixes.FLAGS_FUNC + 0x40] = bl(fixes.FLAGS_FUNC + 0x40, fixes.FLAGS_ALLOCATOR + 0x1000)
        lifter, n, _ = install(words, entries)
        self.assertEqual((n, sorted(lifter.entry_hooks)), (self.ALL - 1, [0x833316a0]))


class JumpTests(unittest.TestCase):
    """The occlusion rasterizer on host code (Longshot #2903): two splices and a label inside one lifted function"""
    SITE, END = fixes.RASTER_SITE, fixes.RASTER_END

    def lifter(self, last=fixes.RASTER_FUNC + 0x1200, entries=()):
        lifter = Lifter((fixes.RASTER_FUNC, *entries))
        lifter.funcs = {fixes.RASTER_FUNC: ({pc: None for pc in range(fixes.RASTER_FUNC, last, 4)}, set()),
                        0x80900000: ({0x80900000: None}, set())}
        return lifter

    def words(self):
        return {at + 4 * i: w for at, ws in fixes.RASTER_WORDS for i, (w, _) in enumerate(ws)}

    def install(self, lifter, words, build=fixes.BUILD_ID):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            n = fixes.install_jumps(lifter, Image(words), build)
        return n, said.getvalue()

    def refused(self, lifter, words, build=fixes.BUILD_ID):
        n, said = self.install(lifter, words, build)
        self.assertEqual((n, lifter.after, said.count("left out")), (0, {}, 1))
        self.assertFalse(any(labels for _, labels in lifter.funcs.values()))

    def test_the_supported_game(self):
        lifter = self.lifter()
        self.assertEqual(self.install(lifter, self.words())[0], 1)
        self.assertEqual(lifter.after, {self.SITE: fixes.RASTER_HOOK, self.END: fixes.RASTER_END_HOOK})
        self.assertEqual(lifter.funcs[fixes.RASTER_FUNC][1], {self.END})   # (the label the hook goes to)
        self.assertEqual(lifter.funcs[0x80900000][1], set())
        self.assertIn("goto L_%08x;" % self.END, lifter.after[self.SITE])
        words = self.words()
        words[self.SITE + 4] = 0x540001ab   # (a branch's distance is left open)
        self.assertEqual(self.install(self.lifter(), words)[0], 1)

    def test_another_build_or_word(self):
        self.refused(self.lifter(), self.words(), "0" * 40)
        for at in self.words():
            words = self.words()
            words[at] ^= 1 << 30
            self.refused(self.lifter(), words)

    def test_another_function(self):   # (a cut between the two places, or an entry at the second: no goto can cross it)
        self.refused(self.lifter(last=self.END), self.words())
        self.refused(self.lifter(last=self.SITE), self.words())
        self.refused(self.lifter(entries=(self.END,)), self.words())

    def test_the_lift_asks_for_it(self):   # (after the discovery, before the spliced functions are kept in the context)
        lift = source("nx2/lift.py")
        self.assertLess(lift.index("L.discover("), lift.index("oot_site_fixes.install_jumps("))
        self.assertLess(lift.index("oot_site_fixes.install_jumps("), lift.index("local_regs.keep_spliced("))


STUBS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../gpu/vk/compat/hyrule_env.h"
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; } Ctx;
#define A64_NOESC
typedef void (*A64Fn)(Ctx *);
typedef int LONG;
static uint8_t mem[0x1000];
#define GP(a) (mem + (a))
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, mem + a, 8); return v; }
static void hos_log(const char *f, ...) { (void)f; }
"""


class HostTests(unittest.TestCase):
    def setUp(self):
        if not compiler():
            self.skipTest("no C compiler")

    def test_shadow_side(self):
        host = source("host/oot_shadow.c")
        program = STUBS + "enum { SHADOW_SIDE_STEP" + host.split("enum { SHADOW_SIDE_STEP", 1)[1].split("\n", 1)[0] + "\n" + \
            block(host, "static uint32_t shadow_side_round(") + "\n" + block(host, "uint32_t hos_shadow_side(") + r"""
int main(void) {
    for (uint32_t s = 0; s < 8300; s++) printf("%u ", hos_shadow_side(s));
    return 0;
}
"""
        for switch, on in (({}, True), ({"HOS_SHADOW_SIDE": "1"}, True), ({"HOS_SHADOW_SIDE": "0"}, False)):
            for side, got in enumerate(int(v) for v in run_c(self, program, **switch).split()):
                up = (side + 63) // 64 * 64
                self.assertEqual(got, up if on and 2 <= side <= 8191 and up <= 8191 else side, (side, switch))

    def test_text_flags_room(self):
        host = source("host/oot_text_flags.c")
        program = STUBS + "enum { TEXT_FLAGS_ROOM" + host.split("enum { TEXT_FLAGS_ROOM", 1)[1].split("\n", 1)[0] + "\n" + \
            block(host, "static uint32_t text_flags_room(") + "\n" + block(host, "void hos_oot_text_flags_room(") + r"""
int main(void) {
    const uint32_t asked[] = {96, 0, 0xffffffffu, 1000};
    for (int i = 0; i < 4; i++) {
        Ctx c = {{0}};
        c.x[0] = 7, c.x[2] = 9, c.x[3] = asked[i], c.x[4] = 32;
        hos_oot_text_flags_room(&c);
        printf("%llu %llu %llu %llu\n", (unsigned long long)c.x[3], (unsigned long long)c.x[4], (unsigned long long)c.x[0],
               (unsigned long long)c.x[2]);
    }
    return 0;
}
"""
        for switch, room in (({}, 640), ({"HOS_TEXT_FLAGS_ROOM": "0"}, 0), ({"HOS_TEXT_FLAGS_ROOM": "off"}, 0),
                             ({"HOS_TEXT_FLAGS_ROOM": "200"}, 200), ({"HOS_TEXT_FLAGS_ROOM": "-5"}, 0)):
            rows = [[int(v) for v in line.split()] for line in run_c(self, program, **switch).splitlines()]
            told = max(32, room)
            self.assertEqual(rows, [[max(96, room), told, 7, 9], [0, told, 7, 9], [0xffffffff, told, 7, 9], [1000, told, 7, 9]],
                             switch)

    def test_sound_stop_queue(self):
        """The hooked adder as the lift has it: its whole body and its tail call under the mutex, once, in every case"""
        host = source("host/nn_os_sync.c")
        program = STUBS + r"""
typedef struct { int id; } HosThread;
typedef struct { HosThread *owner; int count; } Obj;
enum { K_MUTEX };
static HosThread me, *self = &me;
static Obj the;
static int locks, held_body, held_tail, runs;
static HosThread *hos_self(void) { return self; }
static const char *hos_thread_name(HosThread *t) { (void)t; return "x"; }
static LONG InterlockedIncrement(volatile LONG *p) { return ++*p; }
static Obj *obj(uint64_t guest, int kind) { (void)kind; return guest == 0x130 ? &the : (abort(), &the); }
static void mutex_lock(Obj *m, uint64_t guest, Ctx *c) { (void)c; if (guest != 0x130) abort(); if (m->owner != self) locks++; m->owner = self, m->count++; }
static int mutex_unlock(Obj *m) { if (!--m->count) m->owner = 0; return 0; }
""" + "enum { SOUND_STOP_MUTEX" + host.split("enum { SOUND_STOP_MUTEX", 1)[1].split("\n", 1)[0] + "\n" + \
            block(host, "int hos_oot_sound_stop_add(") + "\n" + r"""
static void f_83331480(Ctx *c) { held_tail += the.owner == self; c->x[0] = 5; }
void f_833316a0(Ctx *c) {
""" + fixes.SOUND_HOOK + r"""
    runs++, held_body += the.owner == self;
    f_83331480(c);
}
int main(void) {
    Ctx c = {{0}};
    c.x[0] = 0x100;
    f_833316a0(&c);
    printf("%d %d %d %d %d %d\n", runs, held_body, held_tail, locks, the.owner == 0 && !the.count, (int)c.x[0]);
    runs = held_body = held_tail = locks = 0, the.owner = self, the.count = 1, c.x[0] = 0x100;   /* (this thread's already) */
    f_833316a0(&c);
    printf("%d %d %d %d %d %d\n", runs, held_body, held_tail, locks, the.owner == self && the.count == 1, (int)c.x[0]);
    return 0;
}
"""
        program = program.replace("extern int hos_oot_sound_stop_add(Ctx *A64_NOESC, A64Fn); ", "")
        self.assertEqual(run_c(self, program), "1 1 1 1 1 5\n1 1 1 0 1 5\n")
        self.assertEqual(run_c(self, program, HOS_SOUND_QUEUE_LOCK="0"), "1 0 0 0 1 5\n1 1 1 0 1 5\n")

    def test_texts_read_aloud(self):
        host = source("host/oot_narration.c")
        program = STUBS + "volatile int hos_text_aloud = 0;\n" + block(host, "static int text_read_aloud(") + "\n" + \
            block(host, "void hos_oot_text_opened(") + r"""
int main(void) {
    static const char *const names[] = {"EventFlowMsg/Dm_Awake_Saria_Get", "EventFlowMsg/Dm_Awake_Saria", "EventFlowMsg/Npc_Get",
                                        "EventFlowMsg/Dm_Awake_Get", "EventFlowMsg/Dm_Awake__Get", ""};
    Ctx c = {{0}};
    const uint64_t at = 0x100;
    memcpy(mem + 0x10, &at, 8);
    for (int i = 0; i < 6; i++) {
        strcpy((char *)mem + at, names[i]);
        hos_oot_text_opened(&c, 0, 0x10);
        printf("%d", hos_text_aloud);
    }
    strcpy((char *)mem + at, names[0]);
    hos_oot_text_opened(&c, 0, 0x10);
    strcpy((char *)mem + at, names[1]);
    hos_oot_text_opened(&c, 1, 0x10);   /* (not found: the text on the screen stays) */
    printf(" %d", hos_text_aloud);
    hos_oot_text_opened(&c, 0, 0);
    printf(" %d", hos_text_aloud);
    return 0;
}
"""
        self.assertEqual(run_c(self, program), "100010 1 0")
        self.assertEqual(run_c(self, program, HOS_TEXT_ALOUD_PACE="0"), "000000 0 0")


LOOKUP = """#include "a64.h"
void f_80a8c400(Ctx *__restrict A64_NOESC c) {
return;
}
void f_80a8c460(Ctx *__restrict A64_NOESC c) {
    { uint64_t _r = ((uint64_t)0 | ((c->x[20]) << 0)); c->x[2] = _r; }
c->x[30] = 0x80a8c4b0ULL; f_80a8d000(c);
if ((uint32_t)c->x[0] != 0) { goto L_80a8c500; }
L_80a8c500:;
return;
}
"""


class TextTests(unittest.TestCase):
    def test_text_lookup(self):
        out, counts, lines = oot_patches.patch_file(LOOKUP, "code_text.c", True)
        self.assertEqual(counts["text lookup"], 1)
        self.assertEqual(len(lines), 1)
        self.assertEqual(out.count("hos_oot_text_opened(c, (uint32_t)c->x[0], c->x[20]);"), 1)
        call, look, test = (out.index(t) for t in ("    hos_oot_text_opened(c, (", "f_80a8d000(c);", "if ((uint32_t)c->x[0] != 0)"))
        self.assertTrue(look < call < test)
        self.assertEqual(out.count(oot_patches.TEXT_OPENED_DECL), 1)
        self.assertEqual(oot_patches.patch_text_opened(out), (out, 1))   # (patched before: as it is)
        self.assertEqual(oot_patches.patch_file(LOOKUP, "code_text.c", False)[0], LOOKUP)   # (another build)
        for a, b in (("0x80a8c4b0", "0x80a8c4b4"), ("(uint32_t)c->x[0] != 0", "c->x[0] != 0"), ("f_80a8c460", "f_80a8c464")):
            other = LOOKUP.replace(a, b)
            self.assertEqual(oot_patches.patch_text_opened(other), (other, 0), (a, b))

    def test_text_step(self):   # (the letters' time is left alone while such a text is the last one opened)
        self.assertIn("hos_text_scale != 1.0f && !hos_text_aloud", oot_patches.TEXT_ADD)
        text = '#include "a64.h"\n' + oot_patches.TEXT_HEAD + "\nL_80b1e18c:;\n" + oot_patches.TEXT_OLD + "goto L_80b1e1b4;\n}\n"
        out = oot_patches.patch_text_speed(text)
        self.assertIn(oot_patches.TEXT_ADD, out)
        self.assertIn("extern volatile int hos_text_aloud;\n", out)
        self.assertEqual(oot_patches.patch_text_speed(out), out)

    def test_ocarina_kinds(self):
        macro = re.search(r"#define HOS_OC_BUTTONS\(k\) (.*)\n", oot_patches.OC_DECL).group(1)
        kinds = {k for k in range(20) if eval(macro.replace("(k)", str(k)).replace("||", "or"))}
        self.assertEqual(kinds, {1, 2, 3, 7, 9, 10, 11, 13})

    def test_counter_frequency(self):
        kept = {n: sys.modules.get(n) for n in ("a64emit", "a64_lift")}   # (the kit itself builds its translator when used)
        try:
            sys.modules.update({n: types.ModuleType(n) for n in kept})
            import insn
        finally:
            for n, m in kept.items():
                sys.modules.pop(n, None)
                if m is not None:
                    sys.modules[n] = m
        rate = int(re.search(r"#define HOS_TICK_HZ (\d+)ULL", source("host/hos.h")).group(1))
        kit = os.environ.pop("A64_CNTFRQ", None)
        try:
            self.assertEqual(insn.emit(0xd53be000), "c->x[0] = %dULL;" % rate)   # (mrs x0, cntfrq_el0)
            self.assertEqual(insn.emit(0xd53be013), "c->x[19] = %dULL;" % rate)
            self.assertEqual(insn.emit(0xd53be01f), ";")
            self.assertIsNone(insn.emit(0xd53be020))   # (cntpct_el0: the kit's)
            os.environ["A64_CNTFRQ"] = "0"
            self.assertIsNone(insn.emit(0xd53be000))
        finally:
            os.environ.pop("A64_CNTFRQ", None)
            if kit is not None:
                os.environ["A64_CNTFRQ"] = kit


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=1))
