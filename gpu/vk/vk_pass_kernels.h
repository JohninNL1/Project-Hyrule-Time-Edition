// SPDX-License-Identifier: GPL-3.0-or-later
// Four single compute passes of vk_memory.cpp and vk_draw.cpp whose pipelines come from the PC-prepared pack (host_kernel.h, module "passes"):
// the late pages' fix, the write-back's diff, the tree-shadow mask evened out, the movies' upscale. Without their record they are
// compiled here, as before.
//
// Apart from those files because this source, its shaders included, is part of the pack's identity (nx2/fsr4_sets.py RENDERER).
#pragma once
#include "vk_internal.h"

namespace mkwvk::pass_kernels {

enum class Program {
    late_fix,        // (shaders/late_fix.comp: 16 bytes of constants, its buffers by address)
    wb_diff,         // (shaders/wb_diff.comp: 24 bytes, the same)
    shadow_stab,     // (shaders/shadow_stab.comp: 24 bytes, three storage images pushed)
    movie_upscale,   // (shaders/movie_upscale.comp: 8 bytes, a sampled image and a storage image pushed)
};

/// Asked before the first three are made: not while the start's loading view is up, as nothing the boot did not make before is made in it. Until
/// then each is left out as it is without its pipeline (the capture waits, the write-back copies whole, the mask stays as drawn). Off the console:
/// always. The movies' upscale does not ask: without it the picture goes through a blit, so it is made at its first use, as before
bool allowed();
/// The program's pipeline and its layout, once. false: neither
bool make(Program which, VkPipelineLayout& layout, VkPipeline& pipe);

} // namespace mkwvk::pass_kernels
