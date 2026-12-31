/* Compile the whole video HLE. Substitute only guest host services and the
   codec callback to make precise blocking, burst output and failures reproducible. */
#define _GNU_SOURCE
#include <stdatomic.h>
#include "hyrule_env.h"
#include "nn_video.c"

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d: %s\n", test_name, __LINE__, #x); exit(1); } } while (0)
#define POLL(x) do { \
    const int64_t until = hos_now_ns() + 1500000000; \
    while (!(x) && hos_now_ns() < until) usleep(1000); \
    CHECK(x); \
} while (0)

static const char *test_name;
static const uint64_t decoder_id = 1, pool_id = 2;
static _Atomic int starts, start_attempts, joins, cleanups, backend_flushes, backend_closes;
static _Atomic int ready_signalled;
static _Atomic int deferred_signals, pause_deferred_signal, deferred_signal_paused;
static _Atomic int pause_ready_init, ready_init_paused;
static _Atomic int callback_attempts, lifecycle_waits, acquire_waits;
static _Atomic int timer_creates, timer_closes;
static _Atomic int pause_acquirer, acquirer_paused;
static _Atomic int64_t clock_offset;
static _Thread_local int guest_core;
static _Thread_local int expect_join;
static _Thread_local SRWLOCK *tracked_lock;
static _Thread_local int tracked_write_held;
static _Thread_local HANDLE tracked_timer;
static int thread_failure;
static pthread_mutex_t gate_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cond = PTHREAD_COND_INITIALIZER;
enum Gate { OPEN, BEFORE_PICTURES, AFTER_PICTURES };
static int gate_stage, gate_entered;
static int eos_pictures;
static pthread_t guest;

void hos_log(const char *fmt, ...) { (void)fmt; }
void *hos_xrealloc(void *p, size_t n, const char *why) { (void)why; return realloc(p, n); }
void *hos_xcalloc(size_t count, size_t n, const char *why) { (void)why; return calloc(count, n); }
void *hos_guest_range(uint64_t addr, uint64_t size) { (void)size; return GP(addr); }
uint64_t hos_sys_alloc(size_t n, size_t alignment) { (void)n; (void)alignment; return 3; }
enum { K_EVENT };
typedef struct { uint64_t key; } Obj;
static Obj event_keys[] = {{3}, {4}};
static Obj *__attribute__((unused)) obj_lookup(uint64_t key, int kind) {
    CHECK((key == 3 || key == 4) && kind == K_EVENT);
    return &event_keys[key - 3];
}
static Obj *obj(uint64_t key, int kind) {
    /* Production obj() checkpoints before its lookup. */
    CHECK(!(guest_core && tracked_write_held));
    return obj_lookup(key, kind);
}
static void event_init(uint64_t key, int signaled, int autoclear) {
    CHECK(key == 3 && !autoclear);
    obj(key, K_EVENT);   /* event_init goes through fresh(), which calls obj(). */
    if (atomic_load(&pause_ready_init)) {
        atomic_store(&ready_init_paused, 1);
        while (atomic_load(&pause_ready_init)) usleep(1000);
    }
    atomic_store(&ready_signalled, signaled);
}
static void event_signal(Obj *o) {
    if (o->key == 4) {
        CHECK(!tracked_write_held);
        if (atomic_load(&pause_deferred_signal)) {
            atomic_store(&deferred_signal_paused, 1);
            while (atomic_load(&pause_deferred_signal)) usleep(1000);
        }
        atomic_fetch_add(&deferred_signals, 1);
    } else {
        atomic_store(&ready_signalled, 1);
    }
}
static void event_clear(Obj *o) {
    CHECK(o->key == 3);
    atomic_store(&ready_signalled, 0);
}
#include "video_sync_events.inc"
int64_t hos_now_ns(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (int64_t)time.tv_sec * 1000000000 + time.tv_nsec + atomic_load(&clock_offset);
}
int hos_vcore_away(void) {
    const int held = guest_core;
    guest_core = 0;
    return held;
}
void hos_vcore_back(void) {
    CHECK(!guest_core && !tracked_write_held);
    guest_core = 1;
}

enum { SHORT_SLEEP_TIMER_THREADS = 6 };
typedef struct HosThread HosThread;
static HosThread *hos_self(void) { return NULL; }
static int hos_thread_serial(const HosThread *t) { (void)t; return 0; }
static int process_threads(void) { return 0; }
static void hos_vcore_yield(void) {}
#define HOS_CHAIN(kind, key) ((void)(key))
#include "video_timer.inc"
void hos_sleep_thread_cleanup(void) {
    timer_cleanup();
    atomic_fetch_add(&cleanups, 1);
}

HANDLE __real_CreateThread(void *, SIZE_T, LPTHREAD_START_ROUTINE, void *, DWORD, DWORD *);
DWORD __real_WaitForSingleObject(HANDLE, DWORD);
HANDLE __real_CreateWaitableTimerExW(void *, LPCWSTR, DWORD, DWORD);
BOOL __real_CloseHandle(HANDLE);
BOOL __real_SleepConditionVariableSRW(CONDITION_VARIABLE *, SRWLOCK *, DWORD, ULONG);
int __real_pthread_rwlock_wrlock(pthread_rwlock_t *);
int __real_pthread_rwlock_unlock(pthread_rwlock_t *);
HANDLE __wrap_CreateThread(void *attr, SIZE_T stack, LPTHREAD_START_ROUTINE fn, void *arg, DWORD flags, DWORD *id) {
    atomic_fetch_add(&start_attempts, 1);
    if (thread_failure) return NULL;
    HANDLE h = __real_CreateThread(attr, stack, fn, arg, flags, id);
    if (h) atomic_fetch_add(&starts, 1);
    return h;
}
DWORD __wrap_WaitForSingleObject(HANDLE h, DWORD timeout) {
    if (expect_join) {
        CHECK(!guest_core && !tracked_write_held);
        CHECK(timeout == INFINITE);
        atomic_fetch_add(&joins, 1);
    }
    return __real_WaitForSingleObject(h, timeout);
}
HANDLE __wrap_CreateWaitableTimerExW(void *attr, LPCWSTR name, DWORD flags, DWORD access) {
    CHECK(!tracked_timer);
    tracked_timer = __real_CreateWaitableTimerExW(attr, name, flags, access);
    CHECK(tracked_timer);
    atomic_fetch_add(&timer_creates, 1);
    return tracked_timer;
}
BOOL __wrap_CloseHandle(HANDLE h) {
    if (h == tracked_timer) {
        tracked_timer = NULL;
        atomic_fetch_add(&timer_closes, 1);
    }
    return __real_CloseHandle(h);
}
BOOL __wrap_SleepConditionVariableSRW(CONDITION_VARIABLE *cv, SRWLOCK *lock, DWORD ms, ULONG flags) {
    if (lock == tracked_lock) {
        CHECK(!guest_core && tracked_write_held);
        if (ms == INFINITE) atomic_fetch_add(&lifecycle_waits, 1);
        else atomic_fetch_add(&acquire_waits, 1);
    }
    const BOOL awakened = __real_SleepConditionVariableSRW(cv, lock, ms, flags);
    if (lock == tracked_lock && !expect_join && atomic_load(&pause_acquirer)) {
        /* Model a waiter descheduled before reacquiring the decoder lock. */
        ReleaseSRWLockExclusive(lock);
        atomic_store(&acquirer_paused, 1);
        while (atomic_load(&pause_acquirer)) usleep(1000);
        AcquireSRWLockExclusive(lock);
    }
    return awakened;
}
int __wrap_pthread_rwlock_wrlock(pthread_rwlock_t *l) {
    const int result = __real_pthread_rwlock_wrlock(l);
    if (!result && l == tracked_lock) {
        CHECK(!tracked_write_held);
        tracked_write_held = 1;
    }
    return result;
}
int __wrap_pthread_rwlock_unlock(pthread_rwlock_t *l) {
    if (l == tracked_lock) tracked_write_held = 0;
    return __real_pthread_rwlock_unlock(l);
}
const AVCodec *__real_avcodec_find_decoder(enum AVCodecID);
const AVCodec *__wrap_avcodec_find_decoder(enum AVCodecID id) {
    return id == AV_CODEC_ID_VP8 ? __real_avcodec_find_decoder(id) : NULL;
}
const AVCodec *__wrap_avcodec_find_decoder_by_name(const char *name) { (void)name; return NULL; }

static void gate_set(int stage) {
    pthread_mutex_lock(&gate_lock);
    gate_stage = stage;
    gate_entered = 0;
    pthread_mutex_unlock(&gate_lock);
}
static void gate_wait(int stage) {
    pthread_mutex_lock(&gate_lock);
    if (gate_stage == stage) {
        gate_entered = 1;
        while (gate_stage == stage) pthread_cond_wait(&gate_cond, &gate_lock);
    }
    pthread_mutex_unlock(&gate_lock);
}
static int is_gated(void) {
    pthread_mutex_lock(&gate_lock);
    const int entered = gate_entered;
    pthread_mutex_unlock(&gate_lock);
    return entered;
}
static void gate_release(void) {
    pthread_mutex_lock(&gate_lock);
    gate_stage = OPEN;
    pthread_cond_broadcast(&gate_cond);
    pthread_mutex_unlock(&gate_lock);
}
void *mf_av1_open(int w, int h) { (void)w; (void)h; return (void *)(uintptr_t)1; }
void mf_av1_flush(void *backend) { (void)backend; atomic_fetch_add(&backend_flushes, 1); }
void mf_av1_close(void *backend) { (void)backend; atomic_fetch_add(&backend_closes, 1); }
void mf_av1_decode(void *backend, const uint8_t *data, size_t size, int64_t pts, mf_av1_picture_fn picture, void *user) {
    (void)backend;
    CHECK(!guest_core);
    const int synchronous = strcmp(test_name, "fallback") == 0 || strcmp(test_name, "disabled") == 0;
    CHECK(pthread_equal(pthread_self(), guest) == synchronous);
    if (!strcmp(test_name, "timer")) hos_sleep_ns(1500000);
    gate_wait(BEFORE_PICTURES);
    CHECK(!data || size == 1);
    const int count = data ? *data : eos_pictures;
    if (!data) pts = 100;
    for (int i = 0; i < count; ++i) {
        uint8_t y[16], uv[8];
        memset(y, (unsigned char)(pts + i), sizeof y);
        memset(uv, 128, sizeof uv);
        atomic_fetch_add(&callback_attempts, 1);
        picture(user, y, uv, 4, 4, 4, pts + i);
    }
    gate_wait(AFTER_PICTURES);
}

static void setup(void) {
    Ctx create = {{decoder_id, 0, 4, 4}};
    if (!strcmp(test_name, "ffmpeg")) dec_init(&create, AV_CODEC_ID_VP8, "VP8");
    else dec_init_sized(&create, AV_CODEC_ID_AV1, "AV1", 4, 4);
    CHECK(!create.x[0]);
    Pref preference = {PREF_MAGIC, 4, 4, 0, 0};
    Ctx pool = {{pool_id, 0, 0, (uintptr_t)&preference, 1}};
    _ZN2nn5codec26InitializeDecoderImagePoolEPNS0_25VideoDecoderImagePoolTypeEPvmRKNS0_27VideoDecoderImagePreferenceEj(&pool);
    CHECK(!pool.x[0]);
    Ctx reg = {{decoder_id, 0, pool_id}};
    dec_register(&reg);
    if (strcmp(test_name, "ready-init-checkpoint")) {
        Ctx event = {{decoder_id}};
        CHECK(ready_event(&event) == 3);
        CHECK(atomic_load(&ready_signalled));
    }
}
static uint64_t submit_bytes(const uint8_t *data, size_t size, int64_t pts, int last) {
    uint64_t id = 0;
    Ctx c = {{(uintptr_t)&id, decoder_id, (uintptr_t)data, size, (uint64_t)pts, (uint64_t)last}};
    dec_submit(&c);
    CHECK((c.x[0] == 0) == (id != 0));
    return c.x[0];
}
static uint64_t submit(uint8_t picture_count, int64_t pts, int last) {
    return submit_bytes(&picture_count, picture_count ? 1 : 0, pts, last);
}
typedef struct { uint64_t result, fence, pts; uint32_t slot; uint8_t last, luma; } Output;
static Output acquire(void) {
    Output out = {0};
    Ctx c = {{(uintptr_t)&out.slot, (uintptr_t)&out.fence, decoder_id}};
    const int held = guest_core;
    dec_acquire(&c);
    CHECK(guest_core == held);
    out.result = c.x[0];
    if (out.result) return out;
    Ctx props = {{0, 0, 0, 0, (uintptr_t)&out.pts, (uintptr_t)&out.last, decoder_id, out.slot}};
    dec_properties(&props);
    out.luma = ((Pool *)host_of(pool_id, POOL_MAGIC))->nv12[0];
    Ctx release = {{decoder_id, out.slot}};
    dec_release(&release);
    return out;
}
static int queued(void) {
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    CHECK(d);
    AcquireSRWLockShared(&d->lock);
    const int count = d->qn;
    ReleaseSRWLockShared(&d->lock);
    return count;
}
static void check_picture(uint64_t pts, int last) {
    const Output out = acquire();
    CHECK(!out.result && !out.fence && out.pts == pts && out.luma == (uint8_t)pts && out.last == last);
}
static void teardown(void) {
    Ctx finish = {{decoder_id}};
    dec_finalize(&finish);
    CHECK(!host_of(decoder_id, DEC_MAGIC));
}
static _Atomic int acquire_done, lifecycle_done;
static Output acquired;
static void *acquirer(void *unused) {
    (void)unused;
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    CHECK(d);
    tracked_lock = &d->lock;
    guest_core = 1;
    acquired = acquire();
    atomic_store(&acquire_done, 1);
    return NULL;
}
static void *lifecycle(void *arg) {
    const char *name = arg;
    guest_core = 1;
    expect_join = 1;
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    CHECK(d);
    tracked_lock = &d->lock;
    if (strcmp(name, "Finalize") == 0) {
        Ctx finish = {{decoder_id}};
        dec_finalize(&finish);
    } else {
        Ctx c = {{decoder_id}};
        dec_flush(&c, name);
        CHECK(!c.x[0]);
    }
    CHECK(guest_core);
    atomic_fetch_add(&lifecycle_done, 1);
    return NULL;
}
static void test_async(void) {
    gate_set(BEFORE_PICTURES);
    CHECK(!submit(1, 21, 0));
    POLL(is_gated());
    CHECK(atomic_load(&starts) == 1 && queued() == 0);
    /* Even with the backend blocked, Acquire reaches its bounded wait and
       returns while the decoder is still blocked. It must not hold its core. */
    pthread_t caller;
    CHECK(!pthread_create(&caller, NULL, acquirer, NULL));
    POLL(atomic_load(&acquire_done));
    CHECK(!pthread_join(caller, NULL));
    CHECK(!acquired.result && acquired.pts == 0 && acquired.fence == 0);
    gate_release();
    check_picture(21, 0);
}
static void test_full(void) {
    CHECK(!submit(20, 1, 0));
    POLL(atomic_load(&callback_attempts) >= 9);
    CHECK(queued() == 8);
    CHECK(atomic_load(&callback_attempts) == 9);
    for (uint64_t pts = 1; pts <= 20; ++pts) check_picture(pts, 0);
}
static void test_eos_picture(void) {
    eos_pictures = 1;
    gate_set(AFTER_PICTURES);
    CHECK(!submit(0, 0, 1));
    POLL(is_gated());
    Output out = acquire();
    CHECK(!out.result && out.pts == 0 && !out.last);
    gate_release();
    check_picture(100, 1);
}
static void test_eos_history(void) {
    CHECK(!submit(1, 25, 0));
    check_picture(25, 0);
    CHECK(!submit(0, 0, 1));
    check_picture(25, 1);
}
static void test_eos_empty(void) {
    CHECK(!submit(0, 0, 1));
    const Output out = acquire();
    CHECK(!out.result && !out.fence && out.last && !out.pts);
}
static void test_teardown(const char *name, int overlap) {
    gate_set(BEFORE_PICTURES);
    CHECK(!submit(1, 32, 0));
    POLL(is_gated());
    pthread_t reset, second;
    CHECK(!pthread_create(&reset, NULL, lifecycle, (void *)name));
    POLL(atomic_load(&joins) == 1);
    CHECK(atomic_load(&backend_flushes) == 0 && atomic_load(&backend_closes) == 0);
    if (overlap) {
        CHECK(!pthread_create(&second, NULL, lifecycle, "Stop"));
        POLL(atomic_load(&lifecycle_waits) == 1);
    }
    CHECK(!submit(1, 33, 0));
    CHECK(atomic_load(&starts) == 1);
    gate_release();
    CHECK(!pthread_join(reset, NULL));
    if (overlap) CHECK(!pthread_join(second, NULL));
    CHECK(atomic_load(&joins) == 1 && atomic_load(&cleanups) == 1);
    if (!strcmp(name, "Finalize")) {
        CHECK(atomic_load(&backend_closes) == 1 && !host_of(decoder_id, DEC_MAGIC));
    } else {
        CHECK(atomic_load(&backend_flushes) == 1 + overlap && !queued());
        const Output idle = acquire();
        CHECK(!idle.result && !hos_video_sync_reached(idle.fence) && !idle.last && !idle.pts);
        CHECK(!submit(1, 77, 0));
        check_picture(77, 0);
        CHECK(atomic_load(&starts) == 2);
    }
}
static void test_fallback(void) {
    thread_failure = strcmp(test_name, "fallback") == 0;
    eos_pictures = 3;
    CHECK(!submit(20, 1, 1));
    CHECK(atomic_load(&starts) == 0);
    for (uint64_t pts = 1; pts <= 20; ++pts) check_picture(pts, 0);
    check_picture(100, 0);
    check_picture(101, 0);
    check_picture(102, 1);
    CHECK(atomic_load(&starts) == 0);
    CHECK(atomic_load(&start_attempts) == thread_failure);
}
static void test_catchup(void) {
    CHECK(!submit(8, 1, 0));
    check_picture(1, 0);
    POLL(queued() == 7);
    atomic_store(&clock_offset, 50000000);
    check_picture(8, 0);
}
static void test_limit(int limit) {
    gate_set(BEFORE_PICTURES);
    CHECK(!submit(1, 21, 0));
    POLL(is_gated());
    const int count = limit ? limit : 32;
    for (int i = 1; i < count; ++i) CHECK(!submit(1, 21 + i, 0));
    CHECK(atomic_load(&ready_signalled) == !limit);
    CHECK(submit(1, 21 + count, 0) == (limit ? RESULT_INPUT_FULL : 0));
    /* EOS is admitted even while full and all pending packets stay in order. */
    CHECK(!submit(0, 0, 1));
    gate_release();
    for (int i = 0; i < count + !limit - 1; ++i) check_picture(21 + i, 0);
    const uint64_t last = 21 + count + !limit - 1;
    const Output out = acquire();
    CHECK(!out.result && !out.fence && out.pts == last && out.luma == last);
    if (!out.last) check_picture(last, 1);
    CHECK(atomic_load(&ready_signalled));
}
static pthread_barrier_t submit_barrier;
static void *concurrent_submit(void *unused) {
    (void)unused;
    pthread_barrier_wait(&submit_barrier);
    return (void *)(uintptr_t)submit(1, 24, 0);
}
static void test_limit_concurrent(void) {
    gate_set(BEFORE_PICTURES);
    CHECK(!submit(1, 21, 0));
    POLL(is_gated());
    CHECK(!submit(1, 22, 0) && !submit(1, 23, 0));
    CHECK(!pthread_barrier_init(&submit_barrier, NULL, 3));
    pthread_t first, second;
    CHECK(!pthread_create(&first, NULL, concurrent_submit, NULL));
    CHECK(!pthread_create(&second, NULL, concurrent_submit, NULL));
    pthread_barrier_wait(&submit_barrier);
    void *result1, *result2;
    CHECK(!pthread_join(first, &result1) && !pthread_join(second, &result2));
    CHECK(!pthread_barrier_destroy(&submit_barrier));
    CHECK((!result1 && (uintptr_t)result2 == RESULT_INPUT_FULL) ||
          (!result2 && (uintptr_t)result1 == RESULT_INPUT_FULL));
    CHECK(!atomic_load(&ready_signalled));
    gate_release();
    for (uint64_t pts = 21; pts <= 24; ++pts) check_picture(pts, 0);
    CHECK(atomic_load(&ready_signalled));
}
static void test_eos_full(void) {
    eos_pictures = 13;
    CHECK(!submit(0, 0, 1));
    POLL(atomic_load(&callback_attempts) >= 10);
    CHECK(queued() == 8);
    for (uint64_t pts = 100; pts < 112; ++pts) check_picture(pts, 0);
    check_picture(112, 1);
}
static void test_stop_full(void) {
    CHECK(!submit(20, 1, 0));
    POLL(atomic_load(&callback_attempts) == 9);
    CHECK(queued() == 8);
    pthread_t reset;
    CHECK(!pthread_create(&reset, NULL, lifecycle, "Stop"));
    CHECK(!pthread_join(reset, NULL));
    CHECK(atomic_load(&joins) == 1 && atomic_load(&cleanups) == 1 && !queued());
    CHECK(!submit(1, 60, 0));
    check_picture(60, 0);
}
static void test_acquire_finalize(void) {
    gate_set(BEFORE_PICTURES);
    CHECK(!submit(1, 69, 0));
    POLL(is_gated());
    atomic_store(&pause_acquirer, 1);
    pthread_t reset, caller;
    CHECK(!pthread_create(&caller, NULL, acquirer, NULL));
    POLL(atomic_load(&acquire_waits));
    CHECK(!pthread_create(&reset, NULL, lifecycle, "Finalize"));
    POLL(atomic_load(&joins) == 1);
    POLL(atomic_load(&acquirer_paused));
    gate_release();
    POLL(atomic_load(&lifecycle_waits) == 1);
    CHECK(!atomic_load(&backend_closes));
    atomic_store(&pause_acquirer, 0);
    CHECK(!pthread_join(caller, NULL) && !pthread_join(reset, NULL));
    CHECK(acquired.result == RESULT_NO_OUTPUT);
    CHECK(atomic_load(&backend_closes) == 1);
}
typedef struct { uint64_t id, pts; } SequencedSubmit;
static void *submit_with_core(void *arg) {
    SequencedSubmit *call = arg;
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    tracked_lock = &d->lock;
    guest_core = 1;
    uint8_t count = 1;
    Ctx c = {{(uintptr_t)&call->id, decoder_id, (uintptr_t)&count, 1, call->pts}};
    dec_submit(&c);
    CHECK(!c.x[0] && guest_core && !tracked_write_held);
    return NULL;
}
static void test_deferred_checkpoint(void) {
    const uint64_t sequence = (uint64_t)InterlockedCompareExchange64(&submissions, 0, 0);
    const uint64_t fence = SYNC_IDLE_TAG | (SYNC_IDLE_MASK & sequence);
    CHECK(hos_video_sync_defer(4, fence));
    CHECK(!hos_video_sync_reached(fence) && hos_video_sync_waiting(4));
    atomic_store(&pause_deferred_signal, 1);
    SequencedSubmit first = {0, 21}, second = {0, 22};
    pthread_t caller;
    CHECK(!pthread_create(&caller, NULL, submit_with_core, &first));
    POLL(atomic_load(&deferred_signal_paused));
    submit_with_core(&second);
    CHECK(first.id == sequence + 1 && second.id == sequence + 2);
    atomic_store(&pause_deferred_signal, 0);
    CHECK(!pthread_join(caller, NULL));
    CHECK(atomic_load(&deferred_signals) == 1 && hos_video_sync_reached(fence) && !hos_video_sync_waiting(4));
    check_picture(21, 0);
    check_picture(22, 0);
}
static void fill_input(void) {
    gate_set(BEFORE_PICTURES);
    CHECK(!submit(1, 21, 0));
    POLL(is_gated());
    for (uint64_t pts = 22; pts <= 24; ++pts) CHECK(!submit(1, (int64_t)pts, 0));
    CHECK(submit(1, 25, 0) == RESULT_INPUT_FULL);
}
static void test_ready_clear_checkpoint(void) {
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    tracked_lock = &d->lock;
    guest_core = 1;
    fill_input();
    CHECK(!atomic_load(&ready_signalled) && guest_core);
    gate_release();
    for (uint64_t pts = 21; pts <= 24; ++pts) check_picture(pts, 0);
    CHECK(atomic_load(&ready_signalled));
}
static void *ready_getter(void *unused) {
    (void)unused;
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    tracked_lock = &d->lock;
    guest_core = 1;
    Ctx event = {{decoder_id}};
    CHECK(ready_event(&event) == 3 && guest_core);
    return NULL;
}
static void test_ready_init_checkpoint(void) {
    fill_input();
    atomic_store(&pause_ready_init, 1);
    pthread_t getter, reset;
    CHECK(!pthread_create(&getter, NULL, ready_getter, NULL));
    POLL(atomic_load(&ready_init_paused));
    CHECK(!pthread_create(&reset, NULL, lifecycle, "Flush"));
    POLL(atomic_load(&joins) == 1);
    gate_release();
    CHECK(!pthread_join(reset, NULL));
    CHECK(!queued());
    atomic_store(&pause_ready_init, 0);
    CHECK(!pthread_join(getter, NULL));
    CHECK(atomic_load(&ready_signalled));
    test_ready_clear_checkpoint();
}
static void test_timer(void) {
    CHECK(!submit(1, 21, 0));
    check_picture(21, 0);
    CHECK(!submit(1, 22, 0));
    check_picture(22, 0);
    CHECK(atomic_load(&timer_creates) == 1 && atomic_load(&timer_closes) == 0);
    teardown();
    CHECK(atomic_load(&timer_closes) == 1);
    hos_sleep_ns(1500000);
    timer_cleanup();
    timer_cleanup();
    CHECK(atomic_load(&timer_creates) == 2 && atomic_load(&timer_closes) == 2);
    hos_sleep_ns(1500000);
    timer_cleanup();
    CHECK(atomic_load(&timer_creates) == 3 && atomic_load(&timer_closes) == 3);
}
static int decoder_eos(void) {
    Dec *d = host_of(decoder_id, DEC_MAGIC);
    CHECK(d);
    AcquireSRWLockShared(&d->lock);
    const int eos = d->eos;
    ReleaseSRWLockShared(&d->lock);
    return eos;
}
static void test_ffmpeg(void) {
    /* Two independent 16x16 VP8 frames encoded from solid-luma YUV420P. */
    static const uint8_t packet[2][31] = {
        {0x10,0x02,0x00,0x9d,0x01,0x2a,0x10,0x00,0x10,0x00,0x00,0x47,0x08,0x85,0x85,0x88,
         0x85,0x84,0x88,0x02,0x02,0x00,0x0c,0x0d,0x60,0x00,0xfe,0xff,0x2e,0x4c,0x00},
        {0x10,0x02,0x00,0x9d,0x01,0x2a,0x10,0x00,0x10,0x00,0x00,0x47,0x08,0x85,0x85,0x88,
         0x85,0x84,0x88,0x02,0x02,0x00,0x0c,0x0d,0x60,0x00,0xfe,0xfd,0x6e,0x48,0x00},
    };
    CHECK(!submit_bytes(packet[0], sizeof packet[0], 44, 0));
    CHECK(!submit_bytes(packet[1], sizeof packet[1], 81, 1));
    POLL(decoder_eos());
    check_picture(44, 0);
    check_picture(81, 1);
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    test_name = argv[1];
    guest = pthread_self();
    setup();
    if (!strcmp(test_name, "async")) test_async();
    else if (!strcmp(test_name, "full")) test_full();
    else if (!strcmp(test_name, "eos-picture")) test_eos_picture();
    else if (!strcmp(test_name, "eos-history")) test_eos_history();
    else if (!strcmp(test_name, "eos-empty")) test_eos_empty();
    else if (!strcmp(test_name, "flush")) test_teardown("Flush", 0);
    else if (!strcmp(test_name, "stop")) test_teardown("Stop", 0);
    else if (!strcmp(test_name, "finalize")) test_teardown("Finalize", 0);
    else if (!strcmp(test_name, "overlapping-teardown")) test_teardown("Flush", 1);
    else if (!strcmp(test_name, "fallback") || !strcmp(test_name, "disabled")) test_fallback();
    else if (!strcmp(test_name, "catchup")) test_catchup();
    else if (!strcmp(test_name, "limit")) test_limit(4);
    else if (!strcmp(test_name, "limit-default")) test_limit(16);
    else if (!strcmp(test_name, "limit-zero")) test_limit(0);
    else if (!strcmp(test_name, "limit-concurrent")) test_limit_concurrent();
    else if (!strcmp(test_name, "timer")) test_timer();
    else if (!strcmp(test_name, "ffmpeg")) test_ffmpeg();
    else if (!strcmp(test_name, "eos-full")) test_eos_full();
    else if (!strcmp(test_name, "stop-full")) test_stop_full();
    else if (!strcmp(test_name, "acquire-finalize")) test_acquire_finalize();
    else if (!strcmp(test_name, "deferred-checkpoint")) test_deferred_checkpoint();
    else if (!strcmp(test_name, "ready-clear-checkpoint")) test_ready_clear_checkpoint();
    else if (!strcmp(test_name, "ready-init-checkpoint")) test_ready_init_checkpoint();
    else return 2;
    teardown();
    Ctx pool = {{pool_id}};
    _ZN2nn5codec24FinalizeDecoderImagePoolEPNS0_25VideoDecoderImagePoolTypeE(&pool);
    CHECK(atomic_load(&starts) == atomic_load(&cleanups));
    printf("ok %s\n", test_name);
    return 0;
}
