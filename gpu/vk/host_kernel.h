// SPDX-License-Identifier: GPL-3.0-or-later
// The renderer's own pipelines (the temporal chain, its actor motion, FSR 3.1, frame generation, the reactive mask) from the PC-prepared
// pack: prepared/hyrule_kernels.pack, record "renderer" (prepared_kernels.h). gpu/renderer_kernels.h lists the modules: the PC
// tool compiles the renderer's own sources and calls the same functions, so what it stores is what is asked for here.
//
// The pack is opened at the first of these calls, never at the start. Only the console takes them from it; elsewhere they are compiled as before.
#pragma once
#include "vk_internal.h"

namespace mkwvk {

/// In place of extern_guarded_compute(VK_NULL_HANDLE, ...) / extern_guarded_graphics: the pipeline as the PC made it, compiling forbidden.
/// Not there: prepared_only gives VK_PIPELINE_COMPILE_REQUIRED back (what is new since the packs came is not offered without them), else it is
/// compiled here, as it was before there was a pack (an older prepared package goes on working)
VkResult host_kernel(const VkComputePipelineCreateInfo* ci, VkPipeline* out, bool prepared_only = false);
VkResult host_kernel_graphics(const VkGraphicsPipelineCreateInfo* ci, VkPipeline* out, bool prepared_only = false);
/// This package has the record, for this driver and this build (off the console: always). Opens the pack at the first ask
bool host_kernels_prepared();

} // namespace mkwvk
