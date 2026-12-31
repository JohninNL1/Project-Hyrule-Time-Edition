#include "gpu/vk/texture_ahead.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <mutex>
#include <new>
#include <pthread.h>
#include <utility>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

constexpr size_t UNIT = 0x10000;
constexpr uint32_t PS5_KERNEL_PROT_CPU_READ = 1;
enum { U_RESERVED, U_COMMITTED };
alignas(UNIT) static std::array<uint8_t, UNIT * 3> guest{};
const uintptr_t HOS_PS5_GUEST_LO = (uintptr_t)guest.data();
static bool window_reserved = true;
static uint8_t unit_state[] = {U_COMMITTED, U_COMMITTED, U_COMMITTED};
static uint8_t cold[3]{};
static uint8_t* cold_watch = cold;
static int protection_queries;
static std::array<uint32_t, 3> protection{1, 1, 1};
static pthread_mutex_t window_lock = PTHREAD_MUTEX_INITIALIZER;

bool in_window(uintptr_t lo, uintptr_t hi) {
    return lo >= HOS_PS5_GUEST_LO && hi <= HOS_PS5_GUEST_LO + guest.size() && lo < hi;
}
int sceKernelQueryMemoryProtection(void* at, void** start, void** end, uint32_t* prot) {
    const auto unit = ((uintptr_t)at - HOS_PS5_GUEST_LO) / UNIT;
    *start = guest.data() + unit * UNIT;
    *end = guest.data() + (unit + 1) * UNIT;
    *prot = protection[unit];
    ++protection_queries;
    return 0;
}
// BACKED_COPY

struct NativePool { uint64_t reserved; };
struct NativeTexture {
    uint64_t serial;
    struct { uint64_t size; } L;
    NativePool* pool;
};
struct LiveSlot {
    uint64_t gpu;
    NativeTexture t;
    uint64_t ahead_pool;
};
constexpr unsigned LIVE_SLOTS = 64;
LiveSlot live_slots[LIVE_SLOTS]{};
LiveSlot* live = live_slots;
pthread_rwlock_t live_lock = PTHREAD_RWLOCK_INITIALIZER;
unsigned live_slot(uint64_t gpu) { return (gpu >> 9) & (LIVE_SLOTS - 1); }
bool TryAcquireSRWLockShared(pthread_rwlock_t* lock) { return pthread_rwlock_tryrdlock(lock) == 0; }
void ReleaseSRWLockShared(pthread_rwlock_t* lock) { pthread_rwlock_unlock(lock); }
#define GP(gpu) (guest.data() + (gpu))
// LIVE_SNAPSHOT

constexpr uint64_t MiB = 1ull << 20;
uint8_t pool_pressure;
bool emergency;
uint64_t process_room;
uint64_t hos_ps5_direct_room() { return process_room; }
bool hos_ps5_mem_emergency() { return emergency; }
uint64_t ps5_tex_reserve() { return 1024 * MiB; }
uint64_t ahead_reserve() { return 64 * MiB; }
using namespace mkwvk;
// PRESSURE

struct Texture {
    uint64_t gpu = 1, guest_size = 8, announced_serial = 4;
    int d{};
    struct { uint64_t size = 8; } L;
    uint64_t ahead_identity = 9, blocks_hash = 42;
    std::atomic<uint64_t> ahead_serial{4};
    bool gpu_written = false, uploaded = true;
};
std::mutex ahead_mu;
texture_ahead::Frame ahead_frame;
texture_ahead::Queue<int> ahead_queue;
texture_ahead::Learned ahead_drawn;
std::vector<uint8_t> ahead_scratch;
bool ahead_loaded = true, ahead_dirty = false, ahead_running = false;
// COUNTS
texture_ahead::CacheIo ahead_cache;
constexpr uint64_t kAheadMiB = MiB;
constexpr const char* kAheadFile = "texture_fixture_cache.bin";
uint64_t total_bytes = 256 * MiB, ahead_budget_bytes = 512 * MiB;
double ahead_limit(const char*, double fallback, double, double) { return fallback; }
uint64_t ahead_frame_bytes() { return 4 * MiB; }
bool texture_ahead_enabled() { return true; }
void logf(const char*, ...) {}

struct PresentIo {
    std::mutex mu;
    std::condition_variable cv;
    bool reading = false, writing = false, allow_read = false, allow_write = false, wrote = false;
} present_io;
bool ahead_load_file(texture_ahead::Learned& learned) {
    std::unique_lock lock(present_io.mu);
    present_io.reading = true;
    present_io.cv.notify_all();
    present_io.cv.wait(lock, [] { return present_io.allow_read; });
    return learned.remember(27);
}
bool ahead_save_file(std::span<const uint64_t> keys) {
    std::unique_lock lock(present_io.mu);
    present_io.writing = true;
    present_io.cv.notify_all();
    present_io.cv.wait(lock, [] { return present_io.allow_write; });
    present_io.wrote = keys.size() == 2 && keys[0] == 27 && keys[1] == 42;
    return present_io.wrote;
}
void ahead_io_cleanup() {}
bool current_live = true, gpu_source = false;
std::array<uint8_t, 8> version{9};
int identity_reads = 0;
int demand_uploads = 0;
void note_texture_demand_upload(const Texture&) { ++demand_uploads; }
bool ahead_snapshot(uint64_t, uint64_t, uint64_t, void* dest) {
    if (!current_live) return false;
    std::memcpy(dest, version.data(), version.size());
    return true;
}
bool ahead_gpu_source(uint64_t, uint64_t) { return gpu_source; }
bool ahead_eligible(int, uint64_t, uint64_t) { return true; }
int64_t ahead_now_ms() { return 10000; }
const uint8_t* memory_as_submitted(uint64_t, const uint8_t* live, uint64_t, std::vector<uint8_t>&) {
    ++identity_reads;
    return live;
}
uint64_t ahead_source_identity(int, const auto&, uint64_t, const uint8_t* bytes) { return bytes[0]; }
// CURRENT_IDENTITY
// VALIDATE
// RECORD_LEARNED
// FRAME
// CLOSE

// VMA's call boundary records the pools, flags and fallback requests made by the renderer.
struct VkImageCreateInfo {};
using VkImage = int;
using VmaAllocation = int;
using VmaPool = int;
constexpr int VK_NULL_HANDLE = 0, VK_SUCCESS = 0;
constexpr int VMA_ALLOCATION_CREATE_NEVER_ALLOCATE_BIT = 0x1, VMA_ALLOCATION_CREATE_WITHIN_BUDGET_BIT = 0x2;
constexpr int VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT = 0x4, VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE = 0x8;
struct VmaAllocationCreateInfo {
    int flags, requiredFlags, pool, usage;
};
int vma = 1;
VmaPool texture_pool = 0, image_pool = 0;
VmaPool available_pool = -1;
std::vector<VmaAllocationCreateInfo> allocations;
bool env_on(const char*) { return false; }
int vmaCreateImage(int, const VkImageCreateInfo*, const VmaAllocationCreateInfo* info, VkImage* image, VmaAllocation* allocation,
                   void*) {
    allocations.push_back(*info);
    if (info->pool != available_pool) return -1;
    *image = 7;
    *allocation = 11;
    return VK_SUCCESS;
}
// EXISTING_BLOCK_ALLOCATION

static void check_existing_blocks() {
    VkImage image = 0;
    VmaAllocation allocation = 0;
    CHECK(!create_image_in_existing_blocks({}, image, allocation, true));
    CHECK(allocations.size() == 1 && allocations.back().pool == 0 && !image && !allocation);
    texture_pool = 41;
    image_pool = 42;
    available_pool = 41;
    CHECK(create_image_in_existing_blocks({}, image, allocation, true) && image == 7 && allocation == 11);
    CHECK(allocations.size() == 2 && allocations.back().pool == 41);
    available_pool = 0;
    CHECK(create_image_in_existing_blocks({}, image, allocation, false));
    CHECK(allocations.size() == 4 && allocations[2].pool == 42 && allocations[3].pool == 0);
    available_pool = -1;
    CHECK(!create_image_in_existing_blocks({}, image, allocation, true));
    CHECK(allocations.size() == 6 && allocations[4].pool == 41 && allocations[5].pool == 0);
    for (const auto& request : allocations) {
        CHECK(request.flags == (VMA_ALLOCATION_CREATE_NEVER_ALLOCATE_BIT | VMA_ALLOCATION_CREATE_WITHIN_BUDGET_BIT));
        CHECK(request.requiredFlags == VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        CHECK(request.usage == (request.pool ? 0 : VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE));
    }
}

static void check_backed_read() {
    const uint8_t* source = guest.data() + UNIT - 2;
    const std::array<uint8_t, 4> expected{1, 2, 3, 4};
    std::copy(expected.begin(), expected.end(), guest.begin() + UNIT - 2);
    std::array<uint8_t, 4> result{};
    CHECK(hos_ps5_copy_backed(result.data(), source, result.size()));
    CHECK(result == expected && protection_queries == 2);

    result.fill(0);
    unit_state[1] = U_RESERVED;
    CHECK(!hos_ps5_copy_backed(result.data(), source, result.size()) && result[0] == 0);
    CHECK(protection_queries == 2);
    unit_state[1] = U_COMMITTED;
    cold[1] = 1;
    CHECK(!hos_ps5_copy_backed(result.data(), source, result.size()) && result[0] == 0);
    cold[1] = 2;
    CHECK(!hos_ps5_copy_backed(result.data(), source, result.size()) && result[0] == 0);
    cold[1] = 0;
    CHECK(protection_queries == 2);
    protection[1] = 0;
    CHECK(!hos_ps5_copy_backed(result.data(), source, result.size()) && result[0] == 0);
    protection[1] = 1;

    CHECK(pthread_mutex_lock(&window_lock) == 0);
    CHECK(!hos_ps5_copy_backed(result.data(), source, result.size()) && result[0] == 0);
    CHECK(pthread_mutex_unlock(&window_lock) == 0);
    CHECK(!hos_ps5_copy_backed(result.data(), guest.data() + guest.size() - 1, result.size()));
    CHECK(!hos_ps5_copy_backed(result.data(), reinterpret_cast<void*>(UINTPTR_MAX - 1), result.size()));
    CHECK(hos_ps5_copy_backed(result.data(), source, result.size()) && result == expected);
}

static void check_live_source() {
    constexpr uint64_t gpu = UNIT - 2;
    auto& slot = live_slots[live_slot(gpu)];
    auto* pool = new (guest.data() + 2 * UNIT) NativePool{61};
    slot = {gpu, {17, {4}, pool}, pool->reserved};
    std::array<uint8_t, 4> result{};
    CHECK(hos_nvn_texture_ahead_snapshot(gpu, 17, result.size(), result.data()) && result[3] == 4);
    result.fill(0);
    slot.t.serial = 18;
    CHECK(!hos_nvn_texture_ahead_snapshot(gpu, 17, result.size(), result.data()) && result[3] == 0);
    CHECK(hos_nvn_texture_ahead_snapshot(gpu, 18, result.size(), nullptr));
    CHECK(!hos_nvn_texture_ahead_snapshot(gpu, 18, result.size() - 1, nullptr));
    pool->reserved = 0;
    CHECK(!hos_nvn_texture_ahead_snapshot(gpu, 18, result.size(), result.data()));
    pool->reserved = 62;
    CHECK(!hos_nvn_texture_ahead_snapshot(gpu, 18, result.size(), result.data()));
    slot.ahead_pool = 62;
    CHECK(hos_nvn_texture_ahead_snapshot(gpu, 18, result.size(), result.data()));
    CHECK(pthread_rwlock_wrlock(&live_lock) == 0);
    CHECK(!hos_nvn_texture_ahead_snapshot(gpu, 18, result.size(), result.data()));
    CHECK(pthread_rwlock_unlock(&live_lock) == 0);
    slot.gpu = 0;
    CHECK(!hos_nvn_texture_ahead_snapshot(gpu, 18, result.size(), result.data()));
}

static void check_process_pressure() {
    process_room = 1088 * MiB;
    CHECK(!ahead_pressure());
    process_room--;
    CHECK(ahead_pressure());
    process_room = 1088 * MiB;
    pool_pressure = 1;
    CHECK(ahead_pressure());
    pool_pressure = 0;
    emergency = true;
    CHECK(ahead_pressure());
    emergency = false;
}

static void check_provisional_upload() {
    ahead_frame.reset(300, 2000000, 4 * MiB);
    Texture stable;
    ahead_validate(stable);
    CHECK(stable.uploaded && stable.blocks_hash == 42 && stable.ahead_serial == 0 && identity_reads == 1);

    Texture changed;
    version[0] = 7;
    ahead_validate(changed);
    CHECK(!changed.uploaded && !changed.blocks_hash && changed.ahead_serial == 0 && identity_reads == 2);

    Texture reused;
    reused.announced_serial = 5;
    ahead_validate(reused);
    CHECK(!reused.uploaded && reused.ahead_serial == 0 && identity_reads == 2);

    Texture canceled;
    current_live = false;
    ahead_validate(canceled);
    CHECK(!canceled.uploaded && canceled.ahead_serial == 0 && identity_reads == 2);

    Texture gpu_image;
    gpu_image.gpu_written = true;
    ahead_validate(gpu_image);
    CHECK(gpu_image.uploaded && gpu_image.blocks_hash == 42 && gpu_image.ahead_serial == 0 && identity_reads == 2);
    CHECK(demand_uploads == 1);
    current_live = true;
    version[0] = 9;
    ahead_frame.reset(300, 2000000, 0);
    Texture exhausted;
    ahead_validate(exhausted);
    CHECK(!exhausted.uploaded && exhausted.ahead_serial == 0 && identity_reads == 2);
}

static void check_learning_budget() {
    ahead_frame.reset(300, 2000000, 4 * MiB);
    const int no_reads = identity_reads;
    CHECK(!ahead_frame.can_run(0, false));
    for (uint64_t i = 1; i <= 16; ++i) {
        Texture tex;
        tex.gpu = i * 4 * MiB;
        tex.guest_size = tex.L.size = 4 * MiB;
        CHECK(ahead_queue.made(tex.gpu, tex.guest_size, tex.announced_serial, 8000, 0));
        ahead_record_learned(tex);
    }
    CHECK(identity_reads == no_reads);

    std::array<Texture, 16> candidates;
    std::array<std::thread, 16> callers;
    const uint64_t bytes_before = ahead_counts.read_bytes;
    for (size_t i = 0; i < candidates.size(); ++i) {
        Texture& tex = candidates[i];
        tex.gpu = (100 + i) * MiB;
        tex.guest_size = tex.L.size = MiB / 4;
        CHECK(ahead_queue.made(tex.gpu, tex.guest_size, tex.announced_serial, 8000, 0));
    }
    for (size_t i = 0; i < candidates.size(); ++i) callers[i] = std::thread([&, i] { ahead_record_learned(candidates[i]); });
    for (auto& caller : callers) caller.join();
    CHECK(identity_reads > no_reads && identity_reads <= no_reads + 4);
    CHECK(ahead_counts.read_bytes - bytes_before <= MiB);

    ahead_frame.reset(300, 2000000, 4 * MiB);
    emergency = true;
    const int before_pressure = identity_reads;
    Texture pressure;
    pressure.gpu = 999 * MiB;
    CHECK(ahead_queue.made(pressure.gpu, pressure.guest_size, pressure.announced_serial, 8000, 0));
    ahead_record_learned(pressure);
    CHECK(identity_reads == before_pressure);
    emergency = false;
}

static void check_present_progress() {
    ahead_loaded = false;
    ahead_dirty = false;
    ahead_drawn = {};
    texture_ahead_frame(5);
    {
        std::unique_lock lock(present_io.mu);
        CHECK(present_io.cv.wait_for(lock, std::chrono::seconds(3), [] { return present_io.reading; }));
    }
    for (unsigned frame = 0; frame < 300; ++frame) texture_ahead_frame(5);
    CHECK(!ahead_loaded && !ahead_drawn.knows(27));
    {
        std::lock_guard lock(present_io.mu);
        present_io.allow_read = true;
        present_io.cv.notify_all();
    }
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    while (!ahead_loaded && std::chrono::steady_clock::now() < deadline) {
        texture_ahead_frame(5);
        std::this_thread::yield();
    }
    CHECK(ahead_loaded && ahead_drawn.knows(27));
    CHECK(ahead_drawn.remember(42));
    ahead_dirty = true;
    texture_ahead_frame(300);  // First active present requests publication.
    {
        std::unique_lock lock(present_io.mu);
        CHECK(present_io.cv.wait_for(lock, std::chrono::seconds(3), [] { return present_io.writing; }));
    }
    for (unsigned frame = 0; frame < 300; ++frame) texture_ahead_frame(300);
    {
        std::lock_guard lock(present_io.mu);
        CHECK(!present_io.wrote);
        present_io.allow_write = true;
        present_io.cv.notify_all();
    }
    texture_ahead_close();
    CHECK(present_io.wrote);
}

int main() {
    check_backed_read();
    check_live_source();
    check_process_pressure();
    check_provisional_upload();
    check_learning_budget();
    check_present_progress();
    check_existing_blocks();
    std::puts("PASS: backed snapshots, pool lifetimes, demand learning bounds, nonblocking game presents, and existing-block allocation");
}
