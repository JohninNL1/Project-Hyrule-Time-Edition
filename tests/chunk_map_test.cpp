// gpu/vk/chunk_map.h beside std::map, and gpu/vk/gpu_write_history.h over it beside a plain array of cells (tests/test_chunk_map.py)
#include <cstdio>
#include <cstdlib>
#include <map>
#include <random>
#include <vector>

#include "chunk_map.h"
#include "gpu_write_history.h"
#include "tex_memo.h"

using namespace mkwvk;
#define CHECK(x) ((x) ? void() : (std::printf("%s:%d: %s\n", __FILE__, __LINE__, #x), std::exit(1)))

template <uint32_t Cap>
void same(const ChunkMap<uint64_t, uint64_t, Cap>& a, const std::map<uint64_t, uint64_t>& b) {
    CHECK(a.size() == b.size() && a.empty() == b.empty());
    auto it = a.begin();
    for (const auto& [k, v] : b) {
        CHECK(it != a.end() && it->first == k && it->second == v);
        ++it;
    }
    CHECK(it == a.end());
    if (b.empty()) return;
    CHECK(a.last_key() == b.rbegin()->first);
    for (auto r = b.rbegin(); r != b.rend(); ++r) {
        --it;
        CHECK(it->first == r->first);
    }
    CHECK(it == a.begin());
}

template <uint32_t Cap>
void beside_map(uint32_t seed) {
    std::mt19937_64 rng(seed);
    ChunkMap<uint64_t, uint64_t, Cap> a;
    std::map<uint64_t, uint64_t> b;
    const uint64_t span = 3000;
    for (int step = 0; step < 60000; step++) {
        const uint64_t k = rng() % span, v = rng();
        const bool growing = step / 10000 % 2 == 0;
        switch (rng() % (growing ? 8 : 5)) {
        case 0: {   // an erase by its key
            CHECK(a.erase(k) == b.erase(k));
            break;
        }
        case 1: {   // a run erased through the iterators
            auto x = a.lower_bound(k);
            auto y = b.lower_bound(k);
            for (int n = (int)(rng() % 6); n > 0 && y != b.end(); n--) {
                CHECK(x != a.end() && x->first == y->first);
                x = a.erase(x), y = b.erase(y);
            }
            CHECK((x == a.end()) == (y == b.end()));
            if (y != b.end()) CHECK(x->first == y->first);
            break;
        }
        case 2: {   // looks
            const auto x = a.lower_bound(k), x2 = a.upper_bound(k), f = a.find(k);
            const auto y = b.lower_bound(k), y2 = b.upper_bound(k);
            CHECK((x == a.end()) == (y == b.end()) && (y == b.end() || x->first == y->first));
            CHECK((x2 == a.end()) == (y2 == b.end()) && (y2 == b.end() || x2->first == y2->first));
            CHECK((f == a.end()) == !b.count(k));
            break;
        }
        case 3:
            a.set(k, v), b[k] = v;
            break;
        default: {
            const auto [x, made] = a.try_emplace(k, v);
            CHECK(made == b.try_emplace(k, v).second && x->first == k && x->second == b[k]);
        }
        }
        if (step % 97 == 0) same(a, b);
    }
    same(a, b);
    while (!b.empty()) a.erase(a.begin()), b.erase(b.begin());
    same(a, b);
}

/// Buffer writes over 4,096 cells, completed in order: the newest finished write of any range is the cells' largest
void history(uint32_t seed, uint64_t longest) {
    std::mt19937_64 rng(seed);
    constexpr uint64_t cells = 4096;
    GpuWriteHistory h;
    struct Write { uint64_t lo, hi, value; };
    std::vector<Write> waiting;
    std::vector<uint64_t> cell(cells, 0);
    uint64_t value = 1;
    for (int step = 0; step < 40000; step++) {
        const uint64_t lo = rng() % cells, hi = std::min(cells, lo + 1 + rng() % longest);
        h.record(lo, hi, value);
        waiting.push_back({lo, hi, value});
        if (rng() % 8 == 0) value++;
        if (rng() % 32 == 0) {
            const uint64_t done = value - std::min<uint64_t>(value, rng() % 4);
            h.complete(done);
            std::vector<Write> later;
            for (const Write& w : waiting) {
                if (w.value > done) { later.push_back(w); continue; }
                for (uint64_t c = w.lo; c < w.hi; c++) cell[c] = std::max(cell[c], w.value);
            }
            waiting.swap(later);
            if (value <= done) value = done + 1;
        }
        const uint64_t from = rng() % cells, to = std::min(cells, from + 1 + rng() % 64);
        uint64_t want = 0;
        for (uint64_t c = from; c < to; c++) want = std::max(want, cell[c]);
        CHECK(h.newest(from, to) == want);
    }
}

/// (Longshot #3679) 128 finished spans, then writes that cut the first span of a chunk
void cut_first_span() {
    GpuWriteHistory h;
    for (uint64_t i = 0; i < 300; i++) h.record(i * 100, i * 100 + 50, 1 + i % 2);
    h.complete(2);
    for (uint64_t i = 1; i < 300; i++) {
        h.record(i * 100 - 20, i * 100 + 10, 2 + i);
        h.complete(2 + i);
        CHECK(h.newest(i * 100, i * 100 + 5) == 2 + i);
        CHECK(h.newest(i * 100 + 10, i * 100 + 12) == 1 + i % 2);
        CHECK(h.newest(i * 100 + 50, i * 100 + 60) == 0);
    }
}

void drawn_images() {
    GpuWriteHistory h;
    for (uint32_t id = 1; id <= 500; id++) h.watch(id, id * 0x1000, id * 0x1000 + 0x1000);
    for (uint32_t id = 1; id <= 500; id++) h.drew(id, id * 0x1000, id * 0x1000 + 0x1000, 5);
    CHECK(h.drawn_overlap(0x1000, 0x1001) && !h.drawn_overlap(0, 0x1000));
    h.record(0x2000, 0x3000, 6);         // (the whole of 2)
    h.record(0x3000, 0x3800, 6);         // (half of 3)
    CHECK(h.newest(0x2000, 0x3000, 2) == 0);
    h.complete(6);
    CHECK(h.newest(0x2000, 0x3000, 2) == 6 && h.newest(0x3000, 0x4000, 3) == 0 && h.newest(0x4000, 0x5000, 4) == 0);
    h.forget(2, 0x2000, 0x3000);
    CHECK(h.newest(0x2000, 0x3000, 2) == 0 && !h.drawn_overlap(0x2000, 0x3000) && h.drawn_overlap(0x3000, 0x3001));
}

void memo() {
    auto m = std::make_unique<TexMemo>();
    std::mt19937 rng(5);
    std::map<std::pair<uint32_t, uint8_t>, uint32_t> last;
    int hits = 0;
    for (uint32_t i = 1; i < 200000; i++) {
        const uint32_t handle = 1 + (rng() % 900) * 0x101;
        const uint8_t key = TexMemo::key_of((VkImageViewType)(rng() % 7), rng() & 1, rng() & 1);
        CHECK(key != 0);
        const auto found = last.find({handle, key});
        if (const TexMemo::Entry* e = m->at(handle, key)) {
            CHECK(found != last.end() && e->slot_version == found->second && e->handle == handle && e->key == key);
            hits++;
        }
        if (rng() % 3) continue;
        TexMemo::Entry& e = m->take(handle, key);
        e.slot_version = i;
        last[{handle, key}] = i;
        CHECK(m->at(handle, key) == &e);
    }
    CHECK(hits > 1000);
    CHECK(!m->at(0, TexMemo::key_of(VK_IMAGE_VIEW_TYPE_2D, false, false)));
}

int main() {
    for (uint32_t seed = 1; seed <= 4; seed++) beside_map<4>(seed), beside_map<7>(seed), beside_map<128>(seed);
    history(1, 8), history(2, 64), history(3, 900);
    cut_first_span();
    drawn_images();
    memo();
    std::puts("ok");
}
