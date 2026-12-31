// The texture cache's rules that need no GPU: sieve_evict.h, target_overlap.h and texture_tiles.h.
#include "bc_batch.h"
#include "sieve_evict.h"
#include "target_overlap.h"
#include "texture_tiles.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #x); std::exit(1); } } while (0)

struct Tex { std::atomic<uint8_t> visited{0}; uint64_t last = 0; };

static void sieve() {
    Tex t;
    sieve_evict::touch(t.visited, t.last, 5);
    CHECK(!t.visited && t.last == 5);          // its first use says nothing
    sieve_evict::touch(t.visited, t.last, 5);
    CHECK(!t.visited);                         // nor another in the same frame
    sieve_evict::touch(t.visited, t.last, 9);
    CHECK(t.visited == 1 && t.last == 9);
    t.visited = 0;                             // (an eviction left it)
    sieve_evict::touch(t.visited, t.last, 10);
    CHECK(t.visited == 1);

    // Ground used all along and now out of sight, against a cutscene's textures seen in one frame, later
    std::vector<Tex> all(8);
    for (uint64_t f = 1; f <= 100; f++)
        for (int i = 0; i < 4; i++) sieve_evict::touch(all[i].visited, all[i].last, f);
    for (int i = 4; i < 8; i++) sieve_evict::touch(all[i].visited, all[i].last, 120 + i);
    std::vector<Tex*> order;
    for (Tex& x : all) order.push_back(&x);
    std::sort(order.begin(), order.end(), [](const Tex* a, const Tex* b) {
        return sieve_evict::before(a->visited, a->last, b->visited, b->last);
    });
    for (int i = 0; i < 4; i++) CHECK(order[i] == &all[4 + i]);   // the cutscene's first, the oldest of them at the front
    CHECK(!sieve_evict::before(1, 3, 1, 3) && sieve_evict::before(1, 3, 1, 4) && !sieve_evict::before(1, 3, 0, 9));
}

static void overlap() {
    using mkwvk::target_overlap::ShiftedOver;
    const auto covered = [](uint64_t from, uint64_t to, uint64_t written) {
        ShiftedOver o{1000, 1800, 10};
        o.add(from, to, written);
        return o;
    };
    const auto eighth = covered(900, 1100, 11);
    CHECK(eighth.gone(false) && !eighth.gone(true));             // 100 of 800: one layer goes, several stay
    CHECK(!covered(900, 1099, 11).gone(false));
    CHECK(!covered(900, 1699, 11).gone(true) && covered(900, 1700, 11).gone(true));
    CHECK(!covered(900, 1800, 10).gone(false));                  // written before its last use
    CHECK(!covered(1000, 2000, 11).gone(true));                  // the same start is another rule's case
    ShiftedOver two{1000, 1800, 10};                             // the parts are added up, what two share once
    two.add(900, 1400, 11), two.add(1300, 1900, 12);
    CHECK(two.gone(true));
    ShiftedOver apart{1000, 1800, 10};
    apart.add(900, 1300, 11), apart.add(1500, 1900, 11);
    CHECK(apart.gone(false) && !apart.gone(true));
}

static void tiles() {
    std::mt19937 rng(7);
    for (int round = 0; round < 300; round++) {
        const uint64_t pitch = 64 * (1 + rng() % 20);
        const uint32_t height = 8 * (1 + rng() % 40), tile = rng() % 6;
        const size_t block = size_t{1} << tile, rows = height / 8, padded = (rows + block - 1) / block * block;
        std::vector<uint8_t> src(pitch / 64 * padded * 512), dest(pitch * height + 64, 0xcd), want = dest;
        for (uint8_t& b : src) b = (uint8_t)rng();
        for (uint32_t y = 0; y < height; y++)
            for (uint64_t x = 0; x < pitch; x++) {   // the block linear layout, a byte at a time
                const size_t gob = (y / 8) / block * block * (pitch / 64) + (x / 64) * block + (y / 8) % block;
                const size_t in = (x % 64 / 32) * 256 + (y % 8 / 4) * 128 + (x % 32 / 16) * 64 + (y % 4) * 16 + x % 16;
                want[y * pitch + x] = src[gob * 512 + in];
            }
        CHECK(mkwvk::texture_tiles::unswizzle(dest, src, pitch, height, tile));
        CHECK(dest == want);   // (and nothing past the end)
        CHECK(!mkwvk::texture_tiles::unswizzle(dest, std::span<const uint8_t>(src).first(src.size() - 1), pitch, height, tile));
    }
}

/* bc_batch.h: the levels' places in the scratch never overlap, hold the decoder's whole blocks, and their blocks fit the output buffer */
static void batches() {
    using namespace mkwvk::bc_batch;
    constexpr uint32_t dim = 2048;
    std::mt19937 rng(23);
    static const uint32_t blocks[][2] = {{4, 4}, {5, 4}, {5, 5}, {6, 6}, {8, 5}, {8, 8}, {10, 8}, {12, 12}};
    std::vector<uint8_t> used;
    int most = 0, rounds = 0;
    for (int texture = 0; texture < 400; texture++) {
        const uint32_t* b = blocks[rng() % 8];
        const bool whole = rng() % 4 != 0;
        const uint32_t w = whole ? 16u << rng() % 8 : 1 + rng() % dim, h = whole ? 16u << rng() % 8 : 1 + rng() % dim;
        Shelf shelf{dim};
        used.assign(256 * 256, 0);
        uint64_t out = 0;
        int in_round = 0;
        for (uint32_t layer = 0, layers = 1 + rng() % 3; layer < layers; layer++)
            for (uint32_t level = 0; (std::max(w, h) >> level) != 0; level++) {
                const uint32_t iw = std::max(1u, w >> level), ih = std::max(1u, h >> level);
                const uint32_t tw = (iw + b[0] - 1) / b[0], th = (ih + b[1] - 1) / b[1];
                const uint32_t rw = side(iw, tw, b[0], dim), rh = side(ih, th, b[1], dim);
                CHECK(rw % 8 == 0 && rh % 8 == 0 && rw >= std::min(tw * b[0], dim) && rh >= std::min(th * b[1], dim) && rw >= ((iw + 3) & ~3u) && rh >= ((ih + 3) & ~3u));
                uint32_t x = ~0u, y = ~0u;
                if (!shelf.take(rw, rh, &x, &y)) {
                    CHECK(x == ~0u && y == ~0u && in_round);
                    shelf.clear(), used.assign(used.size(), 0), out = 0, in_round = 0, rounds++;
                    CHECK(shelf.take(rw, rh, &x, &y));
                }
                CHECK(x + rw <= dim && y + rh <= dim && x % 8 == 0 && y % 8 == 0);
                CHECK((tw * b[0] <= dim || !x) && (th * b[1] <= dim || !y));   // (what the decoder leaves out is past the image's edge)
                for (uint32_t v = y / 8; v < (y + rh) / 8; v++)
                    for (uint32_t u = x / 8; u < (x + rw) / 8; u++) CHECK(!used[v * 256 + u]++);
                out += (uint64_t)((iw + 3) / 4) * ((ih + 3) / 4) * 16;
                CHECK(out <= (dim / 4) * (dim / 4) * 16);
                most = std::max(most, ++in_round);
            }
    }
    CHECK(most > 10 && rounds > 10);
}

/* host_shaders/astc_decoder.comp: the weights' table (Longshot #2909) gives what its arithmetic does, whatever the bits */
#ifdef WEIGHT_SHADER
namespace weights {
using uint = uint32_t;
#include WEIGHT_SHADER
}
static void weight_table() {
    int n = 0;
    for (uint32_t encoding = 0; encoding < 3; encoding++)
        for (uint32_t bits = 0; bits <= 8; bits++)
            for (uint32_t value = 0; value < (1u << bits); value++)
                for (uint32_t d = 0; d < (encoding == weights::JUST_BITS ? 1u : encoding == weights::QUINT ? 5u : 3u); d++, n++)
                    CHECK(weights::UnquantizeTexelWeight(encoding, bits, value, d) == weights::UnquantizeTexelWeightArith(encoding, bits, value, d));
    CHECK(n > 143);
}
#else
static void weight_table() {}
#endif

/* shaders/block_linear_unswizzle_bc.comp, its text as C++ (test_texture_rules.py), over a level's strips: the blocks in rows, as the
   level's storage has them by texture_tiles::unswizzle */
#ifdef BC_SHADER
namespace shader {
using uint = uint32_t;
struct uvec2 { uint x, y; };
struct uvec3 { uint x, y, z; };
static uvec3 gl_GlobalInvocationID;
#include BC_SHADER
}
static void bc_strips() {
    using namespace mkwvk::texture_tiles;
    static_assert(sizeof(BcStrip) == sizeof(shader::pc));
    std::mt19937 rng(17);
    int parts = 0, together = 0;
    for (int round = 0; round < 300; round++) {
        const uint32_t bytes = rng() & 1 ? 8 : 16, tile = rng() % 6, width = 1 + rng() % 150, rows = 1 + rng() % 130, layers = 1 + rng() % 4;
        const uint32_t pitch = (width * bytes + 63) / 64 * 64, gobs = (rows + 7) / 8, high = 1u << tile;
        const uint32_t size = pitch * 8 * ((gobs + high - 1) / high * high), stride = size + (rng() % 3) * 4096;
        std::vector<uint8_t> src((size_t)stride * layers);
        for (auto& b : src) b = (uint8_t)rng();
        const uint64_t row = (uint64_t)width * bytes, room = std::max<uint64_t>(row, row * (1 + rng() % (2 * rows * layers)) & ~15ull);
        std::vector<uint8_t> got(row * rows * layers), seen((size_t)rows * layers), out;
        uint32_t strips = 0;
        CHECK(mkwvk::texture_tiles::bc_strips(BcLevel{width, rows, layers, bytes, stride, tile}, room, [&](const BcStrip& s) {
            CHECK(row * s.rows * s.layers <= room && s.first_row + s.rows <= rows && s.first_layer + s.layers <= layers && (s.layers == 1 || s.rows == rows));
            out.assign(row * s.rows * s.layers, 0);
            std::memcpy(&shader::pc, &s, sizeof s);
            shader::in64 = (const shader::uvec2*)src.data(), shader::out64 = (shader::uvec2*)out.data();
            for (uint32_t z = 0; z < s.layers; z++)
                for (uint32_t y = 0; y < (s.rows + 15) / 16 * 16; y++)
                    for (uint32_t x = 0; x < (s.width + 15) / 16 * 16; x++) shader::gl_GlobalInvocationID = {x, y, z}, shader::main_();
            for (uint32_t z = 0; z < s.layers; z++)
                for (uint32_t y = 0; y < s.rows; y++) {
                    std::memcpy(&got[((s.first_layer + z) * (uint64_t)rows + s.first_row + y) * row], &out[(z * (uint64_t)s.rows + y) * row], row);
                    seen[(s.first_layer + z) * (size_t)rows + s.first_row + y]++;
                }
            strips++, parts += s.rows < rows, together += s.layers > 1;
        }));
        CHECK(strips && std::all_of(seen.begin(), seen.end(), [](uint8_t n) { return n == 1; }));
        std::vector<uint8_t> want((size_t)pitch * gobs * 8);
        for (uint32_t z = 0; z < layers; z++) {
            CHECK(unswizzle(want, std::span<const uint8_t>(src).subspan((size_t)z * stride, size), pitch, gobs * 8, tile));
            for (uint32_t y = 0; y < rows; y++) CHECK(!std::memcmp(&got[(z * (uint64_t)rows + y) * row], &want[(size_t)y * pitch], row));
        }
        CHECK(!mkwvk::texture_tiles::bc_strips(BcLevel{width, rows, layers, bytes, stride, tile}, row - 1, [&](const BcStrip&) { CHECK(false); }));
    }
    CHECK(parts > 50 && together > 50);
}
#else
static void bc_strips() {}
#endif

int main() {
    sieve();
    overlap();
    tiles();
    bc_strips();
    batches();
    weight_table();
    std::puts("PASS: the order textures go in, targets drawn over, tiles, block-compressed strips, levels in the scratch, ASTC weights");
}
