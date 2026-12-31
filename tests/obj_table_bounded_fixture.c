/* The real sync TU and host POSIX locks, with controllable allocations and a guest clock. */
#define _GNU_SOURCE
#include <windows.h>
#include "hos.h"

static void require(int ok, const char *message) {
    if (!ok) {
        fprintf(stderr, "FAIL: %s\n", message);
        exit(1);
    }
}

static int64_t real_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * INT64_C(1000000000) + ts.tv_nsec;
}

static int64_t epoch_ns, guest_elapsed;
int64_t hos_now_ns(void) { return real_now_ns() - epoch_ns + guest_elapsed; }
int hos_hle_stats;
volatile int hos_chain_on;
void hos_hle_counted(HleCount *h, void (*fn)(Ctx *), Ctx *c) { (void)h; fn(c); }
void hos_chain_note(int kind, uint64_t key, uint64_t lr) { (void)kind; (void)key; (void)lr; }
void hos_log(const char *fmt, ...) { (void)fmt; }
static _Thread_local int held_locks;
void hos_vcore_checkpoint(void) { require(!held_locks, "checkpoint while holding a sync lock"); }
int hos_cv_sleep(void *cv, void *lock, unsigned ms) { return SleepConditionVariableSRW(cv, lock, ms, 0); }

/* Track requested bytes through the real allocation sites. Allocation is exercised by one writer at a time. */
typedef union { size_t size; max_align_t alignment; } AllocHeader;
static size_t alloc_bytes, peak_alloc_bytes;
static size_t fail_malloc_size;
static int failed_mallocs;

static void *tracked_malloc(size_t size) {
    if (fail_malloc_size && size == fail_malloc_size) {
        fail_malloc_size = 0;
        failed_mallocs++;
        return NULL;
    }
    AllocHeader *h = malloc(sizeof *h + size);
    if (!h) return NULL;
    h->size = size;
    alloc_bytes += size;
    if (alloc_bytes > peak_alloc_bytes) peak_alloc_bytes = alloc_bytes;
    return h + 1;
}

static void *tracked_calloc(size_t count, size_t size) {
    size_t bytes = count * size;
    void *p = tracked_malloc(bytes);
    if (p) memset(p, 0, bytes);
    return p;
}

static void tracked_free(void *p) {
    if (!p) return;
    AllocHeader *h = (AllocHeader *)p - 1;
    alloc_bytes -= h->size;
    free(h);
}

static void *tracked_realloc(void *old, size_t size) {
    void *p = tracked_malloc(size);
    if (!p || !old) return p;
    const size_t old_size = ((AllocHeader *)old - 1)->size;
    memcpy(p, old, size < old_size ? size : old_size);
    tracked_free(old);
    return p;
}

static const volatile void *pause_slot;
static int slot_emptied, release_writer, reader_at_lock;
static _Thread_local int waiting_reader;
static SRWLOCK *measured_lock;
static int measure;
static int64_t lock_start_ns, max_hold_ns;

static void wait_for(const int *flag, const char *message) {
    const int64_t until = real_now_ns() + INT64_C(5000000000);
    const struct timespec interval = {0, 1000000};
    while (!__atomic_load_n(flag, __ATOMIC_ACQUIRE)) {
        require(real_now_ns() < until, message);
        nanosleep(&interval, NULL);
    }
}

static void after_atomic_store(const volatile void *address) {
    if (!pause_slot || address != pause_slot) return;
    pause_slot = NULL;
    __atomic_store_n(&slot_emptied, 1, __ATOMIC_RELEASE);
    wait_for(&release_writer, "reader did not release the compaction writer");
}

static void test_acquire(SRWLOCK *lock) {
    if (waiting_reader && lock == measured_lock) __atomic_store_n(&reader_at_lock, 1, __ATOMIC_RELEASE);
    AcquireSRWLockExclusive(lock);
    held_locks++;
    if (measure && lock == measured_lock) lock_start_ns = real_now_ns();
}

static void test_release(SRWLOCK *lock) {
    if (measure && lock == measured_lock) {
        const int64_t held_ns = real_now_ns() - lock_start_ns;
        if (held_ns > max_hold_ns) max_hold_ns = held_ns;
    }
    held_locks--;
    ReleaseSRWLockExclusive(lock);
}

#define malloc tracked_malloc
#define calloc tracked_calloc
#define realloc tracked_realloc
#define free tracked_free
#define AcquireSRWLockExclusive test_acquire
#define ReleaseSRWLockExclusive test_release
#define __atomic_store_n(address, value, order) do { \
    __auto_type store_target = (address); \
    __atomic_store_n(store_target, (value), (order)); \
    after_atomic_store(store_target); \
} while (0)
#include SYNC_SOURCE
#undef __atomic_store_n
#undef AcquireSRWLockExclusive
#undef ReleaseSRWLockExclusive
#undef malloc
#undef calloc
#undef realloc
#undef free

static const uint64_t live_base = UINT64_C(0x2000000000);
static uint64_t live_key(unsigned i) { return live_base + (uint64_t)i * 64; }

static void churn(int legacy) {
    enum { LIVE = 3000, PER_FRAME = 25, FRAMES = 24000 };
    Obj *identity[LIVE];
    for (unsigned i = 0; i < LIVE; i++) {
        identity[i] = obj_lookup(live_key(i), K_MUTEX);
        require(obj_nockpt(live_key(i), K_MUTEX) == identity[i], "thread cache finds the live object");
    }
    const uint64_t initial_cap = cap;
    Table *initial_table = live;
    uint64_t next = UINT64_C(0x3000000000);
    size_t midpoint_peak = 0;
    measure = 1;
    for (unsigned f = 0; f < FRAMES; f++) {
        if (f == FRAMES / 2) midpoint_peak = peak_alloc_bytes;
        uint64_t keys[PER_FRAME];
        for (unsigned i = 0; i < PER_FRAME; i++) {
            keys[i] = next;
            next += 64;
            obj_lookup(keys[i], i & 1 ? K_EVENT : K_MUTEX);
        }
        for (unsigned i = 0; i < PER_FRAME; i++) drop(keys[i]);
        guest_elapsed += 16666667;
    }
    measure = 0;
    for (unsigned i = 0; i < LIVE; i++) {
        require(obj_lookup(live_key(i), K_MUTEX) == identity[i], "live identity survives churn");
        require(obj_nockpt(live_key(i), K_MUTEX) == identity[i], "cached live identity survives churn");
    }
    printf("%s: %u transient objects, %llu slots, %.2f MiB peak tracked (%.2f at midpoint), %.3f ms max exclusive hold\n",
           legacy ? "legacy" : "churn", FRAMES * PER_FRAME, (unsigned long long)cap,
           peak_alloc_bytes / 1048576.0, midpoint_peak / 1048576.0, max_hold_ns / 1e6);
    fflush(stdout);
    if (legacy) {
        require(cap > initial_cap * 2, "compaction bypass retains legacy growth");
    } else {
        require(cap == initial_cap && live == initial_table, "sparse churn retains the initial table allocation");
        require(peak_alloc_bytes <= midpoint_peak + (1u << 20), "tracked allocation plateaus during churn");
        require(peak_alloc_bytes < (40u << 20), "tracked allocation stays under 40 MiB");
    }
}

/* Occupy previously unused home slots, so each finalized object advances used by one. */
static uint64_t fill_to_threshold(void) {
    uint64_t next = UINT64_C(0x4000000000);
    const uint64_t initial_cap = cap;
    while (used < initial_cap / 2) {
        const uint64_t key = next;
        next += 64;
        if (table[slot_of(key, cap)]) continue;
        obj_lookup(key, K_EVENT);
        drop(key);
    }
    return next;
}

static void growth(void) {
    enum { QUARTER = 16384, LIVE = 200000 };
    static Obj *identity[LIVE];
    for (unsigned i = 0; i < QUARTER; i++) identity[i] = obj_lookup(live_key(i), K_EVENT);
    const uint64_t next = fill_to_threshold(), before = cap;
    measure = 1;
    Obj *added = obj_lookup(next, K_EVENT);
    require(cap == before * 2, "one-quarter live at the half-used threshold triggers growth");
    for (unsigned i = QUARTER; i < LIVE; i++) identity[i] = obj_lookup(live_key(i), K_EVENT);
    measure = 0;
    require(cap >= 524288 && used == LIVE + 1 && used * 2 <= cap, "live objects still grow the table");
    for (unsigned i = 0; i < LIVE; i++)
        require(find_unlocked(live_key(i), K_EVENT) == identity[i], "lock-free lookup preserves identity after real growth");
    require(find_unlocked(next, K_EVENT) == added, "the insertion at the quarter boundary retains its identity");
    printf("growth: %u live objects, %llu slots, %.3f ms max exclusive hold\n",
           LIVE + 1, (unsigned long long)cap, max_hold_ns / 1e6);
}

static void fallback(void) {
    enum { LIVE = 256 };
    Obj *identity[LIVE];
    for (unsigned i = 0; i < LIVE; i++) identity[i] = obj_lookup(live_key(i), K_MUTEX);
    const uint64_t next = fill_to_threshold(), before = cap;
    Table *original = live;
    /* The grown table must still be allocated and safely published when scratch is refused. */
    fail_malloc_size = LIVE * (sizeof(Obj *) + sizeof(uint64_t));
    Obj *added = obj_lookup(next, K_EVENT);
    require(failed_mallocs == 1, "compaction attempts the scratch allocation");
    require(cap == before * 2 && live != original && used == LIVE + 1, "scratch OOM falls back to one valid growth");
    for (unsigned i = 0; i < LIVE; i++)
        require(find_unlocked(live_key(i), K_MUTEX) == identity[i], "growth after scratch OOM preserves live identity");
    require(find_unlocked(next, K_EVENT) == added, "insert completes after scratch OOM");
    require(obj_lookup(next, K_MUTEX) == added, "a slot stays usable for a guest address's new object kind");
    require(!find_unlocked(next, K_EVENT), "a previous object kind is rejected after reuse");
    puts("fallback: scratch OOM retained identity and insertion through successful doubling");
}

static uint64_t incoming_key;
static Obj *reader_identity;
static void *writer(void *unused) {
    (void)unused;
    require(obj_lookup(incoming_key, K_EVENT) != NULL, "writer inserts after compaction");
    return NULL;
}

static void *reader(void *unused) {
    (void)unused;
    waiting_reader = 1;
    reader_identity = obj_lookup(live_key(0), K_MUTEX);
    return NULL;
}

static void concurrent(void) {
    Obj *identity = obj_lookup(live_key(0), K_MUTEX);
    Table *original = live;
    incoming_key = fill_to_threshold();
    pause_slot = &table[find_slot_locked(live_key(0), 1)];
    pthread_t writer_thread, reader_thread;
    require(!pthread_create(&writer_thread, NULL, writer, NULL), "start compaction writer");
    wait_for(&slot_emptied, "in-place compaction did not clear the reader's live slot");
    require(!find_unlocked(live_key(0), K_MUTEX), "lookup during the move can miss safely");
    require(!pthread_create(&reader_thread, NULL, reader, NULL), "start lookup reader");
    wait_for(&reader_at_lock, "a lookup that missed did not take the locked path");
    __atomic_store_n(&release_writer, 1, __ATOMIC_RELEASE);
    require(!pthread_join(writer_thread, NULL) && !pthread_join(reader_thread, NULL), "join both table threads");
    require(reader_identity == identity && live == original, "reader found the same object under the lock");
    require(find_unlocked(live_key(0), K_MUTEX) == identity, "moved live object is visible again");
    puts("concurrent: a lock-free miss during a move returned the same object through the locked lookup");
}

static void multiwait(void) {
    Ctx mw = {{1}}, holder = {{2, 4}}, link = {{1, 2}};
    Ctx linked_holder = {{3, 5}}, link_other = {{1, 3}};
    imp__ZN2nn2os19InitializeMultiWaitEPNS0_13MultiWaitTypeE(&mw);
    imp__ZN2nn2os25InitializeMultiWaitHolderEPNS0_19MultiWaitHolderTypeEPNS0_9EventTypeE(&holder);
    imp__ZN2nn2os25InitializeMultiWaitHolderEPNS0_19MultiWaitHolderTypeEPNS0_9EventTypeE(&linked_holder);
    imp__ZN2nn2os19LinkMultiWaitHolderEPNS0_13MultiWaitTypeEPNS0_19MultiWaitHolderTypeE(&link);
    imp__ZN2nn2os19LinkMultiWaitHolderEPNS0_13MultiWaitTypeEPNS0_19MultiWaitHolderTypeE(&link_other);
    Obj *owner = obj_nockpt(1, K_MULTIWAIT), *linked = obj_nockpt(3, K_HOLDER);
    Obj *event = obj_nockpt(4, K_EVENT);
    Table *original = live;
    imp__ZN2nn2os23FinalizeMultiWaitHolderEPNS0_19MultiWaitHolderTypeE(&linked_holder);
    require(!find_unlocked(3, K_HOLDER), "a finalized holder does not resolve as live");
    uint64_t next = fill_to_threshold();
    obj_lookup(next, K_EVENT);
    require(live == original, "multiwait survives in-place table compaction");
    guest_elapsed += INT64_C(31000000000);
    next = fill_to_threshold();
    obj_lookup(next, K_EVENT);
    require(owner->links[1] == linked && linked->mw == owner && !linked->kind && linked->key == 3,
            "a dead linked holder has not been reused beyond the grave delay");
    require(find_unlocked(4, K_EVENT) == event, "the watched live event retains identity");
    event->signaled = 1;
    imp__ZN2nn2os10TryWaitAnyEPNS0_13MultiWaitTypeE(&mw);
    require(mw.x[0] == 2, "TryWaitAny resolves a live watched event after compaction");
    mw.x[0] = 1;
    imp__ZN2nn2os24UnlinkAllMultiWaitHolderEPNS0_13MultiWaitTypeE(&mw);
    require(!owner->nlinks && !linked->mw && !mw_nwatched, "UnlinkAll safely cleans up live and finalized holders");
    puts("multiwait: cached event identity, TryWaitAny and a linked tombstone survived compaction");
}

int main(int argc, char **argv) {
    require(argc == 2, "pass a test mode");
    epoch_ns = real_now_ns();
    measured_lock = &table_lock;
    if (!strcmp(argv[1], "churn")) churn(0);
    else if (!strcmp(argv[1], "legacy")) churn(1);
    else if (!strcmp(argv[1], "growth")) growth();
    else if (!strcmp(argv[1], "fallback")) fallback();
    else if (!strcmp(argv[1], "concurrent")) concurrent();
    else if (!strcmp(argv[1], "multiwait")) multiwait();
    else require(0, "unknown test mode");
    return 0;
}
