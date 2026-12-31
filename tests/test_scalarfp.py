"""nx2/scalarfp.py (A64_SCALAR_FP: float results stay in vector registers) and nx2/fp_native.py's level 2 (RX_FP_NATIVE=2: the float
helpers are host instructions in the hot functions too), game-free.

Text, no compiler but the emitter's: the words below are lifted as nx2/lift.py does (a64emit, op_text, hot_text), and
  - each rule of scalarfp.RULES takes the text the kit writes today for its instructions, that rule and no other; a second edit changes
    nothing; two instructions one after the other are edited as each alone (no match runs on into the next); A64_SCALAR_FP=0 changes nothing;
  - text that is only nearly that form stays as it is (UNLIKE), and a float result no rule knows is counted;
  - level 2 has an entry for every scalar helper the lift makes, the same for the cold, the hot and the fast regions' names; levels 0 and 1
    write what they wrote (no word of HOST in them);
  - the lift tells the host after every write of FPCR, a register kept as a C local too (a64_lift.FPCR_SET).

C (skipped without a compiler or on a host that is not x86-64; tests/scalarfp_test.c), on random registers, half of them special values
(zeros, subnormals, the smallest normals, infinities, NaNs, the largest), FPCR.FZ off and on with MXCSR following it:
  - scalarfp's text against the kit's, both at level 1: every register, flag and byte of memory the same;
  - level 2 (cold and hot text) against the exact integer bodies (level 0, FPX off).
The only differences let through are counted by name: a NaN lane that is a NaN with other bits, and under FZ the smallest normal where Arm
has a zero (a product that rounds up to it: x86 looks after rounding, Arm before). FPSR is not compared: level 1 and 2 do not keep it.
It has teeth: broken copies of the headers (FAULTS) must each fail.

    python -I -B tests/test_scalarfp.py [--cc clang] [--cxx clang++] [--random 5000] [--no-faults]
"""
import argparse
import os
import platform
import re
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "nx2"))
for _n in ("A64_SCALAR_FP", "RX_FP_NATIVE", "A64_NATIVE_FP"):
    os.environ.pop(_n, None)
import test_fpx_sticky as fs  # noqa: E402  (its compiler, target, build and run helpers; its paths on sys.path)

SEED = 20261229
WORDS = {   # (the rule of nx2/scalarfp.py that has to take it: the instructions, each with its word)
    "arith32": (
        ("fmul s20, s1, s2", 0x1E220834), ("fnmul s1, s1, s2", 0x1E228821), ("fdiv s3, s4, s5", 0x1E251883),
        ("fmadd s6, s7, s8, s9", 0x1F0824E6), ("fmsub s6, s7, s8, s6", 0x1F0898E6), ("fnmadd s10, s11, s12, s13", 0x1F2C356A),
        ("fnmsub s10, s10, s12, s13", 0x1F2CB54A), 
    ),
    "arith64": (
        ("fmul d20, d1, d2", 0x1E620834), ("fnmul d1, d1, d2", 0x1E628821), ("fdiv d3, d4, d5", 0x1E651883),
        ("fmadd d6, d7, d8, d9", 0x1F4824E6), ("fmsub d6, d7, d8, d6", 0x1F4898E6), ("fnmadd d10, d11, d12, d13", 0x1F6C356A),
    ),
    "sum32": (
        ("fadd s0, s1, s2", 0x1E222820), ("fsub s1, s1, s1", 0x1E213821),
    ),
    "sum32x2": (
        ("faddp v3.2s, v4.2s, v5.2s", 0x2E25D483), ("faddp v5.2s, v5.2s, v5.2s", 0x2E25D4A5),
    ),
    "sum32x4": (
        ("faddp v6.4s, v7.4s, v8.4s", 0x6E28D4E6),
    ),
    "sum64": (
        ("fadd d9, d10, d11", 0x1E6B2949), ("fsub d10, d10, d11", 0x1E6B394A),
    ),
    "move32": (
        ("fmov s12, s13", 0x1E2041AC), ("fabs s13, s13", 0x1E20C1AD), ("fneg s14, s15", 0x1E2141EE),
    ),
    "move64": (
        ("fmov d12, d13", 0x1E6041AC), ("fabs d13, d13", 0x1E60C1AD), ("fneg d14, d15", 0x1E6141EE),
    ),
    "from_gpr32": (
        ("fmov s16, w3", 0x1E270070), 
    ),
    "from_gpr64": (
        ("fmov d16, x3", 0x9E670070),
    ),
    "itof32": (
        ("scvtf s18, w4", 0x1E220092), ("ucvtf s18, w5", 0x1E2300B2), ("scvtf s19, x4", 0x9E220093),
    ),
    "itof64": (
        ("scvtf d18, w4", 0x1E620092), ("ucvtf d18, w5", 0x1E6300B2), ("scvtf d19, x4", 0x9E620093),
    ),
    "fcsel32": (
        ("fcsel s20, s21, s22, lt", 0x1E36BEB4), ("fcsel s21, s21, s22, eq", 0x1E360EB5),
    ),
    "lanes1": (
        ("fsqrt s23, s24", 0x1E21C317), ("scvtf s24, s24", 0x5E21DB18), ("ucvtf s25, s24", 0x7E21DB19),
    ),
    "lanes2": (
        ("scvtf v26.2s, v27.2s", 0x0E21DB7A), ("ucvtf v27.2s, v27.2s", 0x2E21DB7B),
    ),
    "lanes4": (
        ("scvtf v28.4s, v29.4s", 0x4E21DBBC), ("ucvtf v29.4s, v29.4s", 0x6E21DBBD),
    ),
    "elem1": (
        ("fmul s14, s15, v16.s[3]", 0x5FB099EE), ("fmul s15, s15, v15.s[1]", 0x5FAF91EF), ("fmla s16, s17, v18.s[2]", 0x5F921A30),
        ("fmls s17, s17, v18.s[0]", 0x5F925231),
    ),
    "elem2": (
        ("fmul v18.2s, v19.2s, v20.s[1]", 0x0FB49272), ("fmla v19.2s, v19.2s, v20.s[3]", 0x0FB41A73),
        ("fmls v20.2s, v21.2s, v20.s[2]", 0x0F945AB4),
    ),
    "zip2": (
        ("zip1 v0.2s, v1.2s, v2.2s", 0x0E823820), ("zip2 v1.2s, v1.2s, v2.2s", 0x0E827821), ("trn1 v2.2s, v1.2s, v2.2s", 0x0E822822),
    ),
    "zip4": (
        ("zip1 v3.4s, v4.4s, v5.4s", 0x4E853883), ("zip2 v4.4s, v4.4s, v5.4s", 0x4E857884), ("uzp1 v5.4s, v4.4s, v5.4s", 0x4E851885),
        ("uzp2 v6.4s, v6.4s, v6.4s", 0x4E8658C6), ("trn1 v7.4s, v8.4s, v9.4s", 0x4E892907), ("trn2 v7.4s, v8.4s, v9.4s", 0x4E896907),
    ),
    "ins": (
        ("mov v10.s[3], v11.s[0]", 0x6E1C056A), ("mov v10.s[1], v10.s[2]", 0x6E0C454A), ("mov v12.d[1], v13.d[0]", 0x6E1805AC),
        ("mov v12.d[0], v13.d[1]", 0x6E0845AC), ("mov v14.h[7], v15.h[2]", 0x6E1E25EE), ("mov v15.b[9], v14.b[15]", 0x6E137DCF),
    ),
    "lane": (
        ("mov s16, v17.s[3]", 0x5E1C0630), ("mov s17, v17.s[1]", 0x5E0C0631), ("mov d18, v19.d[1]", 0x5E180672),
    ),
    "str16": (
        ("str q20, [x6, #32]", 0x3D8008D4), ("stur q21, [x6, #-7]", 0x3C9F90D5), ("stp q22, q23, [x7, #64]", 0xAD025CF6),
    ),
    "bits": (
        ("and v24.16b, v25.16b, v26.16b", 0x4E3A1F38), ("orr v25.16b, v25.16b, v26.16b", 0x4EBA1F39),
        ("eor v26.16b, v25.16b, v26.16b", 0x6E3A1F3A), ("bic v27.16b, v28.16b, v29.16b", 0x4E7D1F9B),
        ("orn v28.16b, v28.16b, v29.16b", 0x4EFD1F9C), ("bsl v29.16b, v30.16b, v31.16b", 0x6E7F1FDD),
        ("bit v30.16b, v30.16b, v31.16b", 0x6EBF1FDE), ("bif v31.16b, v30.16b, v29.16b", 0x6EFD1FDF),
    ),
}
MORE = (   # (float instructions no rule is asked about: RX_FP_NATIVE=2 against the exact bodies)
    ("fmul d1, d2, v3.d[1]", 0x5FC39841), ("fadd v3.2s, v4.2s, v5.2s", 0x0E25D483), ("fsub v5.2s, v4.2s, v5.2s", 0x0EA5D485),
    ("fmov s17, wzr", 0x1E2703F1), ("fadd v3.2d, v4.2d, v5.2d", 0x4E65D483), ("fmul v4.2d, v4.2d, v5.2d", 0x6E65DC84),
    ("fadd v0.4s, v1.4s, v2.4s", 0x4E22D420), ("fsub v1.4s, v1.4s, v2.4s", 0x4EA2D421), ("fmul v2.4s, v1.4s, v2.4s", 0x6E22DC22),
    ("fmul v3.2s, v4.2s, v5.2s", 0x2E25DC83), ("fdiv v4.4s, v4.4s, v5.4s", 0x6E25FC84), ("fdiv v5.2s, v4.2s, v5.2s", 0x2E25FC85),
    ("fmla v6.4s, v7.4s, v8.4s", 0x4E28CCE6), ("fmla v7.2s, v7.2s, v8.2s", 0x0E28CCE7), ("fmls v8.4s, v7.4s, v8.4s", 0x4EA8CCE8),
    ("fmls v9.2s, v10.2s, v11.2s", 0x0EABCD49), ("fmul v10.4s, v10.4s, v11.s[2]", 0x4F8B994A),
    ("fmul v11.2s, v10.2s, v11.s[1]", 0x0FAB914B), ("fmla v12.4s, v13.4s, v14.s[3]", 0x4FAE19AC),
    ("fmla v13.2s, v13.2s, v14.s[0]", 0x0F8E11AD), ("fmls v14.4s, v13.4s, v14.s[1]", 0x4FAE51AE),
    ("fmls v15.2s, v16.2s, v17.s[2]", 0x0F915A0F), ("fsqrt d18, d19", 0x1E61C272), ("fnmsub d10, d10, d12, d13", 0x1F6CB54A),
    ("frecps s20, s21, s22", 0x5E36FEB4), ("frsqrts s21, s21, s22", 0x5EB6FEB5), ("frecps v22.4s, v23.4s, v24.4s", 0x4E38FEF6),
    ("frsqrts v23.2s, v23.2s, v24.2s", 0x0EB8FEF7), ("frecpe s24, s25", 0x5EA1DB38), ("frsqrte s25, s25", 0x7EA1DB39),
    ("fcvt s26, d27", 0x1E62437A), ("fcvt d27, s27", 0x1E22C37B), ("fcmp s28, s29", 0x1E3D2380), ("fcmp s28, #0.0", 0x1E202388),
    ("fcmpe s29, s29", 0x1E3D23B0), ("fcmp d28, d29", 0x1E7D2380), ("fcmpe d28, #0.0", 0x1E602398),
    ("fccmp s1, s2, #4, ne", 0x1E221424), ("fcmeq v0.4s, v1.4s, v2.4s", 0x4E22E420), ("fcmgt v1.4s, v1.4s, v2.4s", 0x6EA2E421),
    ("fcmge v2.2s, v1.2s, v2.2s", 0x2E22E422), ("fcmeq v3.4s, v4.4s, #0.0", 0x4EA0D883), ("fcmgt v4.4s, v4.4s, #0.0", 0x4EA0C884),
    ("fcmlt v5.4s, v4.4s, #0.0", 0x4EA0E885), ("fcmle v6.2s, v7.2s, #0.0", 0x2EA0D8E6), ("fcvtzs w8, s9", 0x1E380128),
    ("fcvtzu w8, s9", 0x1E390128), ("fcvtzs x8, s9", 0x9E380128), ("fcvtzu x8, s9", 0x9E390128), ("fcvtzs w8, d9", 0x1E780128),
    ("fcvtzu w8, d9", 0x1E790128), ("fcvtzs x8, d9", 0x9E780128), ("fcvtzs v10.4s, v11.4s", 0x4EA1B96A),
    ("fcvtzu v11.2s, v11.2s", 0x2EA1B96B), ("fcvtas w9, s10", 0x1E240149), ("fcvtms w9, s10", 0x1E300149),
    ("fcvtps w9, s10", 0x1E280149), ("fcvtzs w9, s10, #8", 0x1E18E149), ("scvtf s11, w9, #8", 0x1E02E12B),
    ("ucvtf s11, x9", 0x9E23012B), ("ucvtf d11, x9", 0x9E63012B), ("scvtf v12.4s, v13.4s, #8", 0x4F38E5AC),
    ("fmax s12, s13, s14", 0x1E2E49AC), ("fminnm s13, s13, s14", 0x1E2E79AD), ("fmax v14.4s, v15.4s, v16.4s", 0x4E30F5EE),
    ("fmin d15, d16, d17", 0x1E715A0F), ("frintm s16, s17", 0x1E254230), ("frintp s16, s17", 0x1E24C230),
    ("frintz v17.4s, v18.4s", 0x4EA19A51), ("fabd s18, s19, s20", 0x7EB4D672), ("faddp s19, v20.2s", 0x7E30DA93),
    ("fsqrt v20.4s, v21.4s", 0x6EA1FAB4),
)
# (rule: what its text is turned into, pattern and replacement, so that it is no longer that rule's form: the text must stay as it is)
OTHER_OP = (r"\(c,_a", "_odd(c,_a")
UNLIKE = {
    "arith32": (OTHER_OP,), "arith64": (OTHER_OP,), "sum32": ((r"_r\[4\]=\{0\}", "_r[4]"), OTHER_OP),
    "sum32x2": ((r"_r\[4\]=\{0\}", "_r[4]"), (r"_r\[1\]=", "_r[2]=")), "sum32x4": ((r"_r\[3\]=", "_r[2]="),),
    "sum64": ((r"_r\[2\]=\{0\}", "_r[2]"),), "lanes1": ((r"_r\[4\]=\{0\}", "_r[4]"), (r"_(i|lane)<1", r"_\1<3")),
    "lanes2": ((r"_(i|lane)<2", r"_\1<3"),), "lanes4": ((r"_(i|lane)<4", r"_\1<3"),),
    "elem1": ((r"_r\[1\]", "_r[4]"),), "elem2": ((r"_i<2", "_i<1"),), "ins": ((r"_d\+\d+,_s\+\d+,\d+", "_d+3,_s+2,2"),), "lane": ((r"_s\+\d+,", "_s+13,"),),
    "str16": ((r"(c->vreg\[)(\d+)(\]\[1\]\))", r"\g<1>0\g<3>"),),
    "bits": ((r"\[1\](\)*;)", r"[0]\1"), (r"a64_vset128\((c->vreg\[\d+\]),", r"a64_vset128(\1,1ULL+")),
}
# (name, header, its text, the broken form): each must be found once and its build must fail
FAULTS = (
    ("a lane's store leaves the rest of the register", "l3", "a64_fpx.h", "{ _mm_storeu_ps((float *)d, _mm_set_ss(recomp_fpx_f(v))); }", "{ _mm_store_ss((float *)d, _mm_set_ss(recomp_fpx_f(v))); }"),
    ("two lanes the wrong way round", "l3", "a64_fpx.h", "_mm_unpacklo_ps(_mm_set_ss(recomp_fpx_f(a)), _mm_set_ss(recomp_fpx_f(b)))", "_mm_unpacklo_ps(_mm_set_ss(recomp_fpx_f(b)), _mm_set_ss(recomp_fpx_f(a)))"),
    ("an element move takes the wrong element", "l3", "a64_fpx.h", "x[o >> 2 & 3] = y[p >> 2 & 3]", "x[o >> 2 & 3] = y[o >> 2 & 3]"),
    ("FRSQRTS of infinity times zero", "l4", "a64_fpx.h", "(r & 0x7f800000u) != 0x7f800000u) ? r : recomp_fpe_rsqrts32(c, a, b)", "1) ? r : recomp_fpe_rsqrts32(c, a, b)"),
    ("FRECPS of infinity times zero", "l4", "a64_fpx.h", "RECOMP_LIKELY(r == r) ? recomp_fpx_fb(r) : recomp_fpe_recps32(c, a, b)", "1 ? recomp_fpx_fb(r) : recomp_fpe_recps32(c, a, b)"),
    ("a conversion out of range", "l4", "a64_fpx.h", "if (RECOMP_LIKELY((uint64_t)r <= 0xffffffffull)) return (uint64_t)r;\n    }\n    return recomp_fp_to_int", "return (uint64_t)r;\n    }\n    return recomp_fp_to_int"),
    ("FMLS that adds", "l4", "a64_fpx.h", "_mm_fmadd_ps(a64_h_neg(a64_h_ld(n, k)), a64_h_el(m, k), a64_h_ld(d, k))", "_mm_fmadd_ps(a64_h_ld(n, k), a64_h_el(m, k), a64_h_ld(d, k))"),
    ("a flipped sign folded into the multiply-add (a NaN keeps its own)", "l4", "a64_fpx.h", "A64_H_HIDE(x); A64_H_HIDE(y); return recomp_fpx_fb(", "return recomp_fpx_fb("),
    ("the root of a negative number is the host's NaN", "l4", "a64_fpx.h", "x != x ? recomp_fpx_fb(r) : 0x7fc00000u", "x != x ? recomp_fpx_fb(r) : 0xffc00000u"),
)
# (the C of a variant: its text, and the headers it is compiled with)
VARIANTS = ("exact", "kit", "kit_hot", "l3", "l3_hot", "l4", "l4_hot")
HEADERS_OF = {"exact": "h0", "kit": "h1", "kit_hot": "h1", "l3": "h1", "l3_hot": "h1", "l4": "h2", "l4_hot": "h2"}


def fail(why):
    raise SystemExit("scalarfp: FAIL: " + why)


def check_text(scalarfp, a64_lift, texts):
    """texts: (rule or "", name, the lifted text). The rules on today's text, and on text that is only nearly it"""
    seen = {}
    for rule, name, cold in texts:
        for text in (cold, a64_lift.hot_text(cold)):
            st = {}
            new = scalarfp.edit(text, st)
            got = {k[len("scalarfp "):] for k in st}
            if rule and (got != {rule} or new == text):
                fail("%s: rule %s should take it, got %s: %s" % (name, rule, sorted(got), text[:400]))
            if scalarfp.edit(new) != new:
                fail("%s: a second edit changes the text again" % name)
            seen[name] = got
            for pat, to in UNLIKE.get(rule, ()):
                odd, n = re.subn(pat, to, text)
                if not n or odd == text:
                    fail("%s: the text has no %s any more" % (name, pat))
                if scalarfp.edit(odd) != odd:
                    fail("%s: %s made %s, and the rule still took it: %s" % (name, pat, to, scalarfp.edit(odd)[:400]))
    if set(WORDS) != {r[0] for r in scalarfp.RULES} | {"bits"}:
        fail("the words cover %s, the rules are %s" % (sorted(WORDS), sorted(r[0] for r in scalarfp.RULES)))
    if seen["fmul d1, d2, v3.d[1]"] != {"left"}:
        fail("a float result no rule takes is not counted: %s" % seen["fmul d1, d2, v3.d[1]"])
    alone = [(t, scalarfp.edit(t)) for _, _, t in texts]
    for a, a1 in alone:
        for b, b1 in alone:
            if scalarfp.edit(a + "\n" + b) != a1 + "\n" + b1:
                fail("two instructions are not edited as each alone:\n%s\n%s" % (a[:300], b[:300]))
    os.environ["A64_SCALAR_FP"] = "0"
    try:
        if any(scalarfp.edit(t) != t for _, _, t in texts):
            fail("A64_SCALAR_FP=0 changes the text")
    finally:
        del os.environ["A64_SCALAR_FP"]
    fpcr = "c->fpcr = (%s & 0xffffffffULL) | (c->fpcr & RECOMP_FPX_INHIBIT);"
    for reg in ("c->x[8]", "x8_"):
        if a64_lift.FPCR_SET.sub(a64_lift.FPCR_SYNC, fpcr % reg).count("hos_fpcr_sync(c)") != 1:
            fail("a write of FPCR from %s does not tell the host" % reg)


def native_headers(fp_native, tmp, used):
    """h1 and h2: the headers of h0 as RX_FP_NATIVE=1 and =2 write them; and level 2's names"""
    for lv in ("1", "2"):
        os.environ["RX_FP_NATIVE"] = lv
        fp_native.write(os.path.join(tmp, "h0"), os.path.join(tmp, "h" + lv))
    del os.environ["RX_FP_NATIVE"]
    read = [open(os.path.join(tmp, h, "a64_fpx.h"), encoding="utf-8").read() for h in ("h0", "h1", "h2")]
    if "A64_FP_HOST" in read[0] + read[1] or not read[2].startswith(read[1].rstrip("\n")):
        fail("level 1 is not what it was, or level 2 is not level 1 and HOST after it")
    macros = dict(re.findall(r"^#define (a64_\w+)(\(c.*)$", read[2], flags=re.M))
    for fast, exact, _, _ in sorted(used):
        shape = "%s_%s" % (fast, exact)
        to = {macros.get(p + shape) for p in ("a64_fpx_", "a64_fpx_hot_", "a64_fpx_nat_") + (("a64_ff_",) if shape in fp_native.IN_REGION else ())}
        if len(to) != 1 or None in to:
            fail("level 2: %s is not one and the same under all its names: %s" % (shape, to))


def generate(cxx, tmp, flags):
    dll = os.path.join(tmp, "a64emit.dll" if os.name == "nt" else "liba64emit.so")
    fs.build([cxx, "-std=c++20", "-O0", "-shared", "-Wno-everything", "-o", dll, os.path.join(fs.KIT, "lift", "a64emit.cpp")]
             + flags + ([] if os.name == "nt" else ["-fPIC"]), "a64emit")
    import build_emit
    build_emit.build = lambda force=False: dll
    import a64_lift
    import a64_rtgen
    import a64emit
    import fastfp
    import fastvec
    import fp_native
    import fpxkeep
    import insn
    import scalarfp
    import suyu_rt_fixes
    import vecfp
    insn.install()   # (as nx2/lift.py does)
    fastvec.install()
    vecfp.install()
    fastfp.install()
    suyu_rt_fixes.install()
    fpxkeep.install()
    a64_lift.NATIVE_FP = True   # (the lift's default; test_fpx_sticky turns it off for its own words)
    names = [(rule, name, w) for rule, ws in WORDS.items() for name, w in ws] + [("", name, w) for name, w in MORE]
    words = [(0x1000 + 4 * i, w) for i, (_, _, w) in enumerate(names)]
    used = set()
    try:
        os.makedirs(os.path.join(tmp, "h0"))
        a64_rtgen.write(os.path.join(tmp, "h0"))
        lifted, unknown = a64emit.translate(words)
        if any(unknown):
            fail("a64emit did not translate the guest words: %s" % unknown)
        cold = [a64_lift.op_text(t, used) for t in lifted]
        a64emit.lib().a64_config(1, 0)   # (FPX off: the exact bodies)
        try:
            exact, _ = a64emit.translate(words)
        finally:
            a64emit.lib().a64_config(1, 1)
    finally:
        if a64emit._lib is not None:   # (unloaded, so the folder can go)
            import _ctypes
            (_ctypes.FreeLibrary if os.name == "nt" else _ctypes.dlclose)(a64emit._lib._handle)
            a64emit._lib = None
    check_text(scalarfp, a64_lift, [(rule, name, t) for (rule, name, _), t in zip(names, cold)])
    with open(os.path.join(tmp, "h0", "a64_fpx.h"), "w", newline="\n") as f:
        f.write(a64_lift.fpx_header(used) + vecfp.HEADER + fastfp.FASTFP_HEADER + fastfp.FF_VX_HEADER + scalarfp.HEADER)   # (as the lift)
    with open(os.path.join(tmp, "h0", a64_lift.NATIVE_INC), "w", newline="\n") as f:
        f.write(a64_lift.native_header(used))
    native_headers(fp_native, tmp, used)
    hot = [a64_lift.hot_text(t) for t in cold]
    text = {"exact": exact, "kit": cold, "kit_hot": hot, "l3": [scalarfp.edit(t) for t in cold], "l3_hot": [scalarfp.edit(t) for t in hot]}
    text["l4"], text["l4_hot"] = text["l3"], text["l3_hot"]
    for v in VARIANTS:
        with open(os.path.join(tmp, v + ".c"), "w", newline="\n") as f:
            f.write('#include "a64.h"\n#include <math.h>\n%s' % ('#include "%s"\n' % a64_lift.NATIVE_INC if v.endswith("_hot") else ""))
            f.write("".join("static void g%d(Ctx *__restrict c) {\n%s\n}\n" % (i, t) for i, t in enumerate(text[v])))
            f.write("void (*const T_%s[])(Ctx *__restrict) = {%s};\n" % (v, ", ".join("g%d" % i for i in range(len(names)))))
    with open(os.path.join(tmp, "scalarfp_cases.h"), "w", newline="\n") as f:
        f.write("/* Generated by tests/test_scalarfp.py */\n")
        f.write("static const struct { const char *name; int dbl; } CASES[] = {%s};\n" % ", ".join(
            '{"%s", %d}' % (name, bool(re.match(r"\w+ (d\d|v\d+\.2d)", name))) for _, name, _ in names))
    return len(names)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cc")
    p.add_argument("--cxx")
    p.add_argument("--random", type=int, default=5000)
    p.add_argument("--no-faults", action="store_true")
    a = p.parse_args()
    t0 = time.time()
    cc = fs.compiler(a.cc, "CC", ("clang", "gcc", "cc"), "clang")
    cxx = fs.compiler(a.cxx, "CXX", ("clang++", "g++", "c++"), "clang++")
    if not cxx:
        print("scalarfp: skipped (no C++ compiler)")
        return
    with tempfile.TemporaryDirectory(prefix="hyrule-scalarfp-") as tmp:
        n = generate(cxx, tmp, fs.target_flags(cxx, tmp))
        print("scalarfp: %d instructions: the rules take today's text, and only it" % n)
        if platform.machine().lower() not in ("x86_64", "amd64") or not cc:
            print("scalarfp: text only (%s)" % ("no C compiler" if not cc else "not an x86-64 host: " + platform.machine()))
            return
        flags = [cc] + fs.target_flags(cc, tmp) + ["-march=x86-64-v3"] + fs.FLAGS + ["-w", "-D_CRT_SECURE_NO_WARNINGS", "-I" + os.path.join(fs.KIT, "rt")]
        if "clang" in os.path.basename(cc):
            flags.append("-fdenormal-fp-math=ieee")   # (ps5/build.py's: a subnormal is not folded away)

        def obj(src, headers, name):
            out = os.path.join(tmp, name + ".o")
            fs.build(flags + ["-I" + os.path.join(tmp, headers), "-I" + os.path.join(tmp, "h0"), "-I" + tmp, "-c", src, "-o", out], name)
            return out

        def link(objs, name):
            exe = os.path.join(tmp, name + ".exe")
            fs.build([cc] + fs.target_flags(cc, tmp) + objs + ["-o", exe], name)
            return exe
        objs = {v: obj(os.path.join(tmp, v + ".c"), HEADERS_OF[v], v) for v in VARIANTS}
        rest = [obj(os.path.join(ROOT, "tests", "scalarfp_test.c"), "h0", "driver"), obj(os.path.join(tmp, "h0", "a64_suyu.c"), "h0", "bodies")]
        r = fs.run([link(list(objs.values()) + rest, "scalarfp_test"), str(a.random), str(SEED)], timeout=1800)
        print(r.stdout.rstrip())
        if r.returncode == 3:   # (tests/x86_test_host.h)
            print("scalarfp: text only (this CPU is not x86-64-v3)")
            return
        if r.returncode:
            fail("exit %d" % r.returncode)
        for what, group, header, good, bad in () if a.no_faults else FAULTS:
            src = "h1" if group == "l3" else "h2"
            text = open(os.path.join(tmp, src, header), encoding="utf-8").read()
            if text.count(good) != 1:
                fail("fault %s: its text is in %s %d times" % (what, header, text.count(good)))
            broken = os.path.join(tmp, "broken")
            os.makedirs(broken, exist_ok=True)
            for h in os.listdir(os.path.join(tmp, "h0")) + ["a64_suyu.h", "a64_fpx.h"]:
                at = os.path.join(tmp, src, h) if os.path.isfile(os.path.join(tmp, src, h)) else os.path.join(tmp, "h0", h)
                t = open(at, encoding="utf-8").read()
                with open(os.path.join(broken, h), "w", encoding="utf-8", newline="\n") as f:
                    f.write(t.replace(good, bad) if h == header else t)
            hurt = dict(objs, **{v: obj(os.path.join(tmp, v + ".c"), "broken", v + "_broken") for v in (group, group + "_hot")})
            r = fs.run([link(list(hurt.values()) + rest, "scalarfp_broken"), str(min(a.random, 2000)), str(SEED)], timeout=1800)
            if r.returncode != 1:
                fail("the fault \"%s\" was not seen (exit %d)" % (what, r.returncode))
        print("scalarfp: pass in %.0f s%s" % (time.time() - t0, "" if a.no_faults else ", %d faults seen" % len(FAULTS)))


if __name__ == "__main__":
    main()
