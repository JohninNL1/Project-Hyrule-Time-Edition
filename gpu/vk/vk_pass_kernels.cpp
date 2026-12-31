// SPDX-License-Identifier: GPL-3.0-or-later
// vk_pass_kernels.h says what this is
#include "vk_pass_kernels.h"

#include "host_kernel.h"
#include "startup_loading.h"
#include "vk_builtin_spv.h"   // (RX_VK_SHADER_DIR)
#include "vk_draw.h"          // (extern_guarded_shader_module)
#include "shaders/late_fix_comp_spv.h"
#include "shaders/movie_upscale_comp_spv.h"
#include "shaders/shadow_stab_comp_spv.h"
#include "shaders/wb_diff_comp_spv.h"

namespace mkwvk::pass_kernels {

bool allowed() { return !loading_ui::state.visible(); }

bool make(Program which, VkPipelineLayout& layout, VkPipeline& pipe) {
    layout = VK_NULL_HANDLE, pipe = VK_NULL_HANDLE;
    const auto spv = which == Program::late_fix  ? BUILTIN_SPV(LATE_FIX_COMP_SPV)
                     : which == Program::wb_diff ? BUILTIN_SPV(WB_DIFF_COMP_SPV)
                     : which == Program::shadow_stab ? BUILTIN_SPV(SHADOW_STAB_COMP_SPV) : BUILTIN_SPV(MOVIE_UPSCALE_COMP_SPV);
    const bool movie = which == Program::movie_upscale;
    VkDescriptorSetLayout set = VK_NULL_HANDLE;
    if (movie || which == Program::shadow_stab) {   // (the others take their buffers by address)
        const VkDescriptorType first = movie ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        const VkDescriptorSetLayoutBinding b[3] = {{0, first, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
                                                   {1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
                                                   {2, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr}};
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
        li.bindingCount = movie ? 2 : 3, li.pBindings = b;
        if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &set) != VK_SUCCESS) return false;
    }
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, which == Program::late_fix ? 16u : movie ? 8u : 24u};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = set ? 1 : 0, pi.pSetLayouts = set ? &set : nullptr;
    pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &layout) != VK_SUCCESS) layout = VK_NULL_HANDLE;
    if (layout) {
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        mi.codeSize = spv.size, mi.pCode = spv.code;
        VkShaderModule m = VK_NULL_HANDLE;
        IntelDriverGate gate;   // (Intel's compiler on Windows: one thread at a time, and the fault guard)
        if (extern_guarded_shader_module(&mi, &m) == VK_SUCCESS) {
            VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
            ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
            ci.layout = layout;
            if (host_kernel(&ci, &pipe) != VK_SUCCESS) pipe = VK_NULL_HANDLE;
            vkDestroyShaderModule(dev.device, m, nullptr);
        }
    }
    if (set) vkDestroyDescriptorSetLayout(dev.device, set, nullptr);   // (the pipeline layout has what it needs of it)
    if (pipe) return true;
    if (layout) vkDestroyPipelineLayout(dev.device, layout, nullptr), layout = VK_NULL_HANDLE;
    return false;
}

} // namespace mkwvk::pass_kernels

#ifdef HYRULE_OFFLINE_DRIVER
#include "../renderer_kernels.h"
bool mkwvk::offline_make_passes() {
    using namespace pass_kernels;
    bool ok = true;
    for (const Program which : {Program::late_fix, Program::wb_diff, Program::shadow_stab, Program::movie_upscale}) {
        VkPipelineLayout layout;
        VkPipeline pipe;
        ok = make(which, layout, pipe) && ok;
        if (pipe) vkDestroyPipeline(dev.device, pipe, nullptr);
        if (layout) vkDestroyPipelineLayout(dev.device, layout, nullptr);
    }
    return ok;
}
#endif
