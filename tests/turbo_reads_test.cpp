// tests/test_turbo_reads.py: which reads of GPU results may go at their writer's part, whose late pages are left to their reads, and how
// many of a light table's elements are the game's when the table does not lie on a storage binding's alignment.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <mutex>
#include <optional>
#include <vector>

#include "readback_early.h"
#include "storage_binding.h"

static int failed = 0;
#define CHECK(c) do { if (!(c)) std::printf("line %d: %s\n", __LINE__, #c), failed = 1; } while (0)

struct Descriptor { uint32_t cbuf_index = 0, cbuf_offset = 0; };
struct Program {
    std::vector<uint32_t> code{1};
    const uint32_t* data() const { return code.data(); }
    size_t size() const { return code.size(); }
};
struct Info {
    std::vector<Program> handle_programs{1};
    std::vector<Descriptor> storage_buffers_descriptors{1};
};
struct Stage { Info info; };
struct NvnState {};
static uint64_t t_base, t_size, t_align;   // (the table's address and size, the device's alignment)
static uint32_t t_header[3], t_word, t_record, t_clamp;
static uint64_t storage_binding_align() { return t_align; }
static uint32_t bank_word(const NvnState&, const Stage&, uint32_t, uint32_t offset) {
    return offset == 0 ? (uint32_t)t_base : offset == 4 ? (uint32_t)(t_base >> 32) : offset == 8 ? (uint32_t)t_size : 0u;
}
static bool ub_read(uint64_t at, void* to, size_t n) {
    if (at != t_base || n != sizeof t_header) return false;
    std::memcpy(to, t_header, n);
    return true;
}
static void logf(const char*, ...) {}
namespace handle_eval {
// (element k's handle: word t_word of record k, counted from the address rounded down to the alignment, as the translation counts)
template <class C, class R>
bool eval(const uint32_t*, size_t, C&&, R&& read, uint32_t k, uint32_t& off) {
    const uint32_t rest = (uint32_t)(t_base & (t_align - 1));
    off = read(0u, rest + 16 + std::min(k, t_clamp) * t_record + t_word);
    return true;
}
}
using mkwvk::storage_binding_start;
#include "light_table_cut.h"

static uint32_t live(uint64_t base, uint64_t align, uint32_t n, uint32_t word = 0, uint32_t clamp = ~0u) {
    t_base = base, t_align = align, t_record = 96, t_word = word, t_clamp = clamp;
    const uint32_t cap = 1024;
    t_size = 16 + (uint64_t)cap * t_record + 48;
    t_header[0] = n, t_header[1] = 0, t_header[2] = cap;
    static NvnState s;
    static Stage st;
    return handle_table_live_count(s, st, 0, 64, base);
}

int main() {
    using namespace readback_early;
    Facts f;
    CHECK(choose(f) == ON_DEFAULT);
    f.render_thread = true;
    CHECK(choose(f) == OFF_RENDER_THREAD);   // (as before: any render thread but the switch's)
    f.env = "1";
    CHECK(choose(f) == OFF_RENDER_THREAD);
    f.env = nullptr, f.turbo = true;
    CHECK(choose(f) == ON_DEFAULT);
    f.env = "0";
    CHECK(choose(f) == OFF_SWITCH);
    f.env = nullptr, f.parallel = "2";
    CHECK(choose(f) == OFF_PARALLEL);
    f.parallel = nullptr, f.mirrors = true;
    CHECK(choose(f) == OFF_MIRRORS);
    CHECK(defer(nullptr, false, nullptr, true) && !defer(nullptr, false, nullptr, false));   // (without the switch: as the early reads)
    CHECK(defer(nullptr, false, nullptr, false, true));
    CHECK(!defer("0", false, nullptr, true, true) && !defer(nullptr, true, nullptr, true, true) && !defer(nullptr, false, "3", true, true));

    for (const uint64_t align : {16ull, 64ull, 256ull})
        for (uint64_t at = 0; at < 256; at += 16)
            for (const uint32_t word : {0u, 4u, 92u}) {
                CHECK(live(0x53b77a000ull + at, align, 7, word) == 7);
                CHECK(live(0x53b77a000ull + at, align, 0, word) == 0);
                CHECK(live(0x53b77a000ull + at, align, 900, word) == 64);        // (more lights than elements: every element)
                CHECK(live(0x53b77a000ull + at, align, 1025, word) == 64);       // (not a count: past the capacity)
                CHECK(live(0x53b77a000ull + at, align, 7, word, 39) == 64);      // (an index held at 39: not a table of its own)
                CHECK(live(0x53b77a000ull + at, align, 7, word + 96) == 64);     // (the handle is not in record 0)
            }
    CHECK(live(0x53b77a008ull, 256, 7) == 64);   // (an address off 16)
    std::puts(failed ? "FAIL" : "PASS: reads under RX_VK_TURBO, and a light table's count at any alignment");
    return failed;
}
