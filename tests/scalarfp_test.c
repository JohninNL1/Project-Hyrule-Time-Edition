/* tests/test_scalarfp.py's driver. One table of functions per variant, a function per guest instruction (T_<variant>, generated):
     exact          the integer bodies (FPX off), the reference
     kit, kit_hot   the lift's own text, RX_FP_NATIVE=1
     l3, l3_hot     the same after nx2/scalarfp.py's edit
     l4, l4_hot     that text with RX_FP_NATIVE=2's headers
   l3 is held to kit (every register, flag, FPCR and the memory), l4 to exact. FPSR is left out: the native levels do not keep it.
   The sign of a NaN of l4 must be Arm's where kit has it so: the game keeps 0x7fc00000 as "not set" and compares it as an integer. Let through:
   another NaN altogether (of two NaN operands the compiler's order says which comes out, and it is not the same for every target); the two-lane
   forms, which kit sends to the exact bodies (there l4 is what kit's four-lane forms are); and one run in 200 of an instruction, for two NaN
   operands that differ in their sign only. (A sign lost is one run in 100 at the least.)
   scalarfp_test <n> <seed>. Exit 0: the same but for the differences counted by name; 1: another; 3: this CPU cannot run the build */
#include "a64.h"
#include <stdio.h>
#include <stdlib.h>
#include "x86_test_host.h"
#include "scalarfp_cases.h"

typedef void (*F)(Ctx *__restrict);
extern const F T_exact[], T_kit[], T_kit_hot[], T_l3[], T_l3_hot[], T_l4[], T_l4_hot[];
static const struct { const char *name; const F *a, *b; } PAIRS[] = {   /* (b against a) */
    {"l3 against the lift's own text", T_kit, T_l3}, {"l3 against the lift's own text, hot", T_kit_hot, T_l3_hot},
    {"level 2 against the exact bodies", T_exact, T_l4}, {"level 2 against the exact bodies, hot", T_exact, T_l4_hot},
};
enum { kLo = 0x10000, kLen = 1 << 16, kBase = kLo + 0x1000, kSpan = 256, kCases = sizeof CASES / sizeof CASES[0] };
static uint64_t rs;
static uint64_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static uint32_t below(uint32_t n) { return (uint32_t)(((rnd() >> 32) * n) >> 32); }
static uint32_t special32(void) {
    static const uint32_t e[] = {0, 1, 0x7fffff, 0x800000, 0x800001, 0x400000, 0x3f800000, 0x40000000, 0x40400000, 0x7f7fffff, 0x7f800000,
                                 0x7fc00000, 0x7f800001, 0x7fc12345, 0x4f000000, 0x4effffff, 0x4f800000, 0x5f000000, 0x3f7fffff, 0x20000000};
    return e[below(sizeof e / sizeof *e)] | (uint32_t)(rnd() & 0x80000000u);
}
static uint64_t special64(void) {
    static const uint64_t e[] = {0, 1, 0xfffffffffffffull, 0x10000000000000ull, 0x3ff0000000000000ull, 0x4000000000000000ull, 0x7fefffffffffffffull,
                                 0x7ff0000000000000ull, 0x7ff8000000000000ull, 0x7ff0000000000001ull, 0x41e0000000000000ull, 0x41dfffffffc00000ull,
                                 0x43e0000000000000ull, 0x380fffffffffffffull, 0x3810000000000000ull, 0x36a0000000000000ull, 0x47efffffffffffffull};
    return e[below(sizeof e / sizeof *e)] | (rnd() & 0x8000000000000000ull);
}
static uint32_t near32(void) { return (uint32_t)(rnd() & 0x80000000u) | (117 + below(20)) << 23 | (uint32_t)(rnd() >> 41); }
static uint32_t low32(void) { return (uint32_t)(rnd() & 0x80000000u) | (56 + below(16)) << 23 | (uint32_t)(rnd() >> 41); }   /* (products about 2^-126) */
static uint32_t lane(void) {
    switch (below(6)) { case 0: return special32(); case 1: return low32(); case 2: return (uint32_t)rnd(); default: return near32(); }
}
static uint64_t dlane(void) {
    switch (below(4)) { case 0: return special64(); case 1: return rnd();
    default: return (rnd() & 0x8000000000000000ull) | (uint64_t)(1013 + below(20)) << 52 | rnd() >> 12; }
}
static uint8_t memory[kSpan];
static void fill(Ctx *c, int fz) {
    memset(c, 0, sizeof *c);
    const int dbl = below(3) == 0;
    for (int r = 0; r < 32; r++)
        for (int k = 0; k < 2; k++) c->vreg[r][k] = dbl ? dlane() : (uint64_t)lane() << 32 | lane();
    for (int r = 0; r < 31; r++) c->x[r] = below(4) ? rnd() : (uint64_t)(int64_t)(int32_t)below(1000) - 500;
    c->x[6] = kBase + 32 + below(64);
    c->x[7] = kBase + below(4) * 16;
    c->n = below(2), c->z = below(2), c->c = below(2), c->v = below(2);
    c->fpcr = fz ? 1u << 24 : 0;
    for (int k = 0; k < kSpan; k++) memory[k] = (uint8_t)rnd();
}
static void run(F f, Ctx *c, int fz, int native, uint8_t *mem) {
    uint8_t *const at = (uint8_t *)A64_PTR(kBase);
    memcpy(at, memory, kSpan);
    _mm_setcsr(fz && native ? 0x9fc0 : 0x1f80);   /* (host/hos_thread.c hos_fpcr_sync; the exact bodies do it themselves) */
    f(c);
    _mm_setcsr(0x1f80);
    memcpy(mem, at, kSpan);
    c->fpsr = 0;
}
static int nan32(uint32_t v) { return (v & 0x7fffffff) > 0x7f800000; }
static int nan64(uint64_t v) { return (v & 0x7fffffffffffffffull) > 0x7ff0000000000000ull; }
/* 0 the same; 1 a NaN with other bits; 2 the smallest normal for Arm's zero, under FZ; 3 another value */
static int lane_class(uint32_t a, uint32_t b, int fz) {
    if (a == b) return 0;
    if (nan32(a) && nan32(b)) return 1;
    return fz && !(a << 1) && b == (a | 0x800000) ? 2 : 3;
}
static int classify(const Ctx *a, const Ctx *b, const uint8_t *ma, const uint8_t *mb, int fz, int dbl) {
    Ctx x = *a, y = *b;
    int worst = 0;
    for (int r = 0; r < 32; r++)
        for (int k = 0; k < 2; k++) {
            const uint64_t p = a->vreg[r][k], q = b->vreg[r][k];
            int one = 0;
            if (p != q && dbl) one = nan64(p) && nan64(q) ? 1 : fz && !(p << 1) && q == (p | 1ull << 52) ? 2 : 3;
            else if (p != q) {
                const int lo = lane_class((uint32_t)p, (uint32_t)q, fz), hi = lane_class((uint32_t)(p >> 32), (uint32_t)(q >> 32), fz);
                one = lo > hi ? lo : hi;
            }
            if (one > worst) worst = one;
            x.vreg[r][k] = y.vreg[r][k] = 0;
        }
    return memcmp(&x, &y, sizeof x) || memcmp(ma, mb, kSpan) ? 3 : worst;
}

/* every register that differs does so in the sign of its lanes only */
static int sign_only(const Ctx *a, const Ctx *b, int dbl) {
    for (int r = 0; r < 32; r++)
        for (int k = 0; k < 2; k++) if ((a->vreg[r][k] ^ b->vreg[r][k]) & (dbl ? 0x7fffffffffffffffull : 0x7fffffff7fffffffull)) return 0;
    return 1;
}

int main(int argc, char **argv) {
    if (!test_cpu_runs_build()) return 3;
    if (!test_map_at(A64_PTR(kLo), kLen)) { printf("no guest memory at %p\n", (void *)A64_PTR(kLo)); return 2; }
    const long n = argc > 1 ? atol(argv[1]) : 20000;
    int bad = 0;
    for (unsigned p = 0; p < sizeof PAIRS / sizeof *PAIRS; p++) {
        long long count[4] = {0, 0, 0, 0}, worse = 0, worse2 = 0, other = 0, lost = 0;
        rs = argc > 2 ? strtoull(argv[2], 0, 10) : 1;
        for (int i = 0; i < kCases; i++) {
            int shown = 0;
            long here = 0;
            for (long k = 0; k < n; k++) {
                static Ctx in, a, b;
                static uint8_t ma[kSpan], mb[kSpan];
                const int fz = (int)(k & 1);
                fill(&in, fz);
                a = b = in;
                run(PAIRS[p].a[i], &a, fz, PAIRS[p].a != T_exact, ma);
                run(PAIRS[p].b[i], &b, fz, 1, mb);
                const int what = classify(&a, &b, ma, mb, fz, CASES[i].dbl);
                count[what]++;
                if (what == 1 && PAIRS[p].a == T_exact) {
                    static Ctx t;
                    static uint8_t mt[kSpan];
                    t = in;
                    run(T_kit[i], &t, fz, 1, mt);
                    if (classify(&a, &t, ma, mt, fz, CASES[i].dbl) == 0) {
                        if (strstr(CASES[i].name, ".2s")) worse2++;
                        else if (sign_only(&a, &b, CASES[i].dbl)) worse++, here++;
                        else other++;
                    }
                }
                if (what == 3 && shown++ < 2) {
                    printf("%s: %s, FZ %d:", PAIRS[p].name, CASES[i].name, fz);
                    for (int r = 0; r < 32; r++) if (memcmp(a.vreg[r], b.vreg[r], 16))
                        printf(" v%d %016llx%016llx, wanted %016llx%016llx;", r, (unsigned long long)b.vreg[r][1], (unsigned long long)b.vreg[r][0],
                               (unsigned long long)a.vreg[r][1], (unsigned long long)a.vreg[r][0]);
                    for (int r = 0; r < 32; r++) if (a.x[r] != b.x[r])
                        printf(" x%d %llx, wanted %llx;", r, (unsigned long long)b.x[r], (unsigned long long)a.x[r]);
                    printf(" nzcv %d%d%d%d, wanted %d%d%d%d%s\n", b.n, b.z, b.c, b.v, a.n, a.z, a.c, a.v, memcmp(ma, mb, kSpan) ? "; memory" : "");
                }
            }
            if (here * 200 > n) printf("%s: %s: %ld of %ld runs lose the sign of a NaN that level 1 has as Arm\n", PAIRS[p].name, CASES[i].name, here, n), lost++;
        }
        printf("%s: %d instructions, %lld runs: the same %lld, a NaN's bits %lld, the smallest normal for a zero (FZ) %lld, another value %lld\n", PAIRS[p].name,
               (int)kCases, (long long)kCases * n, count[0], count[1], count[2], count[3]);
        if (PAIRS[p].a == T_exact) printf("    NaN bits that are Arm's at level 1 and not here: the sign only %lld, another NaN %lld, in two-lane forms %lld\n", worse, other, worse2);
        bad |= count[3] != 0 || lost != 0;
    }
    return bad;
}
