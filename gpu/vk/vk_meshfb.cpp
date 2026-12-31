// SPDX-License-Identifier: GPL-3.0-or-later
// vk_meshfb.h says what this is
#include "vk_meshfb.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>

#include "host_kernel.h"
#include "hyrule_env.h"
#include "vk_texture.h"   // (texture_frame_no)
#include "shaders/meshfb_gate_comp_spv.h"
#include "shaders/meshfb_pack_comp_spv.h"
#include "vk_work.h"

namespace mkwvk::meshfb {
namespace {

struct Pass {
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipeline = VK_NULL_HANDLE;
};
constexpr uint32_t kPush = 32;   // (bytes; no descriptors: both follow addresses)

bool make(Pass& p, const uint32_t* words, size_t size, bool prepared_only) {
    const VkPushConstantRange r{VK_SHADER_STAGE_COMPUTE_BIT, 0, kPush};
    VkPipelineLayoutCreateInfo li{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    li.pushConstantRangeCount = 1, li.pPushConstantRanges = &r;
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = size, mi.pCode = words;
    VkShaderModule m = VK_NULL_HANDLE;
    if (vkCreatePipelineLayout(dev.device, &li, nullptr, &p.layout) == VK_SUCCESS && vkCreateShaderModule(dev.device, &mi, nullptr, &m) == VK_SUCCESS) {
        VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
        ci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT, ci.stage.module = m, ci.stage.pName = "main";
        ci.layout = p.layout;
        if (host_kernel(&ci, &p.pipeline, prepared_only) != VK_SUCCESS) p.pipeline = VK_NULL_HANDLE;
        vkDestroyShaderModule(dev.device, m, nullptr);
    }
    if (!p.pipeline && p.layout) vkDestroyPipelineLayout(dev.device, p.layout, nullptr), p.layout = VK_NULL_HANDLE;
    return p.pipeline != VK_NULL_HANDLE;
}
bool make_gate(Pass& p) { return make(p, MESHFB_GATE_COMP_SPV, sizeof MESHFB_GATE_COMP_SPV, false); }
bool make_pack(Pass& p) { return make(p, MESHFB_PACK_COMP_SPV, sizeof MESHFB_PACK_COMP_SPV, true); }

} // namespace

#ifndef HYRULE_OFFLINE_DRIVER
namespace {

Pass gate;

struct Dealer {
    static constexpr uint32_t kTables = 2048, kTold = 1024;   // (batches: frames and frames of them before a place comes round)
    static constexpr uint32_t kTableBytes = (sizeof(fallback_pack::Table) + 63) & ~63u;
    struct Sent {   // (a batch, until the GPU has told what it came to)
        uint32_t seq = 0, n = 0, dealt = 0;
        uint64_t frame = 0;
        uint64_t program[fallback_pack::kMost]{};
        uint32_t words[fallback_pack::kMost]{};
    };
    Pass pass;
    VkBuffer tables_buf = VK_NULL_HANDLE, told_buf = VK_NULL_HANDLE;
    VmaAllocation tables_mem = nullptr, told_mem = nullptr;
    uint8_t* tables = nullptr;
    const uint32_t* told = nullptr;
    uint64_t tables_at = 0, told_at = 0;
    bool tables_flush = false, told_invalidate = false;   // (memory that is not coherent)
    std::mutex mu;   // (what follows: the threads that replay)
    std::unique_ptr<Sent[]> sent;
    uint32_t seq = 1, heard = 1;   // (the next batch's number; the next one to hear of)
    uint64_t hear_frame = 0, said = 0;
    fallback_pack::Learned learned;
    int64_t told_of = 0, lost = 0, again = 0, cut = 0;
};
Dealer& dealer() {
    static Dealer* const k = new Dealer;   // (the heap's: .bss is short)
    return *k;
}

uint64_t address_of(VkBuffer buffer) {
    VkBufferDeviceAddressInfo info{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
    info.buffer = buffer;
    return vkGetBufferDeviceAddress(dev.device, &info);
}

bool dealer_made() {
    Dealer& k = dealer();
    if (!make_pack(k.pass)) return false;
    constexpr VkBufferUsageFlags usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT;
    constexpr uint64_t told_bytes = (uint64_t)Dealer::kTold * fallback_pack::kToldWords * 4;
    void *tables = nullptr, *told = nullptr;
    if (!create_buffer((uint64_t)Dealer::kTables * Dealer::kTableBytes, usage, true, k.tables_buf, k.tables_mem, &tables) || !tables) return false;
    if (!create_buffer_cached(told_bytes, usage, k.told_buf, k.told_mem, &told, false) || !told) return false;
    k.tables = (uint8_t*)tables, k.told = (const uint32_t*)told;
    k.tables_at = address_of(k.tables_buf), k.told_at = address_of(k.told_buf);
    k.tables_flush = !host_coherent(k.tables_mem), k.told_invalidate = !host_coherent(k.told_mem);
    std::memset(told, 0, told_bytes);
    if (k.told_invalidate) flush_mapped(k.told_mem, told_bytes);
    k.sent = std::make_unique<Dealer::Sent[]>(Dealer::kTold);
    return k.tables_at && k.told_at;
}

/// What the batches of a few frames ago came to: the GPU says it of each when it makes the next one's headers (k.mu held)
void hear(Dealer& k, uint64_t frame) {
    if (frame == k.hear_frame) return;
    k.hear_frame = frame;
    if (k.told_invalidate) invalidate_mapped(k.told_mem, (uint64_t)Dealer::kTold * fallback_pack::kToldWords * 4);
    for (; k.heard != k.seq; k.heard++) {
        const Dealer::Sent& s = k.sent[k.heard % Dealer::kTold];
        if (s.seq != k.heard) continue;   // (its place given to a later one: that many in five frames)
        if (s.frame + 5 > frame) break;
        const uint32_t* w = k.told + (size_t)(k.heard % Dealer::kTold) * fallback_pack::kToldWords;
        if (w[0] != s.seq || w[1] != s.n) {   // (something else used the buffer after it, or it has not run yet)
            k.lost++;
            continue;
        }
        k.told_of++;
        uint32_t flags = 0;
        for (uint32_t i = 0; i < s.n; i++) {
            if (!(s.dealt >> i & 1)) continue;
            flags |= w[5 + i * 2] >> 24;
            k.learned.told(s.program[i], s.words[i], w[4 + i * 2], w[5 + i * 2] & 0xffffff);
        }
        k.again += (flags & fallback_pack::kAgain) != 0, k.cut += (flags & fallback_pack::kCut) != 0;
    }
    if (frame >= k.said + 600) {
        k.said = frame;
        logf("vk: mesh fallback: the GPU told of %lld batches, %lld not heard of; %lld were dealt a second time, %lld of them cut; %zu programs known "
             "(RX_VK_FB_PACK)", (long long)k.told_of, (long long)k.lost, (long long)k.again, (long long)k.cut, k.learned.programs());
    }
}

} // namespace

bool gate_ready() {
    static const bool ok = [] {
        const bool made = make_gate(gate);
        logf("vk: mesh fallback: record gate %s", made ? "ready" : "could not be made: indirect fallback draws stay as before");
        return made;
    }();
    return ok;
}
void gate_bind(VkCommandBuffer cmd, const void* push) {
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, gate.pipeline);
    vkCmdPushConstants(cmd, gate.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, kPush, push);
}

int pack_mode() {
    static const int mode = [] {
        const char* e = getenv("RX_VK_FB_PACK");
        const int asked = !e || !*e || env_value_off(e) ? 0 : std::clamp(atoi(e), 1, 2);
        if (!asked || dev.mesh_shader || !dev.mesh_fallback || env_on("RX_VK_MESH_IND_RAW") || env_on("RX_VK_MESH_ARGS")) return 0;
        const bool made = dealer_made();
        logf("vk: mesh fallback: the draws' headers made on the GPU%s: %s (RX_VK_FB_PACK)", asked == 1 ? ", indirect draws in batches" : "",
             made ? "on" : "not in the prepared package, or no memory for it: as before");
        return made ? asked : 0;
    }();
    return mode;
}
uint64_t pack_likely(uint64_t program) {
    Dealer& k = dealer();
    std::lock_guard lk(k.mu);
    return k.learned.all(program);
}
uint64_t pack_table(const fallback_pack::Draw* d, uint32_t n, uint32_t area) {
    Dealer& k = dealer();
    const uint64_t frame = texture_frame_no();
    std::lock_guard lk(k.mu);
    hear(k, frame);
    const uint32_t seq = k.seq;
    fallback_pack::Table t;
    if (!fallback_pack::plan(d, n, area, seq, k.learned, t)) return 0;
    k.seq++;
    const uint64_t off = (uint64_t)(seq % Dealer::kTables) * Dealer::kTableBytes;
    std::memcpy(k.tables + off, &t, sizeof t - (fallback_pack::kMost - n) * sizeof t.row[0]);
    if (k.tables_flush) flush_mapped_range(k.tables_mem, off, Dealer::kTableBytes);
    Dealer::Sent& s = k.sent[seq % Dealer::kTold];
    s.seq = seq, s.n = n, s.dealt = 0, s.frame = frame;
    for (uint32_t i = 0; i < n; i++) s.program[i] = d[i].program, s.words[i] = d[i].words, s.dealt |= (d[i].dealt() ? 1u : 0u) << i;
    return k.tables_at + off;
}
void pack_dispatch(VkCommandBuffer cmd, uint64_t records, uint64_t table, uint32_t step) {
    const Dealer& k = dealer();
    const struct { uint64_t records, table, told; uint32_t step, told_mask; } push{records, table, k.told_at, step, Dealer::kTold - 1};
    static_assert(sizeof push == kPush && !(Dealer::kTold & (Dealer::kTold - 1)));
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, k.pass.pipeline);
    vkCmdPushConstants(cmd, k.pass.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof push, &push);
    vkCmdDispatch(cmd, 1, 1, 1);
}
#endif

} // namespace mkwvk::meshfb

#ifdef HYRULE_OFFLINE_DRIVER
#include "../renderer_kernels.h"
bool mkwvk::offline_make_meshfb() {
    bool ok = true;
    for (const auto& one : {meshfb::make_gate, meshfb::make_pack}) {
        meshfb::Pass p;
        ok = one(p) && ok;
        if (p.pipeline) vkDestroyPipeline(dev.device, p.pipeline, nullptr);
        if (p.layout) vkDestroyPipelineLayout(dev.device, p.layout, nullptr);
    }
    return ok;
}
#endif
