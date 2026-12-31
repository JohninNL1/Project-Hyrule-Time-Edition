// SPDX-License-Identifier: GPL-3.0-or-later
// host_kernel.h says what this is
#include "host_kernel.h"

#include <atomic>
#include <mutex>

#include "vk_draw.h"   // (extern_guarded_compute, extern_guarded_graphics)
#ifdef __PROSPERO__
#include "vk_paths.h"   // (game_folder_path)
#include "prepared_kernels.h"
extern const char fsr4_lite_kernels[];   // (the pack's identity, compiled in: nx2/fsr4_sets.py)
#endif

namespace mkwvk {

#ifndef __PROSPERO__
bool host_kernels_prepared() { return true; }
VkResult host_kernel(const VkComputePipelineCreateInfo* ci, VkPipeline* out, bool) { return extern_guarded_compute(VK_NULL_HANDLE, ci, out); }
VkResult host_kernel_graphics(const VkGraphicsPipelineCreateInfo* ci, VkPipeline* out, bool) { return extern_guarded_graphics(VK_NULL_HANDLE, ci, out); }
#else
namespace {
std::atomic<uint32_t> compiled_here{0};

/// The record as a pipeline cache, read once; VK_NULL_HANDLE when this package has none
VkPipelineCache prepared_cache() {
    static const VkPipelineCache cache = [] {
        VkPipelineCache made = VK_NULL_HANDLE;
        std::string why;
        if (!dev.vk13.pipelineCreationCacheControl) return logf("vk: renderer kernels: the driver cannot be kept from compiling"), made;
        prepared_kernels::Identity id;
        id.vendor = dev.props.vendorID, id.device = dev.props.deviceID, id.kernels = fsr4_lite_kernels;
        memcpy(id.uuid.data(), dev.props.pipelineCacheUUID, id.uuid.size());
        std::vector<uint8_t> data;
        const std::string path = game_folder_path() + "prepared/hyrule_kernels.pack";
        if (!prepared_kernels::read(path, id, prepared_kernels::kRenderer, data, why))
            return logf("vk: renderer kernels: %s: prepare the package again on the PC", why.c_str()), made;
        VkPipelineCacheCreateInfo cc{VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
        cc.initialDataSize = data.size(), cc.pInitialData = data.data();
        if (vkCreatePipelineCache(dev.device, &cc, nullptr, &made) != VK_SUCCESS) return logf("vk: renderer kernels: the driver did not take the record"), VkPipelineCache(VK_NULL_HANDLE);
        logf("vk: renderer kernels: the PC's (%zu KB)", data.size() >> 10);
        return made;
    }();
    return cache;
}

template <class Info, class Make>
VkResult from_pack(const Info* ci, VkPipeline* out, bool prepared_only, const Make& make) {
    if (const VkPipelineCache cache = prepared_cache()) {
        Info asked = *ci;
        asked.flags |= VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT;
        *out = VK_NULL_HANDLE;
        const VkResult r = make(cache, &asked, out);
        if (r != VK_PIPELINE_COMPILE_REQUIRED) return r;
    }
    if (prepared_only) return *out = VK_NULL_HANDLE, VK_PIPELINE_COMPILE_REQUIRED;
    const uint32_t n = compiled_here.fetch_add(1, std::memory_order_relaxed) + 1;
    if (n <= 4 || n % 16 == 0) logf("vk: renderer kernels: one not in the prepared package is compiled here (%u so far)", n);
    return make(VK_NULL_HANDLE, ci, out);
}
}  // namespace

bool host_kernels_prepared() { return prepared_cache() != VK_NULL_HANDLE; }
VkResult host_kernel(const VkComputePipelineCreateInfo* ci, VkPipeline* out, bool prepared_only) {
    return from_pack(ci, out, prepared_only, [](VkPipelineCache c, const VkComputePipelineCreateInfo* i, VkPipeline* p) { return extern_guarded_compute(c, i, p); });
}
VkResult host_kernel_graphics(const VkGraphicsPipelineCreateInfo* ci, VkPipeline* out, bool prepared_only) {
    return from_pack(ci, out, prepared_only, [](VkPipelineCache c, const VkGraphicsPipelineCreateInfo* i, VkPipeline* p) { return extern_guarded_graphics(c, i, p); });
}
#endif

} // namespace mkwvk
