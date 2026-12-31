// Which prepared programs the global page-table path can send to their bound-buffer search twin.
//
// The runtime (vk_draw.cpp global_table_program), the PC producer (offline_program_bank.cpp) and the
// PC coverage gate (prepared_selection_check.cpp) all use this one predicate. A program for which it
// is true may, during play, need the variant `variant ^ kSearchTwinMask` whenever the live descriptor
// buffers are not covered by the page table, and nothing before play can predict which dispatch or draw
// that will be. On the PS5 a missing twin is a terminal prepared-package error, so every such program
// must ship with its twin.
#pragma once

#include <algorithm>
#include <cstdint>
#include "vk_shader.h"
#include "shader_recompiler/backend/spirv/mma_layout.h"

namespace mkwvk {

inline constexpr uint64_t kSearchTwinMask = 0x6770736561726368ull;

/// A stage reading guest memory through the page table: vertex, fragment and compute (NVN 0, 1, 5), and
/// every stage of a mesh fallback program.
inline bool uses_global_table(const Stage& st, const Program& p) {
    return st.info.uses_global_memory && !st.info.uses_render_area &&
           (st.nvn_stage == 0 || st.nvn_stage == 1 || st.nvn_stage == 5 || p.fallback);
}

/// Whether the runtime's table path can ask for this base program's search twin (any table mode).
inline bool search_twin_reachable(const Program& p) {
    return Shader::Backend::SPIRV::graphics_table_loads && !p.search_twin && !p.substituted_network &&
           std::any_of(p.stages.begin(), p.stages.end(), [&](const Stage& st) { return uses_global_table(st, p); });
}

}  // namespace mkwvk
