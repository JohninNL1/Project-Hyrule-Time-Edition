// SPDX-License-Identifier: GPL-3.0-or-later
// The compute programs that make the game's textures ready (vk_texture.cpp): the ASTC decoder, the BC1/BC3 and BC7 encoders, the block-linear
// unswizzlers. Their pipelines are made here, from the PC-prepared pack where the package has them (host_kernel.h, module "texture").
//
// Apart from vk_texture.cpp because this source, its shaders included, is part of the pack's identity (nx2/fsr4_sets.py RENDERER).
#pragma once
#include "vk_internal.h"

namespace mkwvk::texture_kernels {

struct AstcPush {
    uint32_t block_dims[2], layer_stride, block_size, x_shift, block_height, block_height_mask, native_tiling;
    uint32_t blocks_x, blocks_y;
    uint32_t srgb;   // (#2314) 1: the sRGB decode mode (an sRGB NVN format), endpoints widened as (v << 8) | 0x80 rather than v * 257
    uint32_t dst_x, dst_y;   // (bc_batch.h) the level's place in the image: the exact decoder alone reads it, 0 for the others
};
struct BcPush {
    uint32_t blocks_x, blocks_y, width, height, bc3;
    uint32_t out_offset;     // (in 8-byte units; even for the 16-byte blocks)
    uint32_t src_x, src_y;   // (bc_batch.h: the level's place in the scratch)
};
struct UnswizzlePush {
    uint32_t origin[3], pad0;
    int32_t destination[3];
    uint32_t bytes_per_block_log2, layer_stride, block_size, x_shift, block_height, block_height_mask, native_tiling;
};

enum class Program {
    astc,        // (#2314's, exact as astcenc)
    astc_lds,    // (#2194's: RX_VK_ASTC_EXACT=0)
    astc_old,    // (the one before: RX_VK_ASTC_LDS=0)
    bc,          // (BC1 and BC3)
    bc7,
    unswizzle,
    unswizzle_bc,   // (block-compressed ones, into a buffer: texture_tiles.h BcStrip; the PC's or not at all)
};
struct Kernel {
    VkDescriptorSetLayout set = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipe = VK_NULL_HANDLE;
};
/// The program's pipeline, and its layouts where k has none yet (bc7 is given bc's). false: k is as it was
bool make(Program which, Kernel& k);

} // namespace mkwvk::texture_kernels
