#include "../gpu/vk/texture_ahead.h"
#include "../gpu/vk/gpu_write_history.h"

#include <array>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <string_view>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

using namespace mkwvk::texture_ahead;

static void check_identity() {
    std::array<uint8_t, 4096> source{};
    source[73] = 0x31;
    const Shape shape{0x4b, 256, 256, 1, 9, 1, 2, 1, 0, 0, 4096, 4096};
    const uint64_t learned = identity(shape, 0x103000, source.data());
    auto copy = source;
    CHECK(learned != 0 && learned == identity(shape, 0x103000, copy.data()));
    CHECK(learned != identity(shape, 0x105000, copy.data()));
    ++copy[117];
    CHECK(learned != identity(shape, 0x103000, copy.data()));
    auto changed = shape;
    changed.tile_h = 3;
    CHECK(learned != identity(changed, 0x103000, source.data()));
    CHECK(identity(shape, 0x103000, nullptr) == 0);
    copy.fill(0);
    CHECK(identity(shape, 0x103000, copy.data()) == 0);
}

static void check_live_announcements() {
    Queue<int> queue;
    CHECK(queue.made(0x1000, 64, 21, 100, 1));
    CHECK(queue.made(0x1000, 64, 22, 200, 2));
    queue.gone(0x1000, 21);
    Queue<int>::Entry entry{};
    CHECK(!queue.take(1199, &entry));
    CHECK(!queue.take(1200, &entry, 63) && queue.waiting() == 1);
    CHECK(queue.take(1200, &entry) && entry.item == 2 && entry.serial == 22);
    CHECK(queue.learn(0x1000, 21, 1200) == false);
    CHECK(queue.learn(0x1000, 22, 90200));
    CHECK(!queue.learn(0x1000, 22, 90200));

    CHECK(queue.made(0x2000, 64, 23, 1000, 3));
    CHECK(!queue.take(121001, &entry));
    CHECK(!queue.learn(0x2000, 23, 91001));
    CHECK(queue.made(0x3000, 64, 24, 200000, 4));
    queue.gone_range(0x3020, 1);
    CHECK(!queue.take(201000, &entry));
    CHECK(!queue.learn(0x3000, 24, 201000));

    for (uint64_t i = 1; i <= 1024; ++i) CHECK(queue.made(i * 4096, 64, i, 300000, 5));
    CHECK(!queue.made(1025 * 4096, 64, 1025, 300000, 6));
    CHECK(queue.waiting() == 1024);
    queue.gone(4096, 1);
    CHECK(queue.made(1025 * 4096, 64, 1025, 300000, 6));
    CHECK(queue.waiting() == 1024);
}

static void check_admission() {
    constexpr uint64_t MiB = 1ull << 20;
    CHECK(allowance_ns(199, 2000000) == 2000000);
    CHECK(allowance_ns(200, 2000000) == 0 && allowance_ns(-1, 2000000) == 0);
    CHECK(allowance_ns(5, 0) == 0);
    CHECK(room(100 * MiB, 168 * MiB, 64 * MiB, 4 * MiB));
    CHECK(!room(100 * MiB, 168 * MiB - 1, 64 * MiB, 4 * MiB));
    CHECK(!room(0, 0, 64 * MiB, 0));
    CHECK(!room(UINT64_MAX, 168 * MiB, 64 * MiB, 1));
    Frame budget;
    budget.reset(5, 2000000, 4 * MiB);
    CHECK(!budget.can_run(0, true));
    CHECK(budget.can_run(0, false));
    CHECK(budget.charge_upload(3 * MiB) && !budget.charge_upload(MiB + 1) && budget.charge_upload(MiB));
    CHECK(!budget.can_run(0, false));
    budget.reset(5, 2000000, 4 * MiB);
    budget.spend(1250000);
    CHECK(budget.can_run(749999, false) && !budget.can_run(750000, false));
    budget.reset(5, 2000000, 4 * MiB);
    CHECK(budget.charge_read(3 * MiB, false));  // An unknown candidate already used this read allowance.
    CHECK(!budget.charge_read(MiB + 1, false));
    CHECK(budget.charge_learning(MiB, false));
    CHECK(!budget.can_run(0, false));
    CHECK(budget.can_upload(0, false) && budget.charge_upload(3 * MiB));
    budget.reset(300, 2000000, 4 * MiB);
    CHECK(!budget.charge_learning(MiB, true));
    CHECK(!budget.charge_learning(MiB + 1, false));
    CHECK(budget.charge_learning(1, false));
    budget.spent_learning(250000);
    CHECK(!budget.charge_learning(1, false));
}

static void check_gpu_written_ranges() {
    mkwvk::GpuWriteHistory history;
    history.watch(21, 0x1000, 0x2000);
    CHECK(!history.drawn_overlap(0x1fff, 0x3000));
    history.drew(21, 0x1000, 0x2000, 1);
    CHECK(history.drawn_overlap(0x1fff, 0x3000));
    CHECK(history.drawn_overlap(0x0800, 0x1001));
    CHECK(!history.drawn_overlap(0x2000, 0x3000));
    history.forget(21, 0x1000, 0x2000);
    CHECK(!history.drawn_overlap(0x1fff, 0x3000));
}

static void check_persistence(const std::filesystem::path& dir) {
    const std::string path = (dir / "drawn.bin").string();
    Learned list;
    CHECK(!list.load(path.c_str()) && !list.knows(0x1234));
    CHECK(list.remember(0x1234) && !list.remember(0x1234) && !list.remember(0));
    CHECK(list.save(path.c_str()));

    Learned reopened;
    CHECK(reopened.load(path.c_str()) && reopened.knows(0x1234));
    CHECK(reopened.remember(0xfedc) && reopened.save(path.c_str()));
    CHECK(list.load(path.c_str()) && list.knows(0xfedc));
    std::filesystem::create_directory(path + ".tmp");
    CHECK(list.remember(0xdead) && !list.save(path.c_str()));
    CHECK(reopened.load(path.c_str()) && reopened.knows(0xfedc) && !reopened.knows(0xdead));
    std::filesystem::remove(path + ".tmp");

    // Valid magic and version with invalid bounds, partial body, trailing data, or a zero entry.
    for (const auto& fixture : std::array<std::array<uint64_t, 3>, 4>{{
             {{16385, 0, 0}}, {{2, 5, 0}}, {{0, 5, 0}}, {{1, 0, 0}},
         }}) {
        std::FILE* file = std::fopen(path.c_str(), "wb");
        CHECK(file);
        const uint32_t header[2] = {kDrawnMagic, kDrawnVersion};
        CHECK(std::fwrite(header, sizeof header, 1, file) == 1);
        CHECK(std::fwrite(fixture.data(), sizeof(uint64_t), 2, file) == 2);
        CHECK(std::fclose(file) == 0);
        CHECK(!reopened.load(path.c_str()) && reopened.knows(0xfedc) && !reopened.knows(5));
    }

    Learned bounded;
    for (uint64_t i = 1; i <= 16384; ++i) CHECK(bounded.remember(i));
    CHECK(bounded.size() == 16384 && !bounded.remember(16384));
    // (full: the eighth learned first goes, the rest stays, in order)
    CHECK(bounded.remember(16385) && bounded.size() == 16384 - 2048 + 1);
    CHECK(!bounded.knows(1) && !bounded.knows(2048) && bounded.knows(2049) && bounded.knows(16384) && bounded.knows(16385));
    CHECK(bounded.snapshot().size() == bounded.size() && bounded.snapshot().front() == 2049 && bounded.snapshot().back() == 16385);
}

static struct IoGate {
    std::mutex mu;
    std::condition_variable cv;
    bool reading = false, release_read = false, release_write = false;
    unsigned writes = 0, cleanups = 0;
    std::vector<uint64_t> last_written;
} io_gate;

static bool gated_read(Learned& learned) {
    std::unique_lock lock(io_gate.mu);
    io_gate.reading = true;
    io_gate.cv.notify_all();
    io_gate.cv.wait(lock, [] { return io_gate.release_read; });
    return learned.remember(17);
}

static bool gated_write(std::span<const uint64_t> keys) {
    std::unique_lock lock(io_gate.mu);
    ++io_gate.writes;
    io_gate.cv.notify_all();
    io_gate.cv.wait(lock, [] { return io_gate.release_write; });
    io_gate.last_written.assign(keys.begin(), keys.end());
    return io_gate.writes > 1;
}

static void gated_cleanup() {
    std::lock_guard lock(io_gate.mu);
    ++io_gate.cleanups;
}

static void wait_for_gate(auto predicate) {
    std::unique_lock lock(io_gate.mu);
    CHECK(io_gate.cv.wait_for(lock, std::chrono::seconds(3), predicate));
}

static void check_nonblocking_persistence() {
    CacheIo io;
    Learned loaded;
    bool from_disk = false;
    CHECK(io.start(gated_read, gated_write, gated_cleanup));
    wait_for_gate([] { return io_gate.reading; });
    Frame present;
    for (unsigned i = 0; i < 300; ++i) {
        present.reset(300, 2000000, 4ull << 20);
        CHECK(!io.poll_load(loaded, from_disk));
        CHECK(!io.publish(loaded.snapshot()));
        CHECK(!present.can_run(0, false));
    }
    {
        std::lock_guard lock(io_gate.mu);
        io_gate.release_read = true;
        io_gate.cv.notify_all();
    }
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    while (!io.poll_load(loaded, from_disk) && std::chrono::steady_clock::now() < deadline) std::this_thread::yield();
    CHECK(from_disk && loaded.knows(17));
    CHECK(io.publish(loaded.snapshot()));
    wait_for_gate([] { return io_gate.writes == 1; });
    CHECK(loaded.remember(91));
    for (unsigned i = 0; i < 300; ++i) {
        present.reset(300, 2000000, 4ull << 20);
        CHECK(io.poll_save() == CacheIo::SaveResult::None);
        CHECK(!io.publish(loaded.snapshot()));
        CHECK(!present.can_run(0, false));
    }
    {
        std::lock_guard lock(io_gate.mu);
        io_gate.release_write = true;
        io_gate.cv.notify_all();
    }
    const auto result_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    auto result = io.poll_save();
    while (result == CacheIo::SaveResult::None && std::chrono::steady_clock::now() < result_deadline) {
        std::this_thread::yield();
        result = io.poll_save();
    }
    CHECK(result == CacheIo::SaveResult::Failed);
    {
        std::lock_guard lock(io_gate.mu);
        CHECK(io_gate.last_written == std::vector<uint64_t>{17});
    }
    CHECK(io.publish(loaded.snapshot()));
    io.close();
    CHECK(io.poll_save() == CacheIo::SaveResult::Saved);
    CHECK(io_gate.writes == 2 && io_gate.cleanups == 1 && io_gate.last_written.size() == 2 && io_gate.last_written[1] == 91);
    CHECK(!io.start(gated_read, gated_write) && !io.publish(loaded.snapshot()));
}

int main(int argc, char** argv) {
    CHECK(argc >= 2 && argc <= 3);
    const std::string restart = (std::filesystem::path(argv[1]) / "restart.bin").string();
    if (argc == 3) {
        CHECK(std::string_view(argv[2]) == "--restart");
        Learned fresh;
        CHECK(fresh.load(restart.c_str()) && fresh.knows(0xbeef) && !fresh.knows(0xface));
        std::puts("PASS: learned identities survive an independent process restart");
        return 0;
    }
    check_identity();
    check_live_announcements();
    check_admission();
    check_gpu_written_ranges();
    check_persistence(argv[1]);
    check_nonblocking_persistence();
    Learned retained;
    CHECK(retained.remember(0xbeef) && retained.save(restart.c_str()));
    std::puts("PASS: texture-ahead content, live serials, frame budgets, and atomic persistence");
}
