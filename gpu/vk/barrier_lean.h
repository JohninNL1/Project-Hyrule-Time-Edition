// (after Longshot Oberon's GB1) RX_VK_BARRIER_LEAN: what a barrier asks of the console's driver. The rules alone, no Vulkan calls
// (tests/test_barrier_lean.py).
//
// The renderer's barriers are memory barriers over everything. RADV (radv_cmd_buffer.c) turns each into a wait for the shaders, a flush of the
// colour and depth caches, new shader caches, and, for any write in the source's access mask, RADV_CMD_FLAG_INV_L2: the GPU's whole L2
// cache written back and dropped (radv_src_access_flush: a barrier that names no image could be about one whose colour and depth
// caches do not go through L2). So what comes after a barrier is read from memory again: shaders, descriptors, vertices, textures.
// This GPU's colour and depth caches do go through L2 for single-sampled images (radv_image_is_l2_coherent), and should an image that
// does not be drawn to, the driver has noted it (rb_noncoherent_dirty) and flushes L2 from the destination's side.
//
// 1: a barrier's source is given no access: the same waits, the same colour and depth flushes (asked for from the destination's side,
// radv_dst_access_flush) and new shader caches, and L2 stays. What still writes L2 back, as before:
//  - the first barrier in a command buffer, and the first after a copy, a fill, an update, a marker or a library's own commands (memory the
//    command processor may write beside L2),
//  - every barrier towards the host, and the end of every recording (vk_texture.cpp full_barrier's keep),
//  - the end of every submission, which is the driver's.
// Unset or 0: as before. Oberon's 2 (the colour and depth caches left alone too) is not here: 2 is 1.
// It leans on how this one driver reads the masks, which the Vulkan specification does not promise: RADV only, and off unless asked for
#pragma once

#include <cstdint>

#include <vulkan/vulkan.h>

namespace mkwvk::barrier_lean {

/// What was recorded into a command buffer since its last whole barrier (one from every stage with every write)
struct Since {
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    bool memory = true;   // memory written by a copy, a fill, an update: L2 is written back and dropped at the next one
};

/// The command buffers a thread records at once (a recording's and its uploads'); one not seen lately starts with it set
struct Slots {
    static constexpr uint32_t kSlots = 4;
    Since e[kSlots];
    uint32_t next = 0;
    int64_t n = 0, no_l2 = 0;   // (counts: barriers seen, those that went without the L2 flush)
    bool last_lean = false;     // (the last whole barrier left L2 alone)

    Since& of(VkCommandBuffer cmd) {
        for (Since& s : e)
            if (s.cmd == cmd) return s;
        Since& s = e[next++ % kSlots];
        s = Since{};
        s.cmd = cmd;
        return s;
    }
    void begin() {   // (a new recording, or commands this header's callers did not see: nothing is known of any)
        for (Since& s : e) s = Since{};
        last_lean = false;
    }
    void begin(VkCommandBuffer cmd) {   // (that one begins again: its handle held another recording)
        for (Since& s : e)
            if (s.cmd == cmd) s = Since{};
    }
};

constexpr VkAccessFlags2 kShaderWrites = VK_ACCESS_2_SHADER_WRITE_BIT | VK_ACCESS_2_SHADER_STORAGE_WRITE_BIT;

struct Masks {
    VkAccessFlags2 src, dst;
    bool changed;
};

inline bool whole(VkPipelineStageFlags2 src_stages, VkAccessFlags2 src) {
    return (src_stages & VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT) && (src & VK_ACCESS_2_MEMORY_WRITE_BIT);
}

/// A memory (or buffer) barrier's access masks as this driver should be given them
inline Masks masks(VkAccessFlags2 src, VkPipelineStageFlags2 dst_stages, VkAccessFlags2 dst, const Since& s) {
    const Masks as_is{src, dst, false};
    if (!src || s.memory) return as_is;
    if ((dst_stages & VK_PIPELINE_STAGE_2_HOST_BIT) || (dst & (VK_ACCESS_2_HOST_READ_BIT | VK_ACCESS_2_HOST_WRITE_BIT))) return as_is;
    if (src & ~(kShaderWrites | VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT |
                VK_ACCESS_2_MEMORY_WRITE_BIT | VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_SHADER_READ_BIT))
        return as_is;   // (a copy's, the host's: said on purpose)
    Masks m{VK_ACCESS_2_NONE, dst, true};
    // (the source's half of the flush, which goes with its access: asked for from the destination's side)
    if (src & (VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT)) m.dst |= VK_ACCESS_2_COLOR_ATTACHMENT_READ_BIT;
    if (src & (VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT)) m.dst |= VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_READ_BIT;
    return m;
}

/// A dependency with its masks made lean, on the caller's stack
struct Lean {
    static constexpr uint32_t kMost = 4;
    VkDependencyInfo info;
    VkMemoryBarrier2 mem[kMost];
    VkBufferMemoryBarrier2 buf[kMost];
};

/// The dependency to record: d itself, or l made from it. What the barrier settles is noted in the slots. Image barriers stay as they are
inline const VkDependencyInfo* lean(const VkDependencyInfo* d, VkCommandBuffer cmd, Slots& slots, Lean& l) {
    Since& s = slots.of(cmd);
    slots.n++;
    bool settles = false, changed = false;
    for (uint32_t i = 0; i < d->memoryBarrierCount; i++) settles |= whole(d->pMemoryBarriers[i].srcStageMask, d->pMemoryBarriers[i].srcAccessMask);
    const uint32_t nm = d->memoryBarrierCount, nb = d->bufferMemoryBarrierCount;
    const VkDependencyInfo* out = d;
    if (nm + nb && nm <= Lean::kMost && nb <= Lean::kMost && !d->pNext) {
        l.info = *d;
        for (uint32_t i = 0; i < nm; i++) {
            VkMemoryBarrier2& b = l.mem[i] = d->pMemoryBarriers[i];
            const Masks m = masks(b.srcAccessMask, b.dstStageMask, b.dstAccessMask, s);
            b.srcAccessMask = m.src, b.dstAccessMask = m.dst, changed |= m.changed;
        }
        for (uint32_t i = 0; i < nb; i++) {
            VkBufferMemoryBarrier2& b = l.buf[i] = d->pBufferMemoryBarriers[i];
            const Masks m = masks(b.srcAccessMask, b.dstStageMask, b.dstAccessMask, s);
            b.srcAccessMask = m.src, b.dstAccessMask = m.dst, changed |= m.changed;
        }
        l.info.pMemoryBarriers = l.mem, l.info.pBufferMemoryBarriers = l.buf;
        if (changed) out = &l.info;
    }
    slots.no_l2 += changed;
    if (settles) s.memory = false, slots.last_lean = changed;
    return out;
}

} // namespace mkwvk::barrier_lean
