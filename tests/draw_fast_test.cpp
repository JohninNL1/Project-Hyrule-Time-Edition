// The shorter ways of a draw against the ones they stand in for (tests/test_draw_fast.py): gpu/vk/pipe_fast.h's table against draw_key.h's
// pipeline_key, and gpu/vk/draw_lean.h's words and template data against draw_key.h's words_append and words_same_store.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <memory>
#include <random>
#include <vector>

#include "draw_key.h"
#include "draw_lean.h"
#include "pass_rules.h"
#include "pipe_fast.h"

using namespace mkwvk;
#define CHECK(x) ((x) ? void() : (std::printf("%s:%d: %s\n", __FILE__, __LINE__, #x), std::exit(1)))

namespace {
struct Loads {
    uint32_t bits = 0;
    bool Generic(size_t i) const { return bits >> i & 1; }
};
struct Info {
    Loads loads;
    std::array<bool, 8> stores_frag_color{};
    std::array<uint8_t, 8> frag_color_components{};
};
struct Stage {
    uint32_t vk_stage = 0;
    Info info;
};
struct Program {
    uint64_t key = 0, variant = 0;
    bool mesh = false, fallback = false;
    std::vector<Stage> stages;
};
struct State {
    struct { uint32_t blend_en = 0; } color;
    struct { uint32_t mask = 0; } chmask;
    struct { uint32_t mode = 0; } poly;
    struct { uint8_t a2c = 0; } ms;
    bool depth_clamp = false;
    int nvattr = 0;
    uint32_t vattr[16]{};
    struct { uint32_t stride = 0, divisor = 0; } vstream[16];
    uint64_t blend[8]{};
};
struct Targets {
    int n = 0;
    uint32_t color_format[8]{}, depth_format = 0, samples = 1;
};
struct Pipe { uint64_t key; };

uint64_t key_of(const Program& p, const pipe_fast::Masks& m, const State& s, const Targets& at, int topo, uint8_t dyn) {
    KeyInputs k;
    k.prog = p.key, k.variant = p.variant, k.topo_class = (uint64_t)topo, k.samples = at.samples;
    k.vertex_input = !p.mesh && !p.fallback;
    k.loads = m.loads, k.nvattr = s.nvattr;
    for (int i = 0; i < 16; i++) k.vattr[i] = s.vattr[i], k.divisor[i] = s.vstream[i].divisor;
    k.n = at.n, k.depth_format = at.depth_format;
    for (int i = 0; i < 8; i++) k.color_format[i] = at.color_format[i], k.blend[i] = s.blend[i];
    k.blend_en = s.color.blend_en;
    for (int i = 0; i < at.n; i++) k.write_masks |= (uint64_t)(m.written >> 4 * i & s.chmask.mask >> 4 * i & 15) << 4 * i;
    k.poly_mode = s.poly.mode, k.depth_clamp = s.depth_clamp, k.a2c = s.ms.a2c;
    k.eds3_blend = dyn & 1, k.eds3_polygon = dyn & 2, k.eds3_clamp = dyn & 4, k.eds3_a2c = dyn & 8;
    return pipeline_key(k);
}

void pipes(uint8_t dyn) {
    std::mt19937 r(7 + dyn);
    const auto pick = [&](uint32_t n) { return (uint32_t)(r() % n); };
    std::vector<Program> programs(24);
    for (size_t i = 0; i < programs.size(); i++) {
        Program& p = programs[i];
        p.key = 0x1000 + i / 2, p.variant = i & 1;
        p.mesh = i % 7 == 6;
        Stage vs, fs;
        vs.vk_stage = pipe_fast::kStageVertex, vs.info.loads.bits = r() & 0xffff;
        fs.vk_stage = pipe_fast::kStageFragment;
        for (int k = 0; k < 8; k++) fs.info.stores_frag_color[k] = pick(3) != 0, fs.info.frag_color_components[k] = (uint8_t)pick(16);
        p.stages = {vs, fs};
    }
    auto table = std::make_unique<pipe_fast::Table<Pipe>>();
    std::map<std::pair<const Program*, uint64_t>, std::unique_ptr<Pipe>> made;
    State s;
    Targets at;
    int topo = 2;
    uint64_t same_after_change = 0;
    for (int step = 0; step < 400000; step++) {
        const Program& p = programs[pick(8) ? pick(4) : pick((uint32_t)programs.size())];
        switch (pick(24)) {   // (few values each, so that states come back)
        case 0: s.color.blend_en = pick(4); break;
        case 1: s.chmask.mask = pick(2) ? ~0u : 0xfff0u | pick(4); break;
        case 2: s.poly.mode = 1 + pick(2); break;
        case 3: s.ms.a2c = (uint8_t)pick(2); break;
        case 4: s.depth_clamp = pick(2); break;
        case 5: s.nvattr = (int)(pick(2) ? pick(17) : 8); break;
        case 6: s.vattr[pick(16)] = pick(3); break;
        case 7: s.vstream[pick(16)].divisor = pick(2); break;
        case 8: s.vstream[pick(16)].stride = pick(5); break;   // (dynamic: no pipeline knows it)
        case 9: s.blend[pick(8)] = pick(3) * 0x0101010101ull; break;
        case 10: at.n = (int)pick(9); break;
        case 11: at.color_format[pick(8)] = 40 + pick(2); break;
        case 12: at.depth_format = pick(3); break;
        case 13: at.samples = pick(2) ? 1 : 4; break;
        case 14: topo = (int)pick(4); break;
        default: break;
        }
        const pipe_fast::Masks m = pipe_fast::program_masks(p, false);
        const uint64_t key = key_of(p, m, s, at, topo, dyn);
        const pipe_fast::Draw d(p, s, at, topo, dyn);
        Pipe* hit = table->find(d, s, at);
        if (hit) {
            CHECK(hit->key == key);
            same_after_change++;
        } else {
            auto& e = made[{&p, key}];
            if (!e) e = std::make_unique<Pipe>(Pipe{key});
            table->store(d, m, s, at, e.get());
            CHECK(table->find(d, s, at) == e.get());
        }
    }
    CHECK(same_after_change > 100000);
    table->clear();
    CHECK(!table->find(pipe_fast::Draw(programs[0], s, at, topo, dyn), s, at));
}

struct Set {
    std::vector<VkWriteDescriptorSet> writes;
    std::vector<VkDescriptorBufferInfo> bufs;
    std::vector<VkDescriptorImageInfo> imgs;
    std::vector<VkBufferView> views;
};
template <class T>
T handle(uint64_t v) { return (T)(uintptr_t)v; }
void fill(Set& w, const std::vector<std::pair<VkDescriptorType, uint32_t>>& shape, std::mt19937& r, uint32_t values) {
    w = {};
    w.bufs.reserve(256), w.imgs.reserve(256), w.views.reserve(256);
    uint32_t binding = 0;
    for (const auto& [type, count] : shape) {
        VkWriteDescriptorSet x{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        x.dstBinding = binding++, x.descriptorCount = count, x.descriptorType = type;
        const auto v = [&] { return (uint64_t)(1 + r() % values); };
        const size_t b = w.bufs.size(), i = w.imgs.size(), t = w.views.size();
        for (uint32_t k = 0; k < count; k++) switch (draw_lean::template_stride(type)) {
            case 8: w.views.push_back(handle<VkBufferView>(v())); break;
            default:
                if (type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER || type == VK_DESCRIPTOR_TYPE_STORAGE_BUFFER) w.bufs.push_back({handle<VkBuffer>(v()), v() * 256, v() * 16});
                else w.imgs.push_back({handle<VkSampler>(v()), handle<VkImageView>(v()), VK_IMAGE_LAYOUT_GENERAL});
            }
        if (w.bufs.size() > b) x.pBufferInfo = &w.bufs[b];
        if (w.imgs.size() > i) x.pImageInfo = &w.imgs[i];
        if (w.views.size() > t) x.pTexelBufferView = &w.views[t];
        w.writes.push_back(x);
    }
}
void words() {
    std::mt19937 r(3);
    static const VkDescriptorType types[] = {VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER,
                                             VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
    int same_seen = 0, new_seen = 0;
    for (int round = 0; round < 20000; round++) {
        std::vector<std::pair<VkDescriptorType, uint32_t>> shape;
        for (uint32_t k = 0, n = 1 + r() % 12; k < n; k++) shape.push_back({types[r() % 6], 1 + (r() % 8 ? 0 : r() % 6)});
        Set a, b;
        fill(a, shape, r, 1000), fill(b, shape, r, 1000);
        // the words of the whole set
        std::vector<uint64_t> plain, bulk{1, 2, 3};
        std::vector<uint32_t> plain_at, bulk_at{9};
        for (const auto& w : a.writes) plain_at.push_back((uint32_t)plain.size()), words_append(w, plain);
        draw_lean::words_store_all(a.writes.data(), a.writes.size(), bulk, bulk_at);
        CHECK(plain == bulk && plain_at == bulk_at);
        // a write compared and kept
        std::vector<uint64_t> lean = plain;
        for (size_t i = 0; i < shape.size(); i++) {
            const VkWriteDescriptorSet& w = (r() & 1) ? a.writes[i] : b.writes[i];
            const uint32_t from = plain_at[i], to = i + 1 < plain_at.size() ? plain_at[i + 1] : (uint32_t)plain.size();
            const int p = words_same_store(w, plain.data() + from, plain.data() + to);
            const int l = draw_lean::words_same_store(w, lean.data() + from, lean.data() + to);
            CHECK(p == l && plain == lean);
            CHECK(draw_lean::words_same_store(w, lean.data() + from, lean.data() + to - 1) == -1);
            (p ? same_seen : new_seen)++;
        }
        // a template's data
        draw_lean::TemplateShape t;
        for (uint32_t i = 0; i < shape.size(); i++) t.add(i, shape[i].second, shape[i].first);
        CHECK(t.ok && t.entries.size() == shape.size());
        std::vector<uint8_t> data(t.bytes + 8, 0xee);
        CHECK(draw_lean::template_fits(a.writes.data(), a.writes.size(), t.bytes, t.sig));
        CHECK(draw_lean::template_pack(a.writes.data(), a.writes.size(), t.bytes, t.sig, data.data()));
        for (int k = 0; k < 8; k++) CHECK(data[t.bytes + k] == 0xee);
        for (size_t i = 0; i < shape.size(); i++) {   // (read as the driver does, entry by entry)
            const VkDescriptorUpdateTemplateEntry& e = t.entries[i];
            const VkWriteDescriptorSet& w = a.writes[i];
            CHECK(e.dstBinding == w.dstBinding && e.descriptorCount == w.descriptorCount && e.descriptorType == w.descriptorType && !e.dstArrayElement);
            for (uint32_t k = 0; k < e.descriptorCount; k++) {
                const uint8_t* at = data.data() + e.offset + k * e.stride;
                if (w.pBufferInfo) CHECK(!std::memcmp(at, &w.pBufferInfo[k], sizeof(VkDescriptorBufferInfo)));
                else if (w.pImageInfo) CHECK(!std::memcmp(at, &w.pImageInfo[k], sizeof(VkDescriptorImageInfo)));
                else CHECK(!std::memcmp(at, &w.pTexelBufferView[k], sizeof(VkBufferView)));
            }
        }
        // writes that are another program's
        std::vector<VkWriteDescriptorSet> other = a.writes;
        const size_t k = r() % other.size();
        switch (r() % 4) {
        case 0: other[k].dstBinding += 1; break;
        case 1: other.pop_back(); break;
        case 2: other[k].descriptorType = types[(r() % 5 + 1 + (size_t)(std::find(types, types + 6, other[k].descriptorType) - types)) % 6]; break;
        default: other[k].descriptorCount++; break;
        }
        CHECK(!draw_lean::template_fits(other.data(), other.size(), t.bytes, t.sig));
    }
    CHECK(same_seen > 10000 && new_seen > 10000);
    draw_lean::TemplateShape bad;
    bad.add(0, 1, VK_DESCRIPTOR_TYPE_SAMPLER);
    CHECK(!bad.ok);
    const VkDescriptorImageInfo no_sampler{VK_NULL_HANDLE, handle<VkImageView>(1), VK_IMAGE_LAYOUT_GENERAL}, no_view{handle<VkSampler>(1), VK_NULL_HANDLE, VK_IMAGE_LAYOUT_GENERAL};
    CHECK(draw_lean::image_unbindable(no_sampler, true) && draw_lean::image_unbindable(no_view, false) && !draw_lean::image_unbindable(no_view, true));
}
/// pass_rules.h's feedback_run against the pass's draws one by one: kept only where every earlier draw that read a target this one writes
/// wrote it too, and this one reads what it writes of them
void runs() {
    std::mt19937 rng(11);
    int kept = 0, not_kept = 0;
    for (int round = 0; round < 200000; round++) {
        struct D { uint16_t reads, writes; } before[4];
        const int n = 1 + (int)(rng() % 4);
        uint16_t written = 0, sampled = 0, alone = 0;
        for (int i = 0; i < n; i++) {
            before[i] = {(uint16_t)(rng() & 7), (uint16_t)(rng() & 7)};
            written |= before[i].writes, sampled |= before[i].reads, alone |= (uint16_t)(before[i].reads & ~before[i].writes);
        }
        const D now{(uint16_t)(rng() & 7), (uint16_t)(rng() & 7)};
        bool conflict = false, all = true;
        for (int t = 0; t < 3; t++) {
            const uint16_t bit = (uint16_t)(1 << t);
            if ((now.reads & bit) && !(now.writes & bit) && (written & bit)) all = false;   // (reads what the pass wrote)
            if (!(now.writes & bit)) continue;
            for (int i = 0; i < n; i++) {
                if (!(before[i].reads & bit)) continue;
                conflict = true;
                all = all && (before[i].writes & bit) && (now.reads & bit);
            }
        }
        const bool got = feedback_run(now.writes, now.reads, written, sampled, alone);
        CHECK(got == (conflict && all));
        (got ? kept : not_kept)++;
    }
    CHECK(kept > 1000 && not_kept > 1000);
}
/// pass_rules.h's part_level: up at 3 and 5 recordings outstanding, down under 4 and 2, no change back and forth in between
void parts() {
    CHECK(part_level(0, 3, 8) == 1 && part_level(1, 3, 8) == 1 && part_level(2, 1, 8) == 1 && part_level(3, 1, 8) == 2);
    CHECK(part_level(4, 1, 8) == 2 && part_level(4, 2, 8) == 2 && part_level(5, 1, 8) == 3 && part_level(5, 2, 8) == 3);
    CHECK(part_level(4, 3, 8) == 3 && part_level(3, 3, 8) == 2 && part_level(2, 3, 8) == 2 && part_level(2, 2, 8) == 2);
    CHECK(part_level(9, 3, 2) == 2);   // (a submission's third part is not the longest yet)
}
} // namespace

int main() {
    runs();
    parts();
    for (int dyn = 0; dyn < 16; dyn++) pipes((uint8_t)dyn);
    words();
    std::puts("draw_fast_test: ok");
}
