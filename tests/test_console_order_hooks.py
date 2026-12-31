"""The places of the console's order in the lifted code (nx2/oot_patches.py patch_console_order, the light's record: patch_light_stamp) and their host half
(host/oot_console_order.c): RX_VK_CO_NOWAIT, RX_VK_CO_LATE, RX_VK_CO_DEPTH_OLD.

  - lift: each place is found with the registers in locals and in the context, once; found again it is left as it is; with one line of a function changed that
    function is left alone and the count says so
  - off: the lifted lines and the hooked ones, compiled and run side by side with the switches off, leave the same registers and memory, and nothing of the
    host is called
  - these edits cost no function its locals (touches, mentioned_addresses)
  - host: a count is read once each, a frame later where the GPU had not written it; the block's reset goes to the GPU or is made as the game made it; the marks
    looked at are left; off, a light's record is picked as before
  - controls: the host's file with one piece broken fails

No game file is read: the lines are made from the ones the patch looks for.

python -I -B tests/test_console_order_hooks.py
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import oot_patches as P  # noqa: E402

CC = shutil.which("clang") or shutil.which("gcc") or "cc"
INCLUDE = '#include "a64.h"\n'


def lifted(what, locals_):
    """A function that holds a site's places, its registers in locals or in the context"""
    offset, places = next((o, p) for w, o, p in P.CO_SITES if w == what)
    lines = []
    for old, _ in places:
        if not isinstance(old, str):   # (the line of a call: written as the lift does)
            old = "@30 = 0x%08xULL; f_%08x(c);\n" % (P.CO_MAIN + 0x337620, P.CO_MAIN + 0x570f300)
        lines.append(old)
    regs = sorted({int(n) for text in lines for n in re.findall(r"@(\d+)", text)} | {8, 19})
    head = P.CO_HEAD % (P.CO_MAIN + offset)
    body = "    uint64_t %s;\n" % ", ".join("x%d_ = c->x[%d]" % (n, n) for n in regs) if locals_ else "    /* nop/hint */\n"
    text = P._co_text("".join(lines), body)
    back = "".join("    c->x[%d] = x%d_;\n" % (n, n) for n in regs) if locals_ else ""
    return head + body + text + back + "}\n"


def heads():
    return "\n".join(P.CO_HEAD % (P.CO_MAIN + o) + "    c->x[0] += 1;\n}\n" for o, _ in P.CO_HEADS)


def whole(locals_):
    return INCLUDE + "\n" + lifted("co counts", locals_) + "\n" + lifted("co reset", locals_) + "\n" + heads()


ONCE = {"co counts": 1, "co reset": 1, "co heads": len(P.CO_HEADS)}

RUNTIME = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define __restrict
#define A64_NOESC
typedef struct { uint64_t x[32]; uint8_t vreg[32][16]; } Ctx;
static uint8_t mem[4096];
static uint64_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, mem + a, 4); return v; }
static void recomp_store32(Ctx *c, uint64_t a, uint64_t v) { uint32_t t = (uint32_t)v; (void)c; memcpy(mem + a, &t, 4); }
static void recomp_stp64(Ctx *c, uint64_t a, uint64_t v, uint64_t w) { (void)c; memcpy(mem + a, &v, 8), memcpy(mem + a + 8, &w, 8); }
static void a64_vset64(void *r, uint64_t v) { memcpy(r, &v, 8), memset((char *)r + 8, 0, 8); }
"""


def build_and_run(case, files, sources, args=()):
    with tempfile.TemporaryDirectory(prefix="console-order-hooks-") as tmp:
        for name, text in files.items():
            (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / name).write_text(text, encoding="utf-8")
        exe = Path(tmp) / "test.exe"
        b = subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-I" + tmp, *[str(Path(tmp) / s) for s in sources], "-o", str(exe), "-pthread"],
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        case.assertEqual(b.returncode, 0, b.stdout)
        env = {k: v for k, v in os.environ.items() if not k.startswith("RX_VK_")}
        r = subprocess.run([str(exe), *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60, env=env)
        return r.returncode, r.stdout


class Lift(unittest.TestCase):
    def test_found_once_in_both_forms(self):
        for locals_ in (False, True):
            s = whole(locals_)
            out, found = P.patch_console_order(s)
            self.assertEqual(dict(found), ONCE)
            self.assertEqual(out.count(P.CO_MARK), sum(len(p) for _, _, p in P.CO_SITES) + len(P.CO_HEADS))
            self.assertEqual(out.count(P.CO_DECL), 1)
            again, found = P.patch_console_order(out)
            self.assertEqual((again, dict(found)), (out, ONCE))
            # (nothing but the hooks is new, and nothing is gone: with what they add taken out it is the lifted text again)
            back = re.sub(r"\(hos_co_mode & 8\) \? hos_co_sums_\w+\((.*?)\) : \(?\1\)?(?=[,;)])", lambda m: m.group(1) if m.group(1).startswith(("x20_", "c->x[20]"))
                          and "+" not in m.group(1) else "(%s)" % m.group(1), out.replace(P.CO_DECL, ""))
            back = re.sub(r"\(hos_co_mode & 1\) \? hos_co_count_take\(.*?\) : (?=recomp_load32)", "", back)
            back = back.replace("if (!(hos_co_mode & 1) || !hos_co_count_left()) ", "")
            back = re.sub(r"^    if \((?:hos_co_mode & 1|__builtin_expect\(hos_co_owed, 0\))\)[^\n]*\n", "", back, flags=re.M).replace("   " + P.CO_MARK, "")
            self.assertEqual(back, s)

    def test_another_game_is_left_alone(self):
        for what, offset, places in P.CO_SITES:
            s = whole(True)
            for old, _ in places:
                if not isinstance(old, str):
                    continue
                line = P._co_text(old, lifted(what, True)).splitlines()[0]
                at = s.index(P.CO_HEAD % (P.CO_MAIN + offset))
                i = s.index(line, at)
                broken = s[:i] + line.replace("uint64_t", "uint32_t", 1) + s[i + len(line):]
                out, found = P.patch_console_order(broken)
                self.assertEqual(found[what], 0, line)
                head, end = P._function(out, P.CO_HEAD % (P.CO_MAIN + offset))
                self.assertNotIn(P.CO_MARK, out[head:end])
            twice = s.replace(P.CO_HEAD % (P.CO_MAIN + P.CO_HEADS[2][0]), P.CO_HEAD % (P.CO_MAIN + 0x100))
            self.assertEqual(P.patch_console_order(twice)[1]["co heads"], len(P.CO_HEADS) - 1)

    def test_no_function_loses_its_locals(self):
        for what, _, _ in P.CO_SITES:
            self.assertFalse(P.touches(lifted(what, False)))
        for one in heads().split("\n\n"):
            self.assertFalse(P.touches(one))
        named = P.mentioned_addresses()
        for offset in [o for _, o, _ in P.CO_SITES] + [o for o, n in P.CO_HEADS if n != 4]:   # (4: the job barriers name that one)
            self.assertNotIn(P.CO_MAIN + offset, named)
        mark = re.search(r'^PATCH_MARK = "([^"]+)"', (ROOT / "nx2/guest_locals.py").read_text(encoding="utf-8"), re.M).group(1)   # (check_patched's)
        self.assertNotIn(mark, P.CO_MARK)
        self.assertIn(mark, P.LIGHT_MARK)
        # (and a real edit still does)
        self.assertTrue(P.touches(P.SOLVER_HEADS[0] + P.SOLVER_OLD + "\n}\n"))

    def test_off_is_the_lifted_code(self):
        """Side by side: a function's own lines and the hooked ones, from the same registers and memory"""
        for locals_ in (False, True):
            plain = whole(locals_).replace(INCLUDE, "")
            hooked = P.patch_console_order(whole(locals_))[0].replace(INCLUDE, "").replace(P.CO_DECL, "")
            names = sorted(set(re.findall(r"^void (f_[0-9a-f]{8})\(Ctx", plain, re.M)))
            call = "f_%08x" % (P.CO_MAIN + 0x570f300)
            for n in names:
                plain, hooked = plain.replace("void %s(" % n, "void plain_%s(" % n), hooked.replace("void %s(" % n, "void hooked_%s(" % n)
            stubs = "volatile int hos_co_mode, hos_co_owed;\nstatic void bad(void) { printf(\"the host was called\\n\"); exit(2); }\n" + "".join(
                "%s { bad(); %s }\n" % (d.replace("extern ", ""), "" if d.startswith("extern void") else "return 0;")
                for d in re.findall(r"^(extern (?:void|int|uint32_t|uint64_t) hos_co_\w+\([^)]*\));", P.CO_DECL, re.M))
            table = "".join("    {plain_%s, hooked_%s, \"%s\"},\n" % (n, n, n) for n in names)
            main = r"""
static struct { void (*a)(Ctx *), (*b)(Ctx *); const char *name; } fns[] = {
""" + table + r"""};
int main(void) {
    unsigned seed = 1;
    for (int k = 0; k < 200; k++)
        for (unsigned f = 0; f < sizeof fns / sizeof *fns; f++) {
            static uint8_t from[4096], after[4096];
            Ctx a, b;
            for (int i = 0; i < 4096; i++) from[i] = (uint8_t)((seed = seed * 1103515245u + 12345u) >> 16);
            memset(&a, 0, sizeof a);
            for (int i = 0; i < 32; i++) a.x[i] = (seed = seed * 1103515245u + 12345u) >> 20 & 0x1fc;
            b = a;
            memcpy(mem, from, 4096), fns[f].a(&a), memcpy(after, mem, 4096);
            memcpy(mem, from, 4096), fns[f].b(&b);
            if (memcmp(&a, &b, sizeof a) || memcmp(after, mem, 4096)) return printf("%s differs\n", fns[f].name), 1;
        }
    printf("same\n");
    return 0;
}
"""
            program = RUNTIME + "static void %s(Ctx *c) { c->x[1] = c->x[0]; }\n" % call + stubs + plain + hooked + main
            self.assertEqual(build_and_run(self, {"t.c": program}, ["t.c"]), (0, "same\n"))
            # (the comparison sees a hook that is on)
            self.assertEqual(build_and_run(self, {"t.c": program.replace("hos_co_mode, hos_co_owed;", "hos_co_mode = 1, hos_co_owed;", 1)}, ["t.c"])[0], 2)

    def test_the_lights_record(self):
        body = ("    c->x[8]=recomp_load32(c,c->x[21] + 5440);\n    { c->z=(uint32_t)c->x[8]==(uint32_t)c->x[9]; }\nif (!c->z) { goto L_803660d0; }\n")
        out, n = P.patch_light_stamp(INCLUDE + P.LIGHT_HEAD + body + "}\n")
        self.assertEqual((n, out.count("hos_co_depth_pick(c->x[19], c->x[21], (uint32_t)c->x[8], (uint32_t)c->x[9], c->z)"), out.count(P.LIGHT_DECL)), (1, 1, 1))
        self.assertEqual(P.patch_light_stamp(out), (out, 1))


# (vk_api.h's part of it: the rest wants the renderer's headers)
API = (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
INTERFACE = "#include <stdint.h>\n" + API[API.index("enum {\n    CO_HOOK_MODE"):API.index("mkwvk_co_hook(int what")] + "mkwvk_co_hook(int what, uint64_t a, uint64_t b);\n"
HOS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
extern uint8_t mem[1 << 20], a64_dirty[1 << 8];
#define GP(a) ((void *)(mem + (a)))
#define A64_DIRTY_PAGES (1u << 8)
void hos_written(uint64_t at, uint64_t n);
#define HOS_WRITTEN(p, n) hos_written((uint64_t)((uint8_t *)(p) - mem), (n))
void hos_log(const char *fmt, ...);
uint64_t hos_region_alloc(uint64_t size, uint64_t align);
uint64_t hos_guest_size(void);
"""
HOST_MAIN = r"""
#include "hos.h"
#include <stdarg.h>
#include "../gpu/vk/vk_api.h"
uint8_t mem[1 << 20], a64_dirty[1 << 8];
extern volatile int hos_co_mode, hos_co_owed;
void hos_co_signalled(void); void hos_co_pay_at(int); int hos_co_quiet_read(uint64_t); uint32_t hos_co_count_take(uint64_t, uint64_t); int hos_co_count_left(void);
uint64_t hos_co_reset_at(uint64_t); void hos_co_reset_done(void); uint64_t hos_co_sums_read(uint64_t); uint64_t hos_co_sums_zero(uint64_t);
int hos_co_depth_pick(uint64_t, uint64_t, uint32_t, uint32_t, int); int64_t hos_co_peek_written(const uint64_t (*)[2], int, uint32_t *, int64_t);
static int mode = -1, asked, owed, paid, place, takes = 1, main_thread = 1, bad, owed_in_pay;
static uint64_t pending_lo, pending_hi, reset_to, reset_from;
void hos_log(const char *fmt, ...) { (void)fmt; }
void hos_written(uint64_t at, uint64_t n) { for (uint64_t p = at >> 12; p <= (at + n - 1) >> 12; p++) a64_dirty[p] = 1; }
uint64_t hos_region_alloc(uint64_t size, uint64_t align) { (void)size, (void)align; return 0x80000; }
uint64_t hos_guest_size(void) { return sizeof mem; }
int hos_nvn_main_thread(void) { return main_thread; }
int hos_oot_light_late(uint32_t stamp, uint32_t want) { return want - stamp == 1; }
int64_t mkwvk_co_hook(int what, uint64_t a, uint64_t b) {
    switch (what) {
    case CO_HOOK_MODE: asked++; return mode;
    case CO_HOOK_OWED: return owed;
    case CO_HOOK_PAY: owed_in_pay = hos_co_owed, paid++, place = (int)a, owed = 0; return 1;
    case CO_HOOK_PENDING: return a < pending_hi && a + b > pending_lo;
    case CO_HOOK_RESET: reset_to = a, reset_from = b; return takes;
    }
    return 0;
}
#define CHECK(x) ((x) ? (void)0 : (void)(bad++, printf("line %d: %s\n", __LINE__, #x)))
static void put(uint64_t at, float v) { memcpy(mem + at, &v, 4); }
static float at(uint64_t a) { float v; memcpy(&v, mem + a, 4); return v; }
static float as_float(uint32_t v) { float f; memcpy(&f, &v, 4); return f; }
/* what the lifted function does with a count: read, and zeroed unless left. gpu: the GPU's own value lands in between (0: it does not) */
static float game_reads(uint64_t slot, uint64_t object, float gpu) {
    const float v = as_float(hos_co_count_take(slot, object));
    if (gpu) put(slot, gpu);
    if (!hos_co_count_left()) put(slot, 0);
    return v;
}
int main(void) {
    /* off, whatever is asked: as before */
    for (uint32_t stamp = 5; stamp < 12; stamp++)
        for (int z = 0; z < 2; z++) CHECK(!!hos_co_depth_pick(0x1000, 0x2000, stamp, 9, z) == (z || 9 - stamp == 1));
    CHECK(!hos_co_quiet_read(0x80354174) && hos_co_sums_read(64) == 64 && hos_co_sums_zero(64) == 64);
    /* the renderer not up: asked again; up and nothing on: once */
    hos_co_signalled(), hos_co_signalled();
    CHECK(asked == 2 && !hos_co_mode && !hos_co_owed);
    mode = MODE;
    owed = 1;
    hos_co_signalled(), hos_co_signalled();
    CHECK(asked == 3 && hos_co_mode == MODE);
    if (!MODE) return CHECK(!hos_co_owed && !paid), bad != 0;
    /* D2: owed after the main thread's signal alone, paid at the first place */
    CHECK(hos_co_owed == 1);
    hos_co_pay_at(4);
    CHECK(paid == 1 && place == 4 && !hos_co_owed);
    CHECK(owed_in_pay == 1);   /* (cleared after the wait alone: another of the game's threads at such a place meanwhile waits as well) */
    main_thread = 0, owed = 1;
    hos_co_signalled();
    CHECK(!hos_co_owed);
    main_thread = 1, owed = 0;
    hos_co_signalled();
    CHECK(!hos_co_owed);
    /* D1: the reads that go, and no other */
    CHECK(hos_co_quiet_read(0x80354174) && hos_co_quiet_read(0x80357cc8) && hos_co_quiet_read(0x80357d10));
    CHECK(!hos_co_quiet_read(0x80357d58) && !hos_co_quiet_read(0x80354178) && !hos_co_quiet_read(0));
    /* a glow's two slots, a frame each: the GPU writes frame n's count (n) only after the game has looked for it. Each is read once, a frame later, and zeroed */
    const uint64_t slot[2] = {0x3000, 0x3040}, object = 0x7000;
    float last = -1;
    for (int n = 1; n < 40; n++) {
        hos_co_signalled();
        pending_lo = slot[n & 1], pending_hi = pending_lo + 64;
        const float got = game_reads(slot[n & 1], object, n % 3 ? (float)n : 0);
        CHECK(got == (n == 1 ? 0 : (float)(n - 1)));
        CHECK(at(slot[~n & 1]) == 0);   /* (the one just read: zero for the frame that uses it next) */
        if (n % 3) CHECK(at(slot[n & 1]) == (float)n);   /* (the one that landed while the game looked is still there) */
        put(slot[n & 1], (float)n);     /* (the GPU gets there) */
        last = got;
    }
    (void)last;
    /* the GPU is ahead again: this frame's own, and the one left is gone past and zeroed */
    pending_lo = pending_hi = 0;
    hos_co_signalled();
    put(slot[0], 77);
    CHECK(game_reads(slot[0], object, 0) == 77 && at(slot[0]) == 0 && at(slot[1]) == 0);
    /* not looked at for long: its slot may be another's by now, neither read nor zeroed */
    pending_lo = slot[1], pending_hi = pending_lo + 64;
    hos_co_signalled(), game_reads(slot[1], object, 0);
    for (int i = 0; i < 20; i++) hos_co_signalled();
    put(slot[1], 5), pending_lo = slot[0], pending_hi = pending_lo + 64;
    CHECK(game_reads(slot[0], object, 0) == 0 && at(slot[1]) == 5);
    /* the sky light's block: written apart and handed to the GPU; not taken: as the game's own stores, its pages marked */
    const uint64_t block = 0x5fc0;
    memset(mem + block, 9, 0x90), memset(a64_dirty, 0, sizeof a64_dirty);
    uint64_t to = hos_co_reset_at(block);
    CHECK(to != block);
    memset(mem + to, 3, 0x90), hos_co_reset_done();
    CHECK(reset_to == block && reset_from == to && mem[block] == 9 && mem[block + 0x8f] == 9 && !a64_dirty[5]);
    takes = 0;
    to = hos_co_reset_at(block), memset(mem + to, 4, 0x90), hos_co_reset_done();
    CHECK(mem[block] == 4 && mem[block + 0x8f] == 4 && mem[block + 0x90] != 4 && a64_dirty[5] && a64_dirty[6]);
    reset_to = 0, hos_co_reset_done();
    CHECK(!reset_to && hos_co_reset_at(0) == 0);
    /* the marks: those in the ranges, left as they are, `most` at most */
    memset(a64_dirty, 0, sizeof a64_dirty);
    a64_dirty[9] = a64_dirty[10] = a64_dirty[31] = a64_dirty[40] = a64_dirty[255] = 1;
    const uint64_t ranges[3][2] = {{9 << 12, 10 << 12}, {(16 << 12) + 5, (31 << 12) + 1}, {200 << 12, 1ull << 40}};
    uint32_t pages[8];
    CHECK(hos_co_peek_written(ranges, 3, pages, 8) == 3 && pages[0] == 9 && pages[1] == 31 && pages[2] == 255 && a64_dirty[9] && a64_dirty[255]);
    CHECK(hos_co_peek_written(ranges, 3, pages, 2) == 2);
    /* R4: the record of the frame before last, where that is known to be one */
    const uint64_t rec[2] = {0x10000, 0x20000};
    uint32_t want = 100;
    for (int n = 0; n < 6; n++, want++) {
        const uint32_t newest = want, older = want - 1;
        memcpy(mem + rec[n & 1] + 0x1540, &newest, 4), memcpy(mem + rec[~n & 1] + 0x1540, &older, 4);
        CHECK(hos_co_depth_pick(0x9000, rec[n & 1], newest, want, 1) == (n == 0));
    }
    CHECK(hos_co_depth_pick(0x9000, rec[0], want - 1, want, 0) == 1 && hos_co_depth_pick(0x9000, rec[1], want - 2, want, 0) == 0);
    return bad != 0;
}
"""


class Host(unittest.TestCase):
    def run_host(self, source, mode):
        files = {"host/hos.h": HOS, "host/oot_console_order.c": source, "gpu/vk/vk_api.h": INTERFACE,
                 "host/main.c": HOST_MAIN.replace("MODE)", "%d)" % mode).replace("mode = MODE;", "mode = %d;" % mode).replace("hos_co_mode == MODE", "hos_co_mode == %d" % mode)
                 .replace("!MODE", "!%d" % mode)}
        return build_and_run(self, files, ["host/oot_console_order.c", "host/main.c"])

    def test_host(self):
        source = (ROOT / "host/oot_console_order.c").read_text(encoding="utf-8")
        for mode in (0, 7):
            code, out = self.run_host(source, mode)
            self.assertEqual((code, out), (0, ""), "mode %d" % mode)
        for what, old, new in (
                ("a count left is zeroed", "o->slot = at, left_as_it_is = 1;", "o->slot = at;"),
                ("a count read twice", "v = word_at(o->slot), zero_at(o->slot);", "v = word_at(o->slot);"),
                ("another object's slot", "if (age > COUNTS_GONE) o->slot = 0, o->last = 0;", ""),
                ("the exposure's sums not waited for", "|| lr == 0x80357d10ULL;", "|| lr == 0x80357d10ULL || lr == 0x80357d58ULL;"),
                ("a reset the GPU does not take", "reset_real, reset_shadow) <= 0", "reset_real, reset_shadow) < 0"),
                ("the light's late record left out", "return taken ? taken : hos_oot_light_late(stamp, want);", "return taken;"),
                ("the light's record of either frame", "word_at(other + 0x1540) == want - 1", "word_at(other + 0x1540) == want"),
                ("a second thread goes on before the wait is paid", "    mkwvk_co_hook(CO_HOOK_PAY, (uint64_t)place, 0);\n    __atomic_store_n(&hos_co_owed, 0, __ATOMIC_RELEASE);\n",
                 "    __atomic_store_n(&hos_co_owed, 0, __ATOMIC_RELEASE);\n    mkwvk_co_hook(CO_HOOK_PAY, (uint64_t)place, 0);\n"),
                ("any thread owes", "if (!m || !hos_nvn_main_thread()) return;", "if (!m) return;"),
                ("the marks taken", "pages[got++] = (uint32_t)p;", "pages[got++] = (uint32_t)p, a64_dirty[p] = 0;")):
            self.assertEqual(source.count(old), 1, what)
            self.assertNotEqual(self.run_host(source.replace(old, new), 7)[0], 0, "the control '%s' passes" % what)


if __name__ == "__main__":
    unittest.main()
