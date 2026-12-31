// SPDX-License-Identifier: GPL-3.0-or-later
// The renderer's stand-in for the game's upscaling networks where the GPU cannot run them (typed_upscale in vk_draw.cpp; shaders/taau_upscale.comp):
// its two pipelines, from the PC-prepared pack (host_kernel.h). A package without their records has them compiled at their first use, as before
#pragma once
#include "vk_internal.h"

namespace mkwvk {

/// A sampled input (0), the output (1) and its last output (2), 12 bytes of constants; rgba: RGBA16F, else B10G11R11. False: nothing made
bool make_taau_upscale(bool rgba, VkDescriptorSetLayout& set, VkPipelineLayout& layout, VkPipeline& pipe);

} // namespace mkwvk
