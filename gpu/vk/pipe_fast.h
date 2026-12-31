// The draw's pipeline entry by what the draw reads, without the key's hash (Longshot #2991; the table's size after Longshot Oberon).
// graphics_pipeline (vk_draw.cpp) kept the last two pipelines' inputs, copied 300 bytes to compare them, and hashed a key of up to 40
// words for every other draw. Here each thread keeps a table of 2,048 entries found by the program object and the few words that tell a
// scene's pipelines apart; an entry is compared in place, and only by what is baked into a pipeline: what the device sets as dynamic
// state (the blend state on this console) and the attributes the vertex stage does not load are not looked at, as pipeline_key()
// (draw_key.h) does not mix them. A miss takes the old path, whose entry is stored here. RX_VK_PIPE_FAST: 1 on (the default), 0 the old
// path alone, 2 both, compared, with a line in the log for a difference. tests/test_draw_fast.py
#pragma once

#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace mkwvk::pipe_fast {

inline constexpr uint32_t kSets = 1024, kWays = 2;
inline constexpr uint32_t kStageVertex = 0x1, kStageFragment = 0x10;   // (VkShaderStageFlagBits; checked in vk_draw.cpp)

/// The states the device sets dynamically (dev.eds3_*): not baked into a pipeline
enum : uint8_t { kDynBlend = 1, kDynPolygon = 2, kDynClamp = 4, kDynA2c = 8 };
inline uint8_t dynamic_mask(bool blend, bool polygon, bool clamp, bool a2c) {
    return (uint8_t)((blend ? kDynBlend : 0) | (polygon ? kDynPolygon : 0) | (clamp ? kDynClamp : 0) | (a2c ? kDynA2c : 0));
}

/// What of a program decides which state is baked: the generic attributes its vertex stage loads, the channels its fragment stage writes
struct Masks {
    uint32_t written = 0;   // (4 bits a target)
    uint16_t loads = 0;
};
/// all_components: RX_VK_ALL_COMPONENTS (target_write_mask)
template <class Program>
Masks program_masks(const Program& p, bool all_components) {
    Masks m;
    const auto* vs = p.stages.empty() ? nullptr : &p.stages[0];
    for (const auto& st : p.stages)
        if ((uint32_t)st.vk_stage == kStageVertex) {
            vs = &st;
            break;
        }
    if (vs && !p.mesh && !p.fallback)
        for (int i = 0; i < 16; i++)
            if (vs->info.loads.Generic((size_t)i)) m.loads |= (uint16_t)(1u << i);
    for (const auto& st : p.stages) {
        if ((uint32_t)st.vk_stage != kStageFragment) continue;
        m.written = 0;   // (the last one, as target_write_mask finds it)
        for (int i = 0; i < 8; i++)
            if (st.info.stores_frag_color[(size_t)i]) {
                const uint32_t w = (uint32_t)st.info.frag_color_components[(size_t)i] & 15u;
                m.written |= (w && !all_components ? w : 15u) << (4 * i);
            }
    }
    return m;
}

/// The draw's words that are compared before anything else, read out once
struct Draw {
    uint64_t program = 0, key = 0, variant = 0;   // (the object's address; Program::key, Program::variant)
    uint32_t samples = 0, depth_format = 0, blend_en = 0, poly = 0;
    uint8_t topo = 0, n = 0, dyn = 0, vertex_input = 0, clamp = 0, a2c = 0;

    Draw() = default;
    template <class Program, class State, class Targets>
    Draw(const Program& p, const State& s, const Targets& at, int topo_class, uint8_t dyn_mask)
        : program((uint64_t)(uintptr_t)&p), key(p.key), variant(p.variant), samples((uint32_t)at.samples),
          depth_format((uint32_t)at.depth_format), blend_en(dyn_mask & kDynBlend ? 0 : (uint32_t)s.color.blend_en),
          poly(dyn_mask & kDynPolygon ? 0 : (uint32_t)s.poly.mode), topo((uint8_t)topo_class), n((uint8_t)at.n), dyn(dyn_mask),
          vertex_input(!p.mesh && !p.fallback), clamp(!(dyn_mask & kDynClamp) && s.depth_clamp),
          a2c(dyn_mask & kDynA2c ? 0 : (uint8_t)s.ms.a2c) {}

    bool operator==(const Draw&) const = default;
    uint32_t set(uint32_t color0) const {
        uint64_t h = (program >> 4) ^ key ^ variant * 0x9e3779b97f4a7c15ull;
        h ^= (uint64_t)topo << 56 ^ (uint64_t)n << 48 ^ (uint64_t)dyn << 40 ^ (uint64_t)samples << 16 ^ depth_format;
        h ^= (uint64_t)color0 * 0xbf58476d1ce4e5b9ull ^ (uint64_t)blend_en * 0x94d049bb133111ebull ^ (uint64_t)poly << 12 ^
             (uint64_t)clamp << 19 ^ (uint64_t)a2c << 24;
        h = (h ^ h >> 30) * 0xbf58476d1ce4e5b9ull;
        return (uint32_t)(h >> 32) & (kSets - 1);
    }
};

template <class Pipe>
struct Table {
    struct Entry {
        Pipe* pipe = nullptr;   // (null: empty)
        Draw draw;
        Masks masks;
        uint16_t enabled = 0;     // (of the attributes loaded, those under nvattr)
        uint32_t write_masks = 0;
        uint32_t color_format[8]{}, vattr[16]{}, divisor[16]{};
        uint64_t blend[8]{};
    };
    Entry entries[kSets][kWays];
    uint8_t recent[kSets]{};   // (the way last found or stored: the other is replaced)
    uint64_t hits = 0, misses = 0, checks = 0, differences = 0;

    void clear() {
        for (auto& set : entries)
            for (Entry& e : set) e.pipe = nullptr;
    }

    static uint16_t enabled_of(int nvattr, uint16_t loads) {
        return (uint16_t)(loads & (nvattr <= 0 ? 0u : nvattr >= 16 ? 0xffffu : (1u << nvattr) - 1u));
    }
    static uint32_t targets_mask(uint32_t n) { return n >= 8 ? ~0u : (1u << 4 * n) - 1u; }

    template <class State, class Targets>
    static bool same(const Entry& e, const Draw& d, const State& s, const Targets& at) {
        if (!e.pipe || !(e.draw == d)) return false;
        for (uint32_t i = 0; i < d.n; i++)
            if ((uint32_t)at.color_format[i] != e.color_format[i]) return false;
        if (d.vertex_input) {
            if (enabled_of(s.nvattr, e.masks.loads) != e.enabled) return false;
            for (uint32_t m = e.masks.loads; m; m &= m - 1)
                if (const int i = std::countr_zero(m); (uint32_t)s.vattr[i] != e.vattr[i]) return false;
            for (int i = 0; i < 16; i++)
                if ((uint32_t)s.vstream[i].divisor != e.divisor[i]) return false;
        }
        if (!(d.dyn & kDynBlend)) {
            if ((s.chmask.mask & e.masks.written & targets_mask(d.n)) != e.write_masks) return false;
            for (uint32_t m = d.blend_en & ((1u << d.n) - 1u); m; m &= m - 1) {
                const int i = std::countr_zero(m);
                if (std::memcmp(&s.blend[i], &e.blend[i], 8) != 0) return false;
            }
        }
        return true;
    }

    /// The draw's pipeline entry, or null: not here
    template <class State, class Targets>
    Pipe* find(const Draw& d, const State& s, const Targets& at) {
        const uint32_t set = d.set(d.n ? (uint32_t)at.color_format[0] : 0u);
        for (uint32_t k = 0, way = recent[set]; k < kWays; k++, way ^= 1)
            if (same(entries[set][way], d, s, at)) {
                recent[set] = (uint8_t)way;
                hits++;
                return entries[set][way].pipe;
            }
        misses++;
        return nullptr;
    }
    /// After a miss: the entry the old path found
    template <class State, class Targets>
    void store(const Draw& d, const Masks& masks, const State& s, const Targets& at, Pipe* pipe) {
        const uint32_t set = d.set(d.n ? (uint32_t)at.color_format[0] : 0u);
        const uint32_t way = entries[set][recent[set]].pipe ? recent[set] ^ 1u : recent[set];
        Entry& e = entries[set][way];
        e.pipe = pipe, e.draw = d, e.masks = masks;
        for (uint32_t i = 0; i < d.n; i++) e.color_format[i] = (uint32_t)at.color_format[i];
        e.enabled = enabled_of(s.nvattr, masks.loads);
        for (int i = 0; i < 16; i++) e.vattr[i] = (uint32_t)s.vattr[i], e.divisor[i] = (uint32_t)s.vstream[i].divisor;
        e.write_masks = s.chmask.mask & masks.written & targets_mask(d.n);
        for (uint32_t i = 0; i < d.n; i++) std::memcpy(&e.blend[i], &s.blend[i], 8);
        recent[set] = (uint8_t)way;
    }
};

} // namespace mkwvk::pipe_fast
