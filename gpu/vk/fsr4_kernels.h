// SPDX-License-Identifier: GPL-3.0-or-later
// What the console's FSR 4 (vk_fsr4_ps5.cpp) and the PC's preparation of its pipelines (gpu/offline_driver_kernels.cpp) must do alike, so
// that every pipeline the console asks for is one the PC made: the records' names, the wave sizes asked for, the programs unpacked.
#pragma once
#include <cstdint>
#include <vector>
#include <vulkan/vulkan.h>
#include "zstd.h"
namespace mkwvk::fsr4_kernels {

inline constexpr int kSets = 3;
inline constexpr const char* kNames[kSets] = {"fsr4-lite-1080", "fsr4-lite-1440", "fsr4-lite-2160"};   // (fsr4lite::set_for's order)

/// Whether a compute stage may ask for 32 or 64 lanes (it is part of the pipelines' keys)
inline bool wave_sizes(bool control_enabled, const VkPhysicalDeviceSubgroupSizeControlProperties& p) {
    return control_enabled && p.minSubgroupSize <= 32 && p.maxSubgroupSize >= 64 && (p.requiredSubgroupSizeStages & VK_SHADER_STAGE_COMPUTE_BIT);
}
/// third_party/fsr4_lite/lite_sets.bin unpacked; empty when it is not right
inline std::vector<uint8_t> unpack(const void* packed, size_t size) {
    std::vector<uint8_t> sets;
    const unsigned long long n = ZSTD_getFrameContentSize(packed, size);
    if (!n || n >= (64ull << 20)) return sets;   // (its two error values are far above)
    sets.resize((size_t)n);
    if (ZSTD_decompress(sets.data(), sets.size(), packed, size) != sets.size()) sets.clear();
    return sets;
}

} // namespace mkwvk::fsr4_kernels
