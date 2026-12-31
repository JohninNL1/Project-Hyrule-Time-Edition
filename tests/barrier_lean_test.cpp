// RX_VK_BARRIER_LEAN's rules (gpu/vk/barrier_lean.h) over random recordings, against a small model of what the driver does with a barrier
// (radv_src_access_flush and radv_dst_access_flush, RADV's radv_cmd_buffer.c, for barriers that name no image). tests/test_barrier_lean.py builds it
#include "barrier_lean.h"

#include <cstdio>
#include <cstdlib>
#include <random>

using namespace mkwvk::barrier_lean;

static int line_ = 0;
#define CHECK(x) do { if (!(x)) { std::printf("%d (round %d): %s\n", __LINE__, line_, #x); std::exit(1); } } while (0)

struct Flush { bool cb = false, db = false, l2 = false, shaders = false; };
static Flush driver(const VkDependencyInfo& d) {
    Flush f;
    const auto one = [&](VkAccessFlags2 src, VkAccessFlags2 dst) {
        constexpr VkAccessFlags2 shader = VK_ACCESS_2_SHADER_WRITE_BIT | VK_ACCESS_2_SHADER_STORAGE_WRITE_BIT;
        constexpr VkAccessFlags2 all = VK_ACCESS_2_MEMORY_WRITE_BIT;
        if (src & (shader | all | VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_TRANSFER_WRITE_BIT)) f.l2 = true;
        if (src & (all | VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_TRANSFER_WRITE_BIT)) f.cb = true;
        if (src & (all | VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT | VK_ACCESS_2_TRANSFER_WRITE_BIT)) f.db = true;
        if (dst & (VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_COLOR_ATTACHMENT_READ_BIT)) f.cb = true;
        if (dst & (VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_READ_BIT)) f.db = true;
        if (dst & (VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_SHADER_READ_BIT | VK_ACCESS_2_UNIFORM_READ_BIT)) f.shaders = true;
    };
    for (uint32_t i = 0; i < d.memoryBarrierCount; i++) one(d.pMemoryBarriers[i].srcAccessMask, d.pMemoryBarriers[i].dstAccessMask);
    for (uint32_t i = 0; i < d.bufferMemoryBarrierCount; i++) one(d.pBufferMemoryBarriers[i].srcAccessMask, d.pBufferMemoryBarriers[i].dstAccessMask);
    return f;
}

int main() {
    std::mt19937 rng(17);
    const auto pick = [&](std::initializer_list<uint64_t> v) { return v.begin()[rng() % v.size()]; };
    int64_t lean_ones = 0, whole_ones = 0;
    for (int round = 0; round < 3000; round++) {
        line_ = round;
        Slots slots;
        struct Real { VkCommandBuffer cmd; bool copied = true; } real[6];   // (copied: memory written beside L2 since its last whole barrier; more buffers than slots)
        for (int i = 0; i < 6; i++) real[i].cmd = (VkCommandBuffer)(uintptr_t)(0x100 + i * 16);
        for (int step = 0; step < 60; step++) {
            Real& r = real[rng() % (round % 2 ? 6 : 2)];
            switch (rng() % 8) {
            case 0: slots.of(r.cmd).memory = true, r.copied = true; continue;   // a copy
            case 1:
                if (rng() % 4) continue;
                slots.begin(r.cmd), r.copied = true;   // it begins again
                continue;
            case 2:
                if (rng() % 8) continue;
                slots.begin();   // a library's own commands
                for (Real& x : real) x.copied = true;
                continue;
            default: break;
            }
            VkMemoryBarrier2 mem[6];
            VkBufferMemoryBarrier2 buf[2];
            VkImageMemoryBarrier2 image{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
            VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
            const auto fill = [&](auto& b) {
                b.srcStageMask = pick({VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT});
                b.srcAccessMask = pick({VK_ACCESS_2_MEMORY_WRITE_BIT, VK_ACCESS_2_MEMORY_WRITE_BIT, VK_ACCESS_2_SHADER_WRITE_BIT, VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT,
                                        VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT, VK_ACCESS_2_TRANSFER_WRITE_BIT, VK_ACCESS_2_NONE});
                b.dstStageMask = pick({VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_2_FRAGMENT_SHADER_BIT, VK_PIPELINE_STAGE_2_HOST_BIT});
                b.dstAccessMask = b.dstStageMask == VK_PIPELINE_STAGE_2_HOST_BIT ? VK_ACCESS_2_HOST_READ_BIT
                                : pick({VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT, VK_ACCESS_2_SHADER_READ_BIT, VK_ACCESS_2_INDIRECT_COMMAND_READ_BIT});
            };
            d.memoryBarrierCount = rng() % 4 ? 1 : rng() % 7;
            for (uint32_t i = 0; i < d.memoryBarrierCount; i++) mem[i] = {VK_STRUCTURE_TYPE_MEMORY_BARRIER_2, nullptr, 0, 0, 0, 0}, fill(mem[i]);
            d.bufferMemoryBarrierCount = rng() % 5 ? 0 : 1 + rng() % 2;
            for (uint32_t i = 0; i < d.bufferMemoryBarrierCount; i++)
                buf[i] = VkBufferMemoryBarrier2{}, buf[i].sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER_2, buf[i].size = VK_WHOLE_SIZE, fill(buf[i]);
            d.pMemoryBarriers = mem, d.pBufferMemoryBarriers = buf;
            if (!(rng() % 8)) d.imageMemoryBarrierCount = 1, d.pImageMemoryBarriers = &image;
            Lean l;
            const VkDependencyInfo* made = lean(&d, r.cmd, slots, l);
            const Flush was = driver(d), now = driver(*made);
            CHECK(now.cb == was.cb || (now.cb && was.l2));   // (never fewer of the colour, depth and shader caches than before)
            CHECK(now.db == was.db || (now.db && was.l2));
            CHECK(now.shaders == was.shaders);
            CHECK(made->imageMemoryBarrierCount == d.imageMemoryBarrierCount && made->pImageMemoryBarriers == d.pImageMemoryBarriers);
            CHECK(made->memoryBarrierCount == d.memoryBarrierCount && made->bufferMemoryBarrierCount == d.bufferMemoryBarrierCount);
            bool host = false, copy = false, settles = false;
            const auto look = [&](const auto& a, const auto& b) {
                CHECK(a.srcStageMask == b.srcStageMask && a.dstStageMask == b.dstStageMask && (b.dstAccessMask & a.dstAccessMask) == a.dstAccessMask);
                host |= a.dstStageMask == VK_PIPELINE_STAGE_2_HOST_BIT && a.srcAccessMask, copy |= a.srcAccessMask == VK_ACCESS_2_TRANSFER_WRITE_BIT;
            };
            for (uint32_t i = 0; i < d.memoryBarrierCount; i++) {
                look(mem[i], made->pMemoryBarriers[i]);
                settles |= mem[i].srcStageMask == VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT && mem[i].srcAccessMask == VK_ACCESS_2_MEMORY_WRITE_BIT;
            }
            for (uint32_t i = 0; i < d.bufferMemoryBarrierCount; i++) look(buf[i], made->pBufferMemoryBarriers[i]);
            if (r.copied || host || copy) CHECK(now.l2 == was.l2);   // (L2 is written back wherever it matters)
            if (made != &d) lean_ones++;
            else if (was.l2) whole_ones++;
            if (settles) {
                CHECK(slots.last_lean == (made != &d));
                r.copied = false;
            }
        }
    }
    CHECK(lean_ones > 1000 && whole_ones > 1000);
}
