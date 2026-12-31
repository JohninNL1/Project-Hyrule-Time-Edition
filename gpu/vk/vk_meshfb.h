// SPDX-License-Identifier: GPL-3.0-or-later
// The mesh fallback's own compute passes (vk_draw.cpp fallback_record, on a GPU without mesh shaders): the count gate of its indirect draws
// (shaders/meshfb_gate.comp, RX_VK_FB_MULTI) and, after Longshot Oberon's FBATCH4, the pass that deals the records' buffer out
// (shaders/meshfb_pack.comp, RX_VK_FB_PACK; fallback_pack.h says how). Their pipelines come from the PC's pack (host_kernel.h, module
// "meshfb"); without its record the gate is compiled here, as it was before, and the dealing stays off.
#pragma once

#include <cstdint>

#include "vk_internal.h"
#include "fallback_pack.h"

namespace mkwvk::meshfb {

/// The gate's pipeline is there. Its push constants are 32 bytes
bool gate_ready();
void gate_bind(VkCommandBuffer cmd, const void* push);

/// RX_VK_FB_PACK (off): 1 the headers made on the GPU, indirect draws in batches; 2 every indirect draw alone. 0 also without the pipeline
int pack_mode();
/// What a draw of this program is likely to come to, in words, by what the GPU told of it lately
uint64_t pack_likely(uint64_t program);
/// A batch's table for the shader: its address; 0: its direct draws do not fit in area words
uint64_t pack_table(const fallback_pack::Draw* d, uint32_t n, uint32_t area);
/// step 0: the headers and the indirect draws' places; 1: once the mesh stages have run, whether each kept to its own
void pack_dispatch(VkCommandBuffer cmd, uint64_t records, uint64_t table, uint32_t step);

} // namespace mkwvk::meshfb
