"""(Longshot #2666, #2736, #2895, #2903, #3474, #4640; adapted from upstream's game sites to this tree's lifter.after splices) Small fixes,
OoT 1.1.1 (build e0f3ccfa) only. Each checks the game's instruction words around its place and leaves the code alone when
they differ.

  - A reused box light starts neutral (#2666): the box light pool's acquire (f_831eaa90) hands a recycled light to its new
    owner with the previous owner's rotation, half-extents, blend vectors and dimming. A placed light without a parameter
    resource keeps them (Ganon's Castle's dark squares). After the pool's callback has returned, with x20 the light and both
    locks still held, those fields are reset to the constructor's values and the transform marked dirty. The splice is after
    the instruction at +0x80 (add x0, x20, #0x30: x20 is not changed), before the unlock call at +0x84: the same place as
    upstream's "before +0x80" site, without a splice behind a call.
  - Foliage impostor views blend (#2736): the performance path (f_80587c80) forces every change of impostor view to finish in
    one update (bit 16 set in w9 by the orr at +0x390), so trees pop between views. After that orr, the bit is the scene's
    own (w8) again, before the csel at +0x394 picks the flags.
  - A character's shadow map keeps one size (#2895, the game's half): f_8049dd00 makes the side of each shadow-casting
    character's map every frame from the camera's distance and stores it at the shadow object's +0x5e8, which the render
    target is made from. It drifts by a few texels nearly every frame, a new target each time. Between the csinc at +0x14ec
    and that store, host/oot_shadow.c hos_shadow_side rounds it up to a multiple of 64 (HOS_SHADOW_SIDE=0: the game's own).
  - A full pouch put back after the Trial of the Hero (#4640): f_8119d100 sets up the containers of the text flags with the
    length of a frame's list of changes in w3 (96) and of the ring beside it in w4; the game stops itself at a change that
    finds the list full. Before the function's first instruction host/oot_text_flags.c raises both (HOS_TEXT_FLAGS_ROOM).
    A dozen other kinds of flag have the same code: the allocator it calls, f_8119d200, tells it from theirs. The hook goes
    in by the lifter's entry_hooks (nx2/entry_hooks.py), not lifter.after, which only follows an instruction.
  - The sound stop queue's adder under the queue's own mutex (#3474): f_833316a0 is the one user of a sound module's stop queue
    that does not lock it. At its entry host/nn_os_sync.c hos_oot_sound_stop_add takes the mutex, calls the function again (it
    goes on into its code then: the mutex is its thread's) and gives it back (HOS_SOUND_QUEUE_LOCK=0: the game's own).
  - The software occlusion rasterizer on host code (#2903): f_808226e0 from +0x48c, the head of the loop over the rows of cells
    (x9: the row), to +0x117c, past the depth pyramid. At the first row host/oot_occ_raster.c does all of it and the code goes on
    at +0x117c, or declines and the lifted code runs (HOS_NATIVE_OCC_RASTER). The splice is after the loop's first instruction
    (cmp w3, #1, which only sets the flags of the branch behind it). install_jumps(), after the lifter's discovery: a jump needs
    its target in the same lifted function, with a label there.
"""
import bisect

BUILD_ID = "e0f3ccfaf50065ae4ea01eb5aeb13b1a45da3348"

BOX_FUNC = 0x831eaa90
BOX_SITE = BOX_FUNC + 0x80
BOX_WORDS = ((BOX_FUNC + 0x5c, (0x9100c280, 0x9429de5c)),
             (BOX_FUNC + 0x7c, (0xd63f0100, 0x9100c280, 0x9429de57, 0x91002260, 0x9429de55)))
BOX_HOOK = ("{ const uint64_t _box = c->x[20];"
            " if (_box && recomp_load64(c, _box) == 0x84baa5f8ULL) {"   # (the box light's vtable)
            " for (unsigned _o = 580; _o < 632; _o += 4) recomp_store32(c, _box + _o, 0);"
            " for (unsigned _o = 592; _o <= 600; _o += 4) recomp_store32(c, _box + _o, 0x3f800000u);"
            " recomp_store32(c, _box + 628, 0x3f800000u);"
            " recomp_store8(c, _box + 632, recomp_load8(c, _box + 632) | 1); } }"
            "   /* (nx2/oot_site_fixes.py: a reused box light starts neutral, Longshot #2666) */")

IMPOSTOR_FUNC = 0x80587c80
IMPOSTOR_SITE = IMPOSTOR_FUNC + 0x390
IMPOSTOR_WORDS = ((IMPOSTOR_FUNC + 0x388, (0x12137909, 0x721d055f, 0x32100129, 0x1a890108)),)
IMPOSTOR_HOOK = ("{ const uint32_t _scene = (uint32_t)c->x[8], _perf = (uint32_t)c->x[9];"
                 " c->x[9] = (uint64_t)((_perf & ~0x10000u) | (_scene & 0x10000u)); }"
                 "   /* (nx2/oot_site_fixes.py: foliage impostor views blend, Longshot #2736) */")

# (ldr s1, [x27, #0x6b0]; fmul s0, s12, s0; scvtf s1, s1; fmul s0, s0, s1; fcvtzs w8, s0; cmp w8, #1; csinc w8, w8, wzr, gt;
# str w8, [x27, #0x5e8]: the hook after the csinc)
SIDE_FUNC = 0x8049dd00
SIDE_SITE = SIDE_FUNC + 0x14ec
SIDE_WORDS = ((SIDE_FUNC + 0x14d4, (0xbd46b361, 0x1e200980, 0x5e21d821, 0x1e210800, 0x1e380008, 0x7100051f, 0x1a9fc508,
                                    0xb905eb68)),)
SIDE_HOOK = ("{ extern uint32_t hos_shadow_side(uint32_t side); c->x[8] = hos_shadow_side((uint32_t)c->x[8]); }"
             "   /* (nx2/oot_site_fixes.py: a character's shadow map keeps one size, Longshot #2895) */")

FIXES = (("box light reuse", BOX_SITE, BOX_WORDS, BOX_HOOK),
         ("foliage impostor fade", IMPOSTOR_SITE, IMPOSTOR_WORDS, IMPOSTOR_HOOK),
         ("character shadow side", SIDE_SITE, SIDE_WORDS, SIDE_HOOK))

# (str wzr, [x0, #0x38]; mov w20, w4; mov x22, x1; mov x19, x0: somewhere in the function, with a call of the allocator)
FLAGS_FUNC = 0x8119d100
FLAGS_ALLOCATOR = 0x8119d200
FLAGS_WORDS = (0xb900381f, 0x2a0403f4, 0xaa0103f6, 0xaa0003f3)
FLAGS_HOOK = ("    { extern void hos_oot_text_flags_room(Ctx *A64_NOESC); hos_oot_text_flags_room(c); }"
              "   /* (nx2/oot_site_fixes.py: room for a full pouch's text flags, Longshot #4640) */")

# (cbz x1, *; ldr w8, [*]; cmp w8, w2; b.ne *; ldr x8, [x0]; cbz x8, *: each word with the bits that count, the registers and
# places marked * left open as in upstream's signature; its tail call is f_83331480)
SOUND_FUNC = 0x833316a0
SOUND_AT = SOUND_FUNC + 0x14
SOUND_WORDS = ((0xb4000001, 0xff00001f), (0xb9400008, 0xffc0001f), (0x6b02011f, 0xffffffff), (0x54000001, 0xff00001f),
               (0xf9400008, 0xffffffff), (0xb4000008, 0xff00001f))
SOUND_HOOK = ("    { extern int hos_oot_sound_stop_add(Ctx *A64_NOESC, A64Fn); if (hos_oot_sound_stop_add(c, f_833316a0)) return; }"
              "   /* (nx2/oot_site_fixes.py: the sound stop queue under its mutex, Longshot #3474) */")


# (cmp w3, #1; b.lt *; mul w2, w3, w9; mov x1, xzr; nop; ldr x14, [x19, #0x650], and where it goes on: ldrb w9, [x19, #1];
# tbnz w9, #0, *; ldp d9, d8, [sp, #0x130]; ldp d11, d10, [sp, #0x120]; * left open as in upstream's signature)
RASTER_FUNC = 0x808226e0
RASTER_SITE = RASTER_FUNC + 0x48c
RASTER_END = RASTER_FUNC + 0x117c
RASTER_WORDS = ((RASTER_SITE, ((0x7100047f, 0xffffffff), (0x5400000b, 0xff00001f), (0x1b097c62, 0xffffffff),
                               (0xaa1f03e1, 0xffffffff), (0xd503201f, 0xffffffff), (0xf9432a6e, 0xffffffff))),
                (RASTER_END, ((0x39400669, 0xffffffff), (0x37000009, 0xfff8001f), (0x6d5323e9, 0xffffffff),
                              (0x6d522beb, 0xffffffff))))
RASTER_HOOK = ("if (c->x[9] == 0) { extern int hos_oot_occ_raster(Ctx *A64_NOESC); if (hos_oot_occ_raster(c)) goto L_%08x; }"
               "   /* (nx2/oot_site_fixes.py: the occlusion rasterizer on host code, Longshot #2903) */" % RASTER_END)
RASTER_END_HOOK = ("{ extern volatile int hos_oot_occ_checking; extern void hos_oot_occ_raster_end(Ctx *A64_NOESC);"
                   " if (hos_oot_occ_checking) hos_oot_occ_raster_end(c); }"
                   "   /* (nx2/oot_site_fixes.py: HOS_NATIVE_OCC_RASTER=check, Longshot #2903) */")
# (name, the instruction the hook follows, where it may go on, the words, the hook, the hook after the instruction there)
JUMPS = (("occlusion rasterizer", RASTER_SITE, RASTER_END, RASTER_WORDS, RASTER_HOOK, RASTER_END_HOOK),)


def matches(img, words):
    return all(img.word(at + 4 * i) == w for at, ws in words for i, w in enumerate(ws))


def function_words(lifter, img, func, most=0x1000):
    """The function's instruction words: to the next function's start (the unwind table's), at most `most` bytes"""
    starts = lifter.eh_starts
    at = bisect.bisect_right(starts, func)
    end = min(starts[at] if at < len(starts) else func + most, func + most)
    return [img.word(pc) for pc in range(func, end, 4)]


def head_matches(lifter, img, func, words, callee):
    code = function_words(lifter, img, func)
    calls = {(func + 4 * i + ((((w & 0x3ffffff) ^ 0x2000000) - 0x2000000) << 2)) for i, w in enumerate(code)
             if w & 0xfc000000 == 0x94000000}   # (BL)
    return callee in calls and any(tuple(code[i:i + len(words)]) == words for i in range(len(code) - len(words) + 1))


def masked(img, at, words):
    return all(img.word(at + 4 * i) & mask == w for i, (w, mask) in enumerate(words))


# (at a function's entry: the fix's name, the function, whether its code is as expected, the hook)
HEADS = (("text flags room", FLAGS_FUNC,
          lambda lifter, img: head_matches(lifter, img, FLAGS_FUNC, FLAGS_WORDS, FLAGS_ALLOCATOR), FLAGS_HOOK),
         ("sound stop queue", SOUND_FUNC, lambda lifter, img: masked(img, SOUND_AT, SOUND_WORDS), SOUND_HOOK))


def install(lifter, img, build_id):
    """the fixes whose code is as expected, spliced after their instruction (lifter.after). Returns how many"""
    done = 0
    for name, site, words, hook in FIXES:
        if build_id != BUILD_ID or not matches(img, words):
            print("site fixes: %s: unexpected code, left out" % name)
            continue
        lifter.after[site] = (lifter.after[site] + "\n" if site in lifter.after else "") + hook
        print("site fixes: %s hooked" % name)
        done += 1
    for name, func, expected, hook in HEADS:
        if build_id != BUILD_ID or func not in lifter.entries or not expected(lifter, img):
            print("site fixes: %s: unexpected code, left out" % name)
            continue
        table = getattr(lifter, "entry_hooks", None)
        if table is None:
            table = lifter.entry_hooks = {}
        table[func] = (table[func] + "\n" if func in table else "") + hook
        lifter.no_local.add(func)   # (the hook reads and writes the registers in the context: nx2/entry_hooks.py)
        print("site fixes: %s hooked" % name)
        done += 1
    return done


def install_jumps(lifter, img, build_id):
    """the fixes that go on at another place of their function: after lifter.discover(), which makes the functions, and before
    guest_locals.keep_spliced(), which keeps the functions with a splice in the context. Returns how many"""
    done = 0
    for name, site, to, words, hook, end_hook in JUMPS:
        holders = [e for e, (body, _) in lifter.funcs.items() if site in body]
        if build_id != BUILD_ID or not all(masked(img, at, ws) for at, ws in words) or not holders \
                or to in lifter.entries or any(to not in lifter.funcs[e][0] for e in holders):
            print("site fixes: %s: unexpected code, left out" % name)
            continue
        for e in holders:
            lifter.funcs[e][1].add(to)   # (its label: the lifter writes one only where the game's own code branches to)
        for at, text in ((site, hook), (to, end_hook)):
            lifter.after[at] = (lifter.after[at] + "\n" if at in lifter.after else "") + text
        print("site fixes: %s hooked" % name)
        done += 1
    return done
