"""The biquad filter on a mix (host/nn_audio.c, Longshot #3476): the game's calls, the updates' queue and the filter, cut from their source.

python -I -B tests/test_audio_mix_biquad.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
from srccut import between, block  # noqa: E402

HEAD = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../gpu/vk/compat/hyrule_env.h"
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; } Ctx;
#define HLE(sym) static void sym(Ctx *c)
#define ARG(i) (c->x[i])
#define RET(v) (c->x[0] = (uint64_t)(v))
static uint8_t guest[0x1000];   /* (the guest's memory: addresses 0x100 to 0x1000) */
#define GP(a) ((void *)(guest + (a)))
#define G64(a) (*(uint64_t *)GP(a))
#define hos_guest_range(a, n) ((a) >= 0x100 && (a) + (n) <= sizeof guest ? GP(a) : NULL)
#define hos_log(...) ((void)0)
static void au_lock(void) {}
static void au_unlock(void) {}
"""

MAIN = r"""
enum { MIX = 0x100, FILTER = 0x200, PARAM = 0x300, IN = 0x400, OUT = 0x410 };
#define CALL(f, ...) (memset(&g, 0, sizeof g), memcpy(g.x, (uint64_t[]){__VA_ARGS__}, sizeof((uint64_t[]){__VA_ARGS__})), f(&g), g.x[0])
static Ctx g;
static void param(int on, float b0, float b1, float b2, float a0, float a1) {
    const float v[5] = {b0, b1, b2, a0, a1};
    guest[PARAM] = (uint8_t)on;
    memcpy(guest + PARAM + 4, v, sizeof v);
    CALL(_ZN2nn5audio24SetBiquadFilterParameterEPNS0_16BiquadFilterTypeERKNS0_22TBiquadFilterParameterIfEE, FILTER, PARAM);
    memset(guest + PARAM, 0xEE, 24);   /* (the game reuses it before the update) */
}
static void map(int n, const char *in, const char *out) {
    memcpy(guest + IN, in, (size_t)n), memcpy(guest + OUT, out, (size_t)n);
    CALL(_ZN2nn5audio26SetBiquadFilterInputOutputEPNS0_16BiquadFilterTypeEPKaS4_i, FILTER, IN, OUT, (uint64_t)n);
}
static uint64_t add(void) { return CALL(_ZN2nn5audio15AddBiquadFilterEPNS0_19AudioRendererConfigEPNS0_16BiquadFilterTypeEPNS0_10SubMixTypeE, 1, FILTER, MIX); }
static void enable(int on) { CALL(_ZN2nn5audio22SetBiquadFilterEnabledEPNS0_16BiquadFilterTypeEb, FILTER, (uint64_t)on); }
static int enabled(void) { return (int)CALL(_ZN2nn5audio21IsBiquadFilterEnabledEPKNS0_16BiquadFilterTypeE, FILTER); }
static void fill(int b, float v) { for (int i = 0; i < FRAME; i++) mixes[3].buf[b][i] = v; }
static void frame(float v) { fill(0, v), fill(1, -v), effects_frame(3); }
#define AT(b, i) ((double)mixes[3].buf[b][i])
/* the filter's gain at f Hz, over a second of a sine */
static double gain(double f) {
    double e = 0, x = 0;
    for (int k = 0; k < 200; k++) {
        for (int i = 0; i < FRAME; i++) mixes[3].buf[0][i] = (float)(0.25 * sin(2 * M_PI * f * (k * FRAME + i) / RATE));
        for (int i = 0; i < FRAME; i++) x += AT(0, i) * AT(0, i);
        effects_frame(3);
        for (int i = 0; i < FRAME; i++) e += AT(0, i) * AT(0, i);
    }
    return 10 * log10(e / x);
}
int main(int argc, char **argv) {
    (void)argc;
    mixes[3].used = 1, mixes[3].buffers = 4;
    put_handle(MIX, K_MIX, 3);
    const char *what = argv[1];
    if (add()) printf("refused "), exit(1);
    if (!strcmp(what, "update")) {   /* nothing before the update; then a one-pole low pass; each channel its own history */
        map(2, "\0\1", "\0\1"), param(1, 0.5f, 0, 0, 0.5f, 0);
        frame(0.5f), printf("%.4f ", AT(0, 0));
        commit();
        frame(0.5f), printf("%.4f %.4f %.4f %.4f ", AT(0, 0), AT(0, 1), AT(0, 239), AT(1, 1));
        frame(0.5f), printf("%.4f", AT(0, 0));
    } else if (!strcmp(what, "swap")) {   /* a map that swaps two buffers, filtered and switched off */
        map(2, "\0\1", "\1\0"), param(1, 1, 0, 0, 0, 0), commit();
        frame(0.25f), printf("%.2f %.2f ", AT(0, 5), AT(1, 5));
        enable(0), commit();
        frame(0.25f), printf("%.2f %.2f %d", AT(0, 5), AT(1, 5), enabled());
    } else if (!strcmp(what, "history")) {   /* kept while its values slide, started over when it is turned on */
        map(1, "\0", "\0"), param(1, 0.5f, 0, 0, 0.5f, 0), commit(), frame(0.5f);
        param(1, 0.25f, 0, 0, 0.75f, 0), commit(), frame(0.5f), printf("%.4f ", AT(0, 0));
        param(0, 0.25f, 0, 0, 0.75f, 0), commit(), frame(0.5f), printf("%.4f ", AT(0, 0));
        param(1, 0.25f, 0, 0, 0.75f, 0), commit(), frame(0.5f), printf("%.4f ", AT(0, 0));
        enable(1), commit(), frame(0.5f), printf("%.4f", AT(0, 0));
    } else if (!strcmp(what, "removed")) {   /* until the update; the slot is free again; a released mix runs none */
        map(1, "\0", "\0"), param(1, 0, 0, 0, 0, 0), commit();
        frame(0.5f), printf("%.2f ", AT(0, 0));
        CALL(_ZN2nn5audio18RemoveBiquadFilterEPNS0_19AudioRendererConfigEPNS0_16BiquadFilterTypeEPNS0_10SubMixTypeE, 1, FILTER, MIX);
        frame(0.5f), printf("%.2f ", AT(0, 0));
        commit(), frame(0.5f), printf("%.2f %d ", AT(0, 0), mix_biquads[0].used);
        add(), map(1, "\0", "\0"), param(1, 0, 0, 0, 0, 0), commit();
        const Cmd k = {.op = OP_MIX_RELEASE, .idx = 3};
        apply(&k), mixes[3].used = 1, frame(0.5f), printf("%.2f", AT(0, 0));
    } else if (!strcmp(what, "wild")) {   /* a buffer the mix lacks, a value that is not a number, a filter that runs away */
        map(2, "\0\11", "\0\1"), param(1, 0, 0, 0, 0, 0), commit(), frame(0.5f), printf("%.2f ", AT(0, 0));
        map(1, "\0", "\0"), param(1, 1, 0, 0, NAN, 0), commit(), frame(0.5f), printf("%.2f ", AT(0, 0));
        param(1, 1, 0, 0, 1.99f, 1.99f), commit();
        int bad = 0;
        for (int k = 0; k < 50; k++) { frame(0.5f); for (int i = 0; i < FRAME; i++) bad += !isfinite(AT(0, i)); }
        printf("%d", bad);
    } else {   /* a second-order low pass at 6 kHz (Butterworth): its gain at three frequencies */
        const double w = tan(M_PI * 6000 / RATE), q = sqrt(2.0), n = 1 / (1 + q * w + w * w);
        map(1, "\0", "\0");
        param(1, (float)(w * w * n), (float)(2 * w * w * n), (float)(w * w * n), (float)(-2 * (w * w - 1) * n), (float)(-(1 - q * w + w * w) * n));
        commit();
        printf("%.1f %.1f %.1f", gain(500) + 0.0, gain(6000), gain(15000));
    }
    return 0;
}
"""


class MixBiquad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("clang") or shutil.which("gcc")
        if not cc:
            raise unittest.SkipTest("no C compiler")
        text = (ROOT / "host/nn_audio.c").read_text(encoding="utf-8")
        parts = [HEAD, between(text, "#define FRAME 240 ", "static CRITICAL_SECTION lock;"),
                 "static Voice voices[MAX_VOICES];\nstatic Mix mixes[MAX_MIXES];\nstatic Splitter splitters[MAX_SPLITTERS];\n"
                 "static uint64_t split_bq_epoch;\nstatic int sink_mix = -1;\n"
                 "typedef struct { int used, mix; uint64_t order; } Reverb;\n"
                 "static uint64_t effect_order;\n"
                 "static void release_wb(Voice *v, uint64_t wb) { (void)v, (void)wb; }\n#define MAX_EFFECTS 16\nstatic Reverb reverbs[MAX_EFFECTS];\n"
                 "static void reverb_frame(Reverb *r, Mix *m) { (void)r, (void)m; }",
                 between(text, "static void put_handle(uint64_t obj, int kind, int index) {", "static int pool_index(uint64_t obj);"),
                 block(text, "static int mix_index(uint64_t obj) {"),
                 between(text, "/* ---- Aux: the game supplies the processing", "/* ---- the mixer ---"),
                 between(text, "enum { OP_VOICE_RELEASE,", "/* The mixer's next deadline."),
                 block(text, "static void read_float_biquad(Cmd *k, uint64_t p) {"),
                 between(text, "/* ---- BiquadFilter: AddBiquadFilter(config,", "/* ---- other effects ---")]
        cls.tmp = tempfile.TemporaryDirectory(prefix="hyrule-biquad-")
        src, cls.binary = Path(cls.tmp.name) / "biquad.c", Path(cls.tmp.name) / "biquad.exe"
        src.write_text("\n".join(parts) + MAIN, encoding="utf-8")
        build = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-O2", "-I", str(ROOT / "host"),
                                str(src), "-o", str(cls.binary), "-lm"], text=True, capture_output=True)
        if build.returncode:
            raise AssertionError(build.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def case(self, name, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
        full.update(env)
        run = subprocess.run([str(self.binary), name], text=True, capture_output=True, timeout=30, env=full)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def test_takes_effect_at_the_update(self):
        self.assertEqual(self.case("update"), "0.5000 0.2500 0.3750 0.5000 -0.3750 0.5000")

    def test_a_map_that_swaps(self):
        self.assertEqual(self.case("swap"), "-0.25 0.25 -0.25 0.25 0")

    def test_its_history(self):
        self.assertEqual(self.case("history"), "0.5000 0.5000 0.1250 0.1250")

    def test_removed(self):
        self.assertEqual(self.case("removed"), "0.00 0.00 0.50 0 0.50")

    def test_what_it_cannot_take(self):
        self.assertEqual(self.case("wild"), "0.50 0.50 0")

    def test_a_low_pass(self):
        low, corner, high = (float(v) for v in self.case("gain").split())
        self.assertAlmostEqual(low, 0, delta=0.1)
        self.assertAlmostEqual(corner, -3, delta=0.2)
        self.assertLess(high, -20)

    def test_left_out(self):
        self.assertEqual(self.case("update", HOS_AUDIO_NO_EFFECTS="1"), "0.5000 0.5000 0.5000 0.5000 -0.5000 0.5000")


if __name__ == "__main__":
    unittest.main()
