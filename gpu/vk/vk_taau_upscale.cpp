// SPDX-License-Identifier: GPL-3.0-or-later
// vk_taau_upscale.h says what this is
#include "vk_taau_upscale.h"

#include "host_kernel.h"
#include "vk_builtin_spv.h"   // (RX_VK_SHADER_DIR)
#include "vk_draw.h"          // (extern_guarded_shader_module)
#include "shaders/taau_upscale_comp_spv.h"
#include "shaders/taau_upscale_rgba_comp_spv.h"

namespace mkwvk {

bool make_taau_upscale(bool rgba, VkDescriptorSetLayout& set, VkPipelineLayout& layout, VkPipeline& pipe) {
    set = VK_NULL_HANDLE, layout = VK_NULL_HANDLE, pipe = VK_NULL_HANDLE;
    const VkDescriptorSetLayoutBinding b[3] = {{0, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
                                               {1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
                                               {2, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr}};
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    li.bindingCount = 3, li.pBindings = b;
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &set) != VK_SUCCESS) set = VK_NULL_HANDLE;
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, 12};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = 1, pi.pSetLayouts = &set, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (set && vkCreatePipelineLayout(dev.device, &pi, nullptr, &layout) != VK_SUCCESS) layout = VK_NULL_HANDLE;
    if (layout) {
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        const auto spv = rgba ? BUILTIN_SPV(TAAU_UPSCALE_RGBA_COMP_SPV) : BUILTIN_SPV(TAAU_UPSCALE_COMP_SPV);
        mi.codeSize = spv.size, mi.pCode = spv.code;
        VkShaderModule m = VK_NULL_HANDLE;
        IntelDriverGate gate;
        if (extern_guarded_shader_module(&mi, &m) == VK_SUCCESS) {
            VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
            ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
            ci.layout = layout;
            if (host_kernel(&ci, &pipe) != VK_SUCCESS) pipe = VK_NULL_HANDLE;
            vkDestroyShaderModule(dev.device, m, nullptr);
        }
    }
    if (pipe) return true;
    if (layout) vkDestroyPipelineLayout(dev.device, layout, nullptr), layout = VK_NULL_HANDLE;
    if (set) vkDestroyDescriptorSetLayout(dev.device, set, nullptr), set = VK_NULL_HANDLE;
    return false;
}

} // namespace mkwvk

#ifdef HYRULE_OFFLINE_DRIVER
#include "../renderer_kernels.h"
bool mkwvk::offline_make_taau() {
    bool ok = true;
    for (const bool rgba : {false, true}) {
        VkDescriptorSetLayout set;
        VkPipelineLayout layout;
        VkPipeline pipe;
        ok = make_taau_upscale(rgba, set, layout, pipe) && ok;
        if (pipe) vkDestroyPipeline(dev.device, pipe, nullptr);
        if (layout) vkDestroyPipelineLayout(dev.device, layout, nullptr);
        if (set) vkDestroyDescriptorSetLayout(dev.device, set, nullptr);
    }
    return ok;
}
#endif
