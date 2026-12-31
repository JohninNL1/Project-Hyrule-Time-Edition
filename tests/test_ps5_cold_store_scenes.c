/* The cold store step by step (tests/test_ps5_cold_store.py puts this after win32_ps5.c's guest memory). The clock stands still
   but for the scene, the store's steps are called, not run by its thread, and what another thread would do at the worst moment
   is done at that moment: while a chunk is written to the file, between a unit's mark and its protection, between two of the
   units read back. After each step everything is compared: every byte of the game's memory, in memory or in the file, with a
   plain copy; every unit of direct memory held exactly once; the extents' counts; the marks with the protections. */
#define W 640ULL              /* the units the scenes use: 10 chunks */
#define AGE 60u
static uint8_t *shadow, *whole_direct;   /* (what the game's memory must hold; the direct memory, seen past every protection) */
static uint32_t now_s = 1000;
static uint64_t cursor, wcursor;
static uint8_t *staging;
static int io_file;
static const char *scene = "";
static void later(uint32_t s) { now_s += s, store_now_s = now_s, manual_ns += s * 1000000000LL; }
static void cool(void) {   /* (all that may be watched is, and has been for longer than AGE) */
    for (int i = 0; i < 3; i++) {
        later(1000);
        pthread_mutex_lock(&window_lock);
        swap_watch(now_s, &cursor, 1 << 20);
        pthread_mutex_unlock(&window_lock);
    }
    later(AGE + 1);
}
static int out(int chunks) { return swap_write(now_s, AGE, staging, &wcursor, chunks); }
static uint64_t files_units(uint64_t from, uint64_t n) { uint64_t k = 0; for (uint64_t u = from; u < from + n; u++) k += swap_slot[u] != 0; return k; }

/* ---- everything compared, with nothing touched */
static void check(const char *when) {
    static uint8_t owner[DIRECT / UNIT], buf[UNIT], slot_seen[1 << 17];
    static uint16_t refs[2048];
    memset(owner, 0, sizeof owner), memset(slot_seen, 0, sizeof slot_seen), memset(refs, 0, sizeof refs);
    pthread_mutex_lock(&window_lock);
    uint64_t held = 0, committed = 0;
#define OWN_ONE(phys, what) do { const uint64_t o_ = (uint64_t)(phys) / UNIT; if (o_ >= DIRECT / UNIT || !taken[o_]) \
        fail("%s, %s: %s on memory given back", scene, when, what); if (owner[o_]++) fail("%s, %s: %s on memory something else is on", scene, when, what); held++; } while (0)
    for (uint64_t u = 0; u < UNITS; u++) {
        const uint8_t mark = cold_watch[u], prot = prot_of[u];
        if (unit_state[u] == U_COMMITTED) {
            committed++;
            OWN_ONE(unit_phys[u], "a unit");
            if (swap_slot[u]) fail("%s, %s: unit %llu in memory and in the file", scene, when, (unsigned long long)u);
            if (mark > 1) fail("%s, %s: unit %llu left marked %u", scene, when, (unsigned long long)u, mark);
            if ((prot & 3) != (mark ? 0 : 3)) fail("%s, %s: unit %llu marked %u with protection %#x", scene, when, (unsigned long long)u, mark, prot);
            if (u < W && memcmp(whole_direct + unit_phys[u], shadow + u * UNIT, UNIT)) fail("%s, %s: unit %llu is not what was written", scene, when, (unsigned long long)u);
            continue;
        }
        if (prot || mark) fail("%s, %s: unit %llu not in memory, protection %#x, mark %u", scene, when, (unsigned long long)u, prot, mark);
        memset(buf, 0, UNIT);
        if (swap_slot[u]) {
            const uint32_t s = swap_slot[u] - 1;
            if (s >= sizeof slot_seen || slot_seen[s]++) fail("%s, %s: slot %u twice", scene, when, s);
            refs[s / EXT_UNITS]++;
            if ((pread)(swap_fd, buf, UNIT, (off_t)s * UNIT) != (ssize_t)UNIT) fail("%s, %s: the file is short", scene, when);
        }
        if (u < W && memcmp(buf, shadow + u * UNIT, UNIT)) fail("%s, %s: unit %llu, out of memory, is not what was written", scene, when, (unsigned long long)u);
    }
    for (size_t i = 0; i < free_count; i++) OWN_ONE(free_units[i], "a kept unit");
    for (int64_t p = block_next; p < block_end; p += UNIT) OWN_ONE(p, "the block");
    uint64_t all = 0;
    for (uint64_t i = 0; i < DIRECT / UNIT; i++) all += taken[i];
    if (all != held || direct_own != held * UNIT) fail("%s, %s: %llu units of direct memory taken, %llu counted, %llu in use or kept", scene, when,
                                                       (unsigned long long)all, (unsigned long long)(direct_own / UNIT), (unsigned long long)held);
    if (committed_bytes != committed * UNIT) fail("%s, %s: %llu MiB counted as committed, %llu are", scene, when,
                                                  (unsigned long long)(committed_bytes >> 20), (unsigned long long)(committed * UNIT >> 20));
    uint64_t gone = 0;
    for (uint32_t e = 0; e < ext_next; e++) {
        if (ext_refs[e] != refs[e]) fail("%s, %s: extent %u counts %u units, %u are in it", scene, when, e, ext_refs[e], refs[e]);
        gone += !refs[e];
    }
    for (uint32_t i = 0; i < ext_free_n; i++) if (refs[ext_free[i]]) fail("%s, %s: extent %u free with %u units in it", scene, when, ext_free[i], refs[ext_free[i]]);
    for (uint32_t i = 0; i < ext_free_n; i++)
        for (uint32_t j = 0; j < i; j++) if (ext_free[i] == ext_free[j]) fail("%s, %s: extent %u free twice", scene, when, ext_free[i]);
    if (gone != ext_free_n + ext_lost) fail("%s, %s: %llu extents empty, %u free", scene, when, (unsigned long long)gone, ext_free_n);
    if (swap_waiters) fail("%s, %s: %d waiters left", scene, when, swap_waiters);
    pthread_mutex_unlock(&window_lock);
}

/* ---- what the other threads do: one at a time, on a thread of its own, as it may have to wait for the store */
static struct { void (*run)(uint64_t, uint64_t, uint64_t); uint64_t a, b, c; volatile int go, busy; pthread_t t; } hand[3];
static __thread volatile int hold_me;
static volatile int held, let_go;
static void *hand_main(void *arg) {
    const int i = (int)(intptr_t)arg;
    for (;;) {
        while (!hand[i].go) usleep(20);
        hand[i].go = 0;
        hand[i].run(hand[i].a, hand[i].b, hand[i].c);
        __atomic_store_n(&hand[i].busy, 0, __ATOMIC_RELEASE);
    }
}
static void ask(int i, void (*run)(uint64_t, uint64_t, uint64_t), uint64_t a, uint64_t b, uint64_t c) {
    if (hand[i].busy) fail("%s: hand %d asked twice", scene, i);
    if (!hand[i].t) (pthread_create)(&hand[i].t, NULL, hand_main, (void *)(intptr_t)i);
    hand[i].run = run, hand[i].a = a, hand[i].b = b, hand[i].c = c, hand[i].busy = 1;
    __atomic_store_n(&hand[i].go, 1, __ATOMIC_RELEASE);
}
static int busy(int i) { return __atomic_load_n(&hand[i].busy, __ATOMIC_ACQUIRE); }
static int done_or_waits(int i) {   /* (1: done; 0: it waits for the store) */
    for (int n = 0; n < 100000; n++) {
        if (!busy(i)) return 1;
        if (__atomic_load_n(&swap_waiters, __ATOMIC_ACQUIRE)) return 0;
        usleep(50);
    }
    fail("%s: stuck", scene);
    return 0;
}
static int done_in(int i, int ms) { for (const int64_t t = real_ns(); busy(i) && real_ns() - t < ms * 1000000LL;) usleep(50); return !busy(i); }
static void done(int i) { if (!done_in(i, 5000)) fail("%s: a thread never came back", scene); }

/* ---- what the game, its file calls and the GPU do, each noted in the plain copy (a, b: bytes from the window's start) */
static void do_write(uint64_t a, uint64_t n, uint64_t v) { memset(guest + a, (int)v, n), memset(shadow + a, (int)v, n); }
static void do_read(uint64_t a, uint64_t n, uint64_t v) { (void)v; if (memcmp(guest + a, shadow + a, n)) fail("%s: %#llx+%#llx read wrong", scene, (unsigned long long)a, (unsigned long long)n); }
static void do_give(uint64_t a, uint64_t n, uint64_t v) { (void)v; memset(shadow + a, 0, n), hos_ps5_decommit(guest + a, n); }
static void do_give_and_write(uint64_t a, uint64_t n, uint64_t v) { do_give(a, n, 0), do_write(a, n, v); }
static void do_file(uint64_t a, uint64_t n, uint64_t v) {   /* (a read from a file; v & 256: sure to fill the buffer) */
    memset(shadow + a, (int)(v & 255), n);
    if ((pwrite)(io_file, shadow + a, n, 0) != (ssize_t)n) fail("file");
    if (v & 256) hos_ps5_commit_over(guest + a, n); else hos_ps5_commit_now(guest + a, n);
    if ((pread)(io_file, guest + a, n, 0) != (ssize_t)n) fail("%s: a file's read into %#llx+%#llx failed (errno %d)", scene, (unsigned long long)a, (unsigned long long)n, errno);
    hos_ps5_unpin(guest + a, n);
}
static void do_save(uint64_t a, uint64_t n, uint64_t v) {   /* (a write to a file) */
    static uint8_t back[W * UNIT];
    (void)v;
    hos_ps5_commit_now(guest + a, n);
    if ((pwrite)(io_file, guest + a, n, 0) != (ssize_t)n) fail("%s: a file's write from %#llx+%#llx failed (errno %d)", scene, (unsigned long long)a, (unsigned long long)n, errno);
    hos_ps5_unpin(guest + a, n);
    if ((pread)(io_file, back, n, 0) != (ssize_t)n || memcmp(back, shadow + a, n)) fail("%s: a file's write got something else", scene);
}
static void do_open(uint64_t a, uint64_t n, uint64_t v) { (void)v, hos_ps5_cold_open(guest + a, n); }
static void do_pin(uint64_t a, uint64_t n, uint64_t v) { (void)v; if (!hos_ps5_commit_now(guest + a, n)) fail("%s: not backed", scene); }
static void do_pin_and_write(uint64_t a, uint64_t n, uint64_t v) {   /* (the GPU, through an import: no fault taken) */
    do_pin(a, n, v), memset(shadow + a, (int)v, n);
    if ((pwrite)(io_file, shadow + a, n, 0) != (ssize_t)n || (pread)(io_file, guest + a, n, 0) != (ssize_t)n) fail("%s: a pinned unit the GPU cannot reach (errno %d)", scene, errno);
}
static void do_touch_held(uint64_t a, uint64_t n, uint64_t v) { (void)n, (void)v, hold_me = 1, (void)*(volatile uint8_t *)(guest + a), hold_me = 0; }
static void do_late_fault(uint64_t a, uint64_t n, uint64_t v) { (void)n, (void)v, hos_ps5_cold_touch((uintptr_t)guest + a); }   /* (one taken before the unit was there) */
static void fill(uint64_t u, uint64_t n) {
    static uint64_t s = 99;
    for (uint64_t i = u; i < u + n; i++) {
        uint64_t *const to = (uint64_t *)(shadow + i * UNIT);
        for (uint64_t k = 0; k < UNIT / 8; k += 1 + (s & 3)) to[k] = next_random(&s) | 1;
        memcpy(guest + i * UNIT, to, UNIT);
    }
}

#define CH (EXT_UNITS * UNIT)
static uint64_t scrap = W;
static void fresh(uint64_t u, uint64_t n) {   /* (filled anew, on direct memory that starts a chunk: no kept unit before it) */
    do_give(u * UNIT, n * UNIT, 0);
    while (free_count || block_next >= block_end || block_next % CH) {
        if (scrap == UNITS) fail("%s: no more units", scene);
        hos_ps5_commit_now(guest + scrap++ * UNIT, UNIT);   /* (held: never written out) */
    }
    fill(u, n);
}

/* ---- the moments */
static void (*in_write)(uint64_t at, uint64_t left);   /* (before each piece of a chunk goes to the file) */
static int write_errno, read_errno, read_short;
static uint64_t went_out;   /* (bytes the file took) */
static ssize_t hook_pwrite(int fd, const void *p, size_t n, off_t at) {
    if (manual && fd == swap_fd) {
        if (in_write) in_write((uint64_t)at % (EXT_UNITS * UNIT), n);
        if (write_errno) { errno = write_errno; return -1; }
        went_out += n;
    }
    return (pwrite)(fd, p, n, at);
}
static ssize_t hook_pread(int fd, void *p, size_t n, off_t at) {
    if (manual && fd == swap_fd) {
        if (read_errno) { errno = read_errno, read_errno = 0; return -1; }
        if (read_short && n > 5000) { read_short--; n = 5000 + (size_t)(at % 3000); }
    }
    return (pread)(fd, p, n, at);
}
static void (*in_protect)(uint64_t u, int prot);
static void hook_protect(uint64_t u, uint64_t n, int prot) {
    (void)n;
    if (hold_me) { held = 1; while (!let_go) usleep(50); held = 0; }
    if (in_protect) in_protect(u, prot);
}
static void hook_away(uint64_t u, uint64_t n, int prot) {   /* (a unit's mapping goes, or another takes its place) */
    (void)prot;
    if (!cold_watch) return;
    for (uint64_t k = u; k < u + n; k++)
        if (cold_watch[k] == 2 && (prot_of[k] & 3) != 1) fail("%s: unit %llu left its memory while it could be written (protection %#x)", scene, (unsigned long long)k, prot_of[k]);
}
static int asking;
static void hook_lock(pthread_mutex_t *m) {
    if (m != &ext_lock || !asking) return;
    for (uint64_t u = 0; u < 64; u++) if (hos_ps5_unit_data((uintptr_t)guest + u * UNIT) != 1) fail("%s: unit %llu said to be empty while it is read back", scene, (unsigned long long)u);
}

/* ---- the scenes */
static void s_round(void) {
    fresh(0, 128), check("filled");
    cool(), check("watched");
    if (out(2) != 2 || files_units(0, 128) != 128) fail("%s: not written out", scene);
    check("written out");
    do_read(70 * UNIT + 5, 9, 0), do_read(3 * UNIT, 40 * UNIT, 0), do_open(80 * UNIT, 30 * UNIT, 0), check("partly back");
    do_read(0, 128 * UNIT, 0), check("back");
    if (files_units(0, 128)) fail("%s: still in the file", scene);
}
static void s_parts(void) {   /* (parts given back of units in the file: the rest of each keeps what it had) */
    fresh(0, 64), cool();
    if (out(1) != 1) fail("%s: not written out", scene);
    do_give(5 * UNIT + 4096, 8192, 0), check("inside a unit");
    do_give(9 * UNIT + 60000, 9000, 0), check("over an edge");
    do_give(20 * UNIT + 16384, 4 * UNIT, 0), check("both ends and whole ones");
    do_give(40 * UNIT - 1, 2, 0), check("two bytes");
    uint64_t in = 1;
    while (in < 63 && !(unit_state[in] == U_COMMITTED && swap_slot[in + 1])) in++;
    if (in == 63) fail("%s: no unit in memory before one in the file", scene);
    do_give((in + 1) * UNIT - 50, 100, 0), check("over an edge, the first in memory");
    do_give(30 * UNIT, UNIT + 1, 0), check("a whole one and a byte");
    do_read(0, 64 * UNIT, 0), check("back");
    fresh(64, 64), cool(), out(8);
    if (!swap_slot[90] || !swap_slot[110]) fail("%s: not written out", scene);
    do_give(90 * UNIT + 100, 20 * UNIT, 0), check("whole ones and an end still in the file");
    fresh(0, 64), cool(), do_give(12 * UNIT + 100, 300, 0), do_give(13 * UNIT - 100, 300, 0), check("while watched");
}
static void s_count(void) {   /* (an extent given back in parts is free once its last unit goes, and not before) */
    fresh(0, 128), cool();
    if (out(1) + out(1) != 2) fail("%s: not written out", scene);
    const uint32_t e = (swap_slot[0] - 1) / EXT_UNITS;
    do_give(0, 20 * UNIT, 0), do_read(30 * UNIT, 8 * UNIT, 0), check("some gone");
    if (ext_refs[e] == 0 || ext_free_n) fail("%s: free too soon", scene);
    fresh(128, 64), cool();
    if (!out(1)) fail("%s: not written out", scene);
    check("another chunk");
    do_give(20 * UNIT, 43 * UNIT, 0);
    if (!swap_slot[63] || ext_refs[e] != 1) fail("%s: not one left", scene);
    check("all but the last gone"), do_give(63 * UNIT, UNIT, 0), check("all gone");
    if (ext_free_n != 1) fail("%s: not free", scene);
    fresh(192, 64), cool();
    if (!out(1) || ext_free_n) fail("%s: its place not taken again", scene);
    check("its place taken again");
    do_read(64 * UNIT, 192 * UNIT, 0), check("back");
}
static void s_holes(void) {   /* (units of zeros and units never used between them; runs of the file that are no runs of memory) */
    fresh(0, 64);
    for (uint64_t u = 0; u < 64; u += 5) do_write(u * UNIT, UNIT, 0);
    cool();
    if (out(1) != 1 || files_units(0, 64) != 51) fail("%s: zeros written out", scene);
    check("with zeros written out"), do_read(0, 64 * UNIT, 0), check("with zeros back");
    do_give(100 * UNIT, 128 * UNIT, 0), fresh(100, 1);
    for (uint64_t u = 102; u < 228; u += 2) fill(u, 1);
    cool();
    if (!out(8) || files_units(100, 128) != 64) fail("%s: every other unit not written out", scene);
    check("every other unit written out");
    fill(101, 1), do_open(100 * UNIT, 128 * UNIT, 0), do_read(100 * UNIT, 128 * UNIT, 0), check("every other unit back");
    fresh(363, 1);
    for (uint64_t u = 362; u >= 300; u--) fill(u, 1);
    cool();
    if (!out(8) || files_units(300, 64) != 64) fail("%s: downwards not written out", scene);
    do_give(320 * UNIT, 3 * UNIT, 0), do_read(330 * UNIT, 1, 0), do_give(331 * UNIT, UNIT, 0), check("downwards, parts gone");
    do_read(300 * UNIT, 64 * UNIT, 0), check("downwards back");
}
static uint64_t arg_a, arg_n, arg_v, at_piece;
static void (*arg_run)(uint64_t, uint64_t, uint64_t);
static int waited;
static void ask_in_write(uint64_t at, uint64_t left) {
    (void)left;
    if (at != at_piece) return;
    in_write = NULL;
    ask(0, arg_run, arg_a, arg_n, arg_v);
    waited = !done_or_waits(0);
}
/* run on [a, a + n) before the file's piece at `piece`: 0 the first (the write can still be given up), 7 the last */
static int during(void (*run)(uint64_t, uint64_t, uint64_t), uint64_t a, uint64_t n, uint64_t v, uint64_t piece) {
    fresh(0, 64), cool(), check("before");
    arg_run = run, arg_a = a, arg_n = n, arg_v = v, at_piece = piece * (512u << 10), in_write = ask_in_write, waited = 0;
    out(1);
    if (in_write) fail("%s: nothing was written", scene);
    done(0), check("after");
    do_read(0, 64 * UNIT, 0), check("back");
    return waited;
}
static void s_read_during(void) {
    for (uint64_t p = 0; p < 8; p += 7) {
        if (during(do_read, 10 * UNIT + 3, 5 * UNIT, 0, p)) fail("%s: a read waited", scene);
        during(do_open, 10 * UNIT + 3, 5 * UNIT, 0, p);
    }
}
static void s_write_during(void) {
    for (uint64_t p = 0; p < 8; p += 7)
        if (!during(do_write, 10 * UNIT + 3, 5 * UNIT, 7, p)) fail("%s: a write did not wait", scene);
}
static void s_part_during(void) {
    for (uint64_t p = 0; p < 8; p += 7)
        during(do_give, 10 * UNIT + 4096, 8192, 0, p), during(do_give, 11 * UNIT - 100, 200, 0, p), during(do_give, 10 * UNIT + 1, 3 * UNIT, 0, p);
}
static void s_give_during(void) {
    for (uint64_t p = 0; p < 8; p += 7) {
        during(do_give, 10 * UNIT, 3 * UNIT, 0, p), during(do_give, 0, 64 * UNIT, 0, p);
        during(do_give_and_write, 10 * UNIT, 3 * UNIT, 9, p), during(do_give_and_write, 0, 64 * UNIT, 9, p);
    }
}
static int64_t was_at;
static void pin_and_look(uint64_t a, uint64_t n, uint64_t v) { do_pin_and_write(a, n, v); if (unit_phys[a / UNIT] != was_at) fail("%s: a unit pinned while it was written left its memory", scene); }
static void note_and_ask(uint64_t at, uint64_t left) { was_at = unit_phys[10], ask_in_write(at, left); }
static void s_pin_during(void) {   /* (the GPU's or a file call's from then on: it stays where it is, and the call has it whole when it returns) */
    for (uint64_t p = 0; p < 8; p += 7) {
        fresh(0, 64), cool();
        arg_run = pin_and_look, arg_a = 10 * UNIT, arg_n = 3 * UNIT, arg_v = 5, at_piece = p * (512u << 10), in_write = note_and_ask;
        out(1), done(0), check("pinned");
        if (!waited) fail("%s: it did not wait for the write", scene);
        cool(), out(1), check("pinned, another round");
        if (unit_phys[10] != was_at || unit_state[10] != U_COMMITTED) fail("%s: a pinned unit left its memory", scene);
        hos_ps5_unpin(guest + 10 * UNIT, 3 * UNIT);
        during(do_file, 10 * UNIT + 100, 5 * UNIT, 3, p), during(do_file, 10 * UNIT + 100, 5 * UNIT, 256 + 3, p), during(do_save, 10 * UNIT + 100, 5 * UNIT, 0, p);
    }
}
static void s_files(void) {   /* (file calls on units in the file) */
    fresh(0, 128), cool(), out(2);
    do_file(3 * UNIT + 77, 6 * UNIT, 21), check("read into");
    do_file(20 * UNIT + 77, 6 * UNIT, 256 + 22), check("read over");
    do_save(40 * UNIT + 77, 6 * UNIT, 0), check("written from");
    do_pin_and_write(60 * UNIT, 8 * UNIT, 23), check("an import");
    cool(), out(2), check("an import held");
    for (uint64_t u = 60; u < 68; u++) if (unit_state[u] != U_COMMITTED) fail("%s: an import's unit left its memory", scene);
    hos_ps5_unpin_later(guest + 60 * UNIT, 8 * UNIT), later(9), unpin_due();
    if (!unit_pinned[60]) fail("%s: let go too soon", scene);
    later(2), unpin_due();
    if (unit_pinned[60]) fail("%s: not let go", scene);
    do_read(0, 128 * UNIT, 0), check("back");
}
static void s_no_file(void) {   /* (a write that fails, a read cut short, a read that fails once) */
    fresh(0, 128), cool();
    write_errno = EIO;
    out(2), check("write failed");
    if (files_units(0, 128)) fail("%s: in the file", scene);
    write_errno = 0;
    cool(), out(2), check("written again");
    read_short = 6, do_read(0, 40 * UNIT, 0), check("cut short");
    read_errno = EINTR, do_read(50 * UNIT, 4 * UNIT, 0), read_errno = EIO, do_read(100 * UNIT, 4 * UNIT, 0), check("failed once");
    do_read(0, 128 * UNIT, 0), check("back");
}
static void s_full(void) {   /* (the data folder full: the file grows no more, the saves get the room kept for them, nothing is lost) */
    setenv("HOS_PS5_SAVE_ROOM_MB", "1", 1), save_room_make();
    struct stat st;
    if (stat(save_room, &st) || st.st_size != 1 << 20) fail("%s: no room kept for the saves", scene);
    fresh(0, 128), cool();
    if (out(1) != 1 || files_units(0, 128) != 64) fail("%s: not written out", scene);
    const uint32_t had = ext_next;
    write_errno = ENOSPC, cool(), out(1), write_errno = 0, check("full");
    if (files_units(0, 128) != 64) fail("%s: a chunk taken for written", scene);
    if (stat(save_room, &st) == 0) fail("%s: the saves did not get their room", scene);
    cool(), out(2), check("after it");
    if (ext_next != had + 1 || files_units(0, 128) != 64) fail("%s: the file grew", scene);
    do_read(0, 128 * UNIT, 0), check("back"), cool();
    out(2);   /* (one chunk fits, the other stays in memory) */
    if (files_units(0, 128) != 64 || ext_next != had + 1) fail("%s: its own place not used again", scene);
    check("again"), do_read(0, 128 * UNIT, 0), check("back again");
}
static void s_no_memory(void) {   /* (none for a while: the touch waits, and what was written out is still right) */
    fresh(0, 128), cool(), out(2);
    const int64_t next = block_next, end = block_end;
    block_next = block_end = 0, refuse_memory = 1;
    ask(0, do_read, 5 * UNIT, 20 * UNIT, 0);
    if (done_in(0, 100)) fail("%s: read with no memory", scene);
    refuse_memory = 0, done(0), do_read(0, 128 * UNIT, 0);
    for (int64_t p = next; p < end; p += UNIT) swap_keep(p);
    check("back");
}
static void warm(uint64_t n) { cool(); do_read(0, 1, 0); for (uint64_t u = 1; u < n; u++) do_read(u * 4 * UNIT, 1, 0); }
static void pin_last(uint64_t u, int prot) { (void)u; if (prot == (1 | GPU_RW)) in_protect = NULL, unit_pinned[36] = 1; }
static void s_move(void) {   /* (a few warm units moved out of a cold chunk; the chunk then goes, or stays: nothing is lost) */
    cold_run = 0;
    fresh(0, 64), warm(10);
    if (out(1) != 1 || !swap_moved) fail("%s: not moved", scene);
    check("moved and gone"), do_read(0, 64 * UNIT, 0), check("back");
    fresh(0, 64), warm(10), write_errno = EIO, out(1), write_errno = 0, check("moved, and the write failed");
    do_read(0, 64 * UNIT, 0);
    fresh(0, 64), warm(10), in_protect = pin_last, out(1), check("moved, and one would not"), unit_pinned[36] = 0;
    cold_run = 1;
}
static void do_elsewhere(uint64_t a, uint64_t b, uint64_t v) {   /* (a unit of a chunk still to come given back and used anew, on another's memory) */
    do_give(a, UNIT, 0), do_give(b, UNIT, 0), do_write(a, UNIT, v);
}
static void s_stale(void) {   /* (the pass's list no longer true when its second chunk's turn comes) */
    fresh(0, 192), cool(), do_read(130 * UNIT, 1, 0);
    arg_run = do_elsewhere, at_piece = 0, in_write = ask_in_write;
    arg_a = 70 * UNIT, arg_n = 130 * UNIT, arg_v = 77;
    const int gone = out(2);
    done(0), check("one unit elsewhere");
    if (gone != 2 || !(unit_state[70] == U_COMMITTED)) fail("%s: %d chunks gone", scene, gone);
    do_read(0, 192 * UNIT, 0), check("back");
}
static void touch_while_marked(uint64_t u, int prot) {
    if (prot != GPU_RW || u != 7) return;
    in_protect = NULL;
    ask(0, do_late_fault, u * UNIT, 0, 0), done_in(0, 30);
}
static void s_mark(void) {   /* (a fault taken before the unit was there is looked at between its mark and its protection) */
    fresh(0, 64), in_protect = touch_while_marked;
    later(1000), pthread_mutex_lock(&window_lock), swap_watch(now_s, &cursor, 1 << 20), pthread_mutex_unlock(&window_lock);
    if (in_protect) fail("%s: not watched", scene);
    done(0), check("marked and touched"), do_read(0, 64 * UNIT, 0), check("back");
}
static void s_opening(void) {   /* (a thread that gives a unit its access back is stopped just before: others must not take it as open) */
    fresh(0, 64), cool();
    let_go = 0, ask(0, do_touch_held, 7 * UNIT, 1, 0);
    while (!held) usleep(50);
    ask(1, do_file, 7 * UNIT, UNIT, 44), ask(2, do_give_and_write, 20 * UNIT, UNIT, 45);
    done_in(1, 40), let_go = 1, done(0), done(1), done(2), check("a file's read");
    fresh(0, 64), cool();
    let_go = 0, ask(0, do_touch_held, 7 * UNIT, 1, 0);
    while (!held) usleep(50);
    ask(1, do_give, 7 * UNIT, UNIT, 0), done_in(1, 40);
    let_go = 1, done(0), done(1), check("given back");
}
static void let_it_go(void) {   /* (as the unit's copy is about to be taken) */
    if (cold_watch[7] != 2 || let_go) return;
    let_go = 1, done(0);
    if ((prot_of[7] & 3) != 1) fail("%s: a unit being moved can be written (protection %#x)", scene, prot_of[7]);
}
static void s_late_open(void) {   /* (the same thread, its unit given back and used anew meanwhile, comes to it while it is moved) */
    fresh(0, 64), cool();
    let_go = 0, ask(0, do_touch_held, 7 * UNIT, 1, 0);
    while (!held) usleep(50);
    ask(1, do_give_and_write, 7 * UNIT, UNIT, 46);
    if (done_in(1, 40)) at_map = let_it_go, out(1);
    at_map = NULL, let_go = 1, done(0), done(1), check("moved");
    do_read(0, 64 * UNIT, 0), check("back");
}
static void s_asked(void) {   /* (whether a unit holds anything, asked while it is read back: a no reads as zeros) */
    fresh(0, 64), cool(), out(1);
    asking = 1, do_read(0, 64 * UNIT, 0), asking = 0, check("back");
}
static void s_late_write(void) {   /* (a write stopped by the read-only moment, looked at only once the unit is out and back) */
    fresh(0, 64), cool(), out(1), do_read(0, 64 * UNIT, 0);
    for (uint64_t u = 0; u < 64; u++) if (!hos_ps5_reclaim_wait((uintptr_t)guest + u * UNIT)) fail("%s: unit %llu's late fault would be taken for a crash", scene, (unsigned long long)u);
    if (hos_ps5_reclaim_wait((uintptr_t)guest + 200 * UNIT)) fail("%s: a unit never touched", scene);
}
static void write_as_it_goes(uint64_t u, int prot) {   /* (the zero reclaim about to make it read-only: still open) */
    if (prot != (1 | GPU_RW)) return;
    if (u == 3) do_write(3 * UNIT + 40000, 1, 5);
    if (u == 9) ask(0, do_write, 9 * UNIT + 40000, 1, 6);   /* (this one then or a moment later) */
}
static void s_zeros(void) {   /* (units of zeros given back by the zero reclaim, two of them written as it looks) */
    uint64_t looked;
    fresh(0, 64), do_write(0, 20 * UNIT, 0);
    reclaim_pass(&looked), check("looked at once");
    in_protect = write_as_it_goes;
    if (reclaim_pass(&looked) < 18 * UNIT) fail("%s: not given back", scene);
    in_protect = NULL, done(0), check("given back"), do_read(0, 64 * UNIT, 0), check("back");
}
/* The report's figures against the scene's own count: the package read through nup_romfs.c's read_at, writes as the file took them, and a
   clock that moves only as the store changes a protection (1 ms), unmaps a unit (2 ms) or writes a piece (5 ms) */
static uint64_t lock_ms[2];   /* (while a chunk is prepared; once its write is over) */
static int writing, disturb;
static void slow_protect(uint64_t u, int prot) { (void)u, (void)prot, lock_ms[writing]++, manual_ns += 1000000; }
static void slow_away(uint64_t u, uint64_t n, int prot) { hook_away(u, n, prot), lock_ms[writing] += 2 * n, manual_ns += 2000000 * (int64_t)n; }
static void slow_write(uint64_t at, uint64_t left) {
    (void)left, writing = 1, manual_ns += 5000000;
    if (!disturb || at != 1 << 20) return;
    uint64_t u = 0;
    while (cold_watch[u] != 2) u++;
    disturb = 0, ask(0, do_write, u * UNIT, 1, 7);
    if (done_or_waits(0)) fail("%s: a write did not wait", scene);
}
static void same(const char *what, double got, double want) {   /* (said to a tenth) */
    if (got - want > 0.051 || want - got > 0.051) fail("%s: %s: %.1f said, %.3f counted", scene, what, got, want);
}
static void s_figures(void) {
    static uint8_t buf[3 << 20];
    static const struct { uint32_t reads, size, chunks; int64_t ms; int give_up; } round[] = {
        {3, 1 << 20, 0, 1000, 0}, {40, 200000, 1, 1000, 0}, {0, 0, 2, 1500, 0}, {7, 2500000, 1, 250, 0}, {1, 65536, 1, 1000, 1}, {5, 99, 1, 3000, 0}};
    if (ftruncate(io_file, sizeof buf)) fail("file");
    fd = io_file;
    for (int minutes = 0; minutes < 2; minutes++) {
        double read_most = 0, wrote_then = 0, wrote_most = 0, read_then = 0, most[2] = {0, 0}, all[2] = {0, 0};
        uint64_t bytes = 0, calls = 0, wrote = 0;
        unsigned chunks = 0;
        fresh(0, 448), cool();
        store_second(), store_figures();   /* (what was before) */
        in_protect = slow_protect, at_away = slow_away, in_write = slow_write;
        for (size_t i = 0; i < sizeof round / sizeof *round; i++) {
            const int64_t t0 = manual_ns;
            const uint64_t out0 = went_out;
            for (uint32_t k = 0; k < round[i].reads; k++) if (!read_at(buf, round[i].size, k * 1000)) fail("%s: not read", scene);
            for (uint32_t k = 0; k < round[i].chunks; k++) {
                lock_ms[0] = lock_ms[1] = 0, writing = 0, disturb = round[i].give_up;
                if (out(1) != 1) fail("%s: nothing written out", scene);
                if (round[i].give_up) done(0);
                chunks++;
                for (int w = 0; w < 2; w++) all[w] += lock_ms[w], most[w] = lock_ms[w] > most[w] ? lock_ms[w] : most[w];
            }
            manual_ns += round[i].ms * 1000000;
            store_second();
            const double per = 1e9 / (manual_ns - t0) / (1 << 20), r = (double)round[i].reads * round[i].size * per, w = (went_out - out0) * per;
            if (r > read_most) read_most = r, wrote_then = w;
            if (w > wrote_most) wrote_most = w, read_then = r;
            bytes += (uint64_t)round[i].reads * round[i].size, calls += round[i].reads, wrote += went_out - out0;
        }
        in_protect = NULL, at_away = hook_away, in_write = NULL;
        if (!swap_gave_up || !all[0] || !all[1] || wrote % CH == 0) fail("%s: not what it was to be", scene);
        store_figures(), check("written out");
        double f[7], h[4];
        unsigned long long n;
        unsigned held_n[2];
        if (sscanf(said[0], "[ps5] cold store: this minute %lf MiB read from the game's package in %llu reads, %lf MiB written by the store; most read in a second %lf MiB "
                   "(%lf written in it), most written in a second %lf MiB (%lf read in it)", &f[0], &n, &f[1], &f[2], &f[3], &f[4], &f[5]) != 7) fail("%s: %s", scene, said[0]);
        if (sscanf(said[1], "[ps5] cold store: the window's lock held to prepare a chunk %u times, %lf ms at most, %lf ms in all; to give one back %u times, %lf ms at most, "
                   "%lf ms in all", &held_n[0], &h[0], &h[1], &held_n[1], &h[2], &h[3]) != 6) fail("%s: %s", scene, said[1]);
        if (n != calls || held_n[0] != chunks || held_n[1] != chunks) fail("%s: %llu reads, %u and %u holds said; %llu and %u", scene, n, held_n[0], held_n[1], (unsigned long long)calls, chunks);
        same("read", f[0], bytes / 1048576.0), same("written", f[1], wrote / 1048576.0);
        same("the most read", f[2], read_most), same("written with it", f[3], wrote_then), same("the most written", f[4], wrote_most), same("read with it", f[5], read_then);
        same("preparing, at most", h[0], most[0]), same("preparing", h[1], all[0]), same("giving back, at most", h[2], most[1]), same("giving back", h[3], all[1]);
    }
}
/* ---- anything, at any moment */
static uint64_t seed = 1;
static uint8_t imported[UNITS];
static int any_imported(uint64_t a, uint64_t n) { int k = 0; for (uint64_t u = a / UNIT; u <= (a + n - 1) / UNIT; u++) k |= imported[u]; return k; }
static void one_op(int hand_no, uint64_t *s) {
    const uint64_t r = next_random(s) % 100, big = next_random(s) % 3 == 0;
    const uint64_t n = 1 + next_random(s) % (big ? 12 * UNIT : 20000), a = next_random(s) % (W * UNIT - n), v = 1 + next_random(s) % 255;
    const uint64_t ua = a & ~(UNIT - 1), un = (n + UNIT - 1) & ~(UNIT - 1);
    if (r >= 52 && r < 76 && any_imported(ua, un + UNIT)) ask(hand_no, do_read, a, n, 0);   /* (the game gives no import's memory back) */
    else if (r < 25) ask(hand_no, do_write, a, n, v);
    else if (r < 45) ask(hand_no, do_read, a, n, 0);
    else if (r < 52) ask(hand_no, do_write, ua, ua + un <= W * UNIT ? un : n, 0);
    else if (r < 62) ask(hand_no, do_give, a, n, 0);
    else if (r < 70) ask(hand_no, do_give, ua, ua + un <= W * UNIT ? un : n, 0);
    else if (r < 76) ask(hand_no, do_give_and_write, a, n, v);
    else if (r < 84) ask(hand_no, do_file, a, n, v | (next_random(s) & 256));
    else if (r < 90) ask(hand_no, do_save, a, n, 0);
    else if (r < 95) ask(hand_no, do_open, a, n, 0);
    else ask(hand_no, do_read, 0, W * UNIT, 0);
}
static uint64_t ops_in_write;
static void any_in_write(uint64_t at, uint64_t left) {
    (void)at, (void)left;
    if (!busy(0) && next_random(&seed) % 4 == 0) ops_in_write++, one_op(0, &seed), done_or_waits(0);
}
static void s_any(void) {
    struct { uint64_t a, n; int64_t phys[40]; } imports[6] = {{0}};
    uint64_t looked, chunks = 0;
    const int64_t until = real_ns() + any_ms * 1000000LL;
    fill(0, W);
    in_write = any_in_write;
    for (int step = 0; real_ns() < until; step++) {
        const uint64_t r = next_random(&seed) % 100;
        if (r < 60) one_op(0, &seed), done(0);
        else if (r < 70) later(next_random(&seed) % 100), pthread_mutex_lock(&window_lock), swap_watch(now_s, &cursor, next_random(&seed) % 700), pthread_mutex_unlock(&window_lock);
        else if (r < 78) cool(), chunks += out(1 + next_random(&seed) % 8);
        else if (r < 82) later(30), chunks += out(1 + next_random(&seed) % 4);
        else if (r < 85) reclaim_pass(&looked);
        else if (r < 88) { pthread_mutex_lock(&window_lock); swap_trim_pass(next_random(&seed) % (64 * UNIT), 16u << (r - 85)); pthread_mutex_unlock(&window_lock); }
        else if (r < 90) read_short = 1 + next_random(&seed) % 3;
        else if (r < 91) write_errno = write_errno ? 0 : EIO;
        else {
            const int i = (int)(next_random(&seed) % 6);
            if (imports[i].n) {
                for (uint64_t k = 0; k < imports[i].n; k++) if (unit_phys[imports[i].a + k] != imports[i].phys[k]) fail("%s: an import's unit moved", scene);
                if (next_random(&seed) & 1) hos_ps5_unpin(guest + imports[i].a * UNIT, imports[i].n * UNIT);
                else hos_ps5_unpin_later(guest + imports[i].a * UNIT, imports[i].n * UNIT), later(11), unpin_due();
                for (uint64_t k = 0; k < imports[i].n; k++) imported[imports[i].a + k]--;
                imports[i].n = 0;
            } else {
                imports[i].n = 1 + next_random(&seed) % 39, imports[i].a = next_random(&seed) % (W - imports[i].n);
                do_pin_and_write(imports[i].a * UNIT, imports[i].n * UNIT, next_random(&seed) & 255);
                for (uint64_t k = 0; k < imports[i].n; k++) imported[imports[i].a + k]++, imports[i].phys[k] = unit_phys[imports[i].a + k];
            }
        }
        done(0);
        if (step % 4 == 0) check("a step");
    }
    in_write = NULL, write_errno = 0;
    do_read(0, W * UNIT, 0), check("the end");
    if (!chunks || !swap_in_n || !swap_moved || !ops_in_write) fail("%s: %llu chunks out, %llu units back, %llu moved, %llu in a write", scene, (unsigned long long)chunks,
                                                    (unsigned long long)swap_in_n, (unsigned long long)swap_moved, (unsigned long long)ops_in_write);
}
static const struct { const char *name; void (*run)(void); } scenes[] = {
    {"out and back", s_round}, {"parts given back", s_parts}, {"an extent's count", s_count}, {"holes in a run", s_holes},
    {"read while written out", s_read_during}, {"written while written out", s_write_during}, {"a part given back while written out", s_part_during},
    {"given back while written out", s_give_during}, {"pinned while written out", s_pin_during}, {"file calls", s_files}, {"a file that fails", s_no_file}, {"a full folder", s_full},
    {"no memory", s_no_memory}, {"warm units moved", s_move}, {"a list no longer true", s_stale}, {"touched while being marked", s_mark}, {"used while being opened", s_opening},
    {"opened late", s_late_open}, {"asked while read back", s_asked}, {"a late fault", s_late_write}, {"zeros given back", s_zeros}, {"the report's figures", s_figures}, {"anything at any moment", s_any},
};
static int scenes_main(const char *dir, const char *only, int seeds) {
    int bad = 0;
    const int stop_at_one = getenv("SCENE_STOP") != NULL;
    manual = 1;
    setenv("HOS_PS5_SWAP_MB", "32", 1);   /* (8 extents: they run out) */
    for (size_t i = 0; i < sizeof scenes / sizeof *scenes && !(bad && stop_at_one); i++) {
        const int times = scenes[i].run == s_any ? seeds : 1;
        for (int k = 0; k < times && !(bad && stop_at_one); k++) {
            scene = scenes[i].name;
            if (only && strcmp(only, scene)) continue;
            fflush(NULL);
            const pid_t p = getenv("SCENE_NO_FORK") ? 0 : fork();   /* (no fork: for a debugger) */
            if (!p) {
                alarm(20);
                seed = 7 + 1000003ULL * (uint64_t)(k + 1);
                char path[700];
                snprintf(path, sizeof path, "%s/scene", dir);
                io_file = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
                start(dir);
                shadow = calloc(W, UNIT), staging = malloc(EXT_UNITS * UNIT);
                whole_direct = mmap(NULL, DIRECT, PROT_READ, MAP_SHARED, direct_fd, 0);
                if (io_file < 0 || !shadow || !staging || whole_direct == MAP_FAILED) fail("scene");
                at_protect = hook_protect, at_away = hook_away, at_lock = hook_lock;
                hos_ps5_zero_reclaim_start(), hos_ps5_cold_store_start();
                if (!swap_on) fail("the cold store did not start");
                later(1);
                scenes[i].run();
                _exit(0);
            }
            int st = 0;
            waitpid(p, &st, 0);
            if (st) { bad++; if (WIFSIGNALED(st)) fprintf(stderr, "%s: signal %d\n", scene, WTERMSIG(st)); }
        }
    }
    return bad;
}
