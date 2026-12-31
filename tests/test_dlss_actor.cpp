// gpu/vk/dlss_actor.h: which slots of a skinned vertex are weights (Longshot #3997), as shaders/dlss_actor.vert reads them and vk_temporal.cpp
// bones_used counts them, and the pairing of a model's copies by place
#include "../gpu/vk/dlss_actor.h"

#include <cstdio>

#define CHECK(name, condition) do { if (!(condition)) { std::fprintf(stderr, "FAIL %s at line %d\n", name, __LINE__); return 1; } } while (0)

namespace da = dlss_actor;

/// The shader's loop, word for word: the slots of each set it reads
static void shader_slots(uint32_t formats, uint32_t sets, uint32_t out[2]) {
    const uint32_t limit = ((formats >> 16) & 15u) != 0u ? (formats >> 16) & 15u : 8u;
    uint32_t taken = 0;
    out[0] = out[1] = 0;
    for (uint32_t s = 0; s < sets; s++) {
        const uint32_t n = (formats & (8u << s)) != 0u ? 1u : (formats & (32u << s)) != 0u ? 2u : (formats & (512u << s)) != 0u ? 3u : 4u;
        for (uint32_t k = 0; k < n && taken < limit; k++, taken++) out[s]++;
    }
}

int main() {
    // seven influences in two RGBA8 sets (Link's arms), three in one (his boots' fur), two and one in one
    CHECK("7 of 8", da::slots_taken(da::with_taken(0, 7), 2, 0) == 4 && da::slots_taken(da::with_taken(0, 7), 2, 1) == 3);
    CHECK("3 of 4", da::slots_taken(da::with_taken(0, 3), 1, 0) == 3);
    CHECK("2 of 8", da::slots_taken(da::with_taken(0, 2), 2, 0) == 2 && da::slots_taken(da::with_taken(0, 2), 2, 1) == 0);
    CHECK("a count past the layout", da::slots_taken(da::with_taken(da::kSingle, 8), 1, 0) == 1);
    // a word that is no count (a float, 0, 9): every slot of the layout
    for (const uint32_t word : {0u, 9u, 0x3f800000u, 0xffffffffu}) {
        CHECK("no count", da::with_taken(da::kByteJoints, word) == da::kByteJoints);
        CHECK("no count, every slot", da::slots_taken(da::with_taken(0, word), 2, 1) == 4);
    }
    // the count's bits are nobody else's
    const uint32_t others = da::kHalfPosition | da::kByteJoints * 3 | da::kSingle * 3 | da::kPair * 3 | da::kNoWeight * 3 | da::kTriple * 3 |
                            da::kNormWeight | da::kRigid;
    CHECK("bits", (others & (da::kTakenMask << da::kTakenShift)) == 0 && (da::with_taken(others, 5) & others) == others);
    // CPU and shader agree on every layout and count
    for (uint32_t a : {0u, da::kSingle, da::kPair, da::kTriple})
        for (uint32_t b : {0u, da::kSingle, da::kPair, da::kTriple})
            for (uint32_t sets = 1; sets <= 2; sets++)
                for (uint32_t count = 0; count <= 9; count++) {
                    const uint32_t formats = da::with_taken(a | b << 1, count);
                    uint32_t want[2];
                    shader_slots(formats, sets, want);
                    for (int s = 0; s < (int)sets; s++) CHECK("shader", da::slots_taken(formats, (int)sets, s) == want[s]);
                }
    // a model drawn with another count is another entry of the bone-count cache; without one it is the model's own
    const uint64_t model = da::key(0x1000, 0x2000, 30, 0, 0, 0);
    CHECK("cache", da::bones_key(model, 0) == model && da::bones_key(model, da::with_taken(0, 7)) != da::bones_key(model, da::with_taken(0, 4)));
    // two copies that swap their draw order keep their own frame before
    const std::vector<da::Placed> now{{{0, 0, 0}, 0}, {{2.3f, 0, 0}, 1}}, then{{{2.3f, 0, 0}, 0}, {{0, 0, 0}, 1}};
    const auto pairs = da::pair_by_place(now, then, 2.0f);
    CHECK("pairs", pairs.size() == 2 && pairs[0] == 1 && pairs[1] == 0);
    std::printf("dlss actor: ok\n");
    return 0;
}
