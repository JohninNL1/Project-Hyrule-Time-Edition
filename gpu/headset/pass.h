// SPDX-License-Identifier: GPL-3.0-or-later
// One compute shader and what it reads and writes: for the PS VR2's few (present.cpp, world.cpp).
#pragma once
#include <cstring>
#include <initializer_list>

#include "../vk/vk_internal.h"
#include "../vk/vk_work.h"   // (the commands here count as work: full_barrier)

namespace mkwvk::headset_pass {

struct Pass { VkPipelineLayout layout{}; VkPipeline pipe{}; };
/// What a binding is given: a picture (with a sampler: read; without: written), or a buffer
struct Bound { VkSampler sampler{}; VkImageView view{}; VkBuffer buffer{}; uint64_t bytes = 0; };
constexpr uint32_t kBindings = 8;

inline VkDescriptorType type_of(char c) {   // ("s": read through a sampler, "i": written, "b": a buffer)
    return c == 's' ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : c == 'i' ? VK_DESCRIPTOR_TYPE_STORAGE_IMAGE : VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
}
/// (small shaders, made when a headset is put on for the first time; they go into the prepared package once their form is settled)
inline bool make(Pass& p, const char* bindings, uint32_t push, const uint32_t* words, size_t bytes) {
    VkDescriptorSetLayoutBinding b[kBindings]{};
    const uint32_t n = uint32_t(std::strlen(bindings));
    for (uint32_t i = 0; i < n && i < kBindings; i++) b[i] = {i, type_of(bindings[i]), 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo dl{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    dl.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    dl.bindingCount = n, dl.pBindings = b;
    VkDescriptorSetLayout set{};
    if (n > kBindings || vkCreateDescriptorSetLayout(dev.device, &dl, nullptr, &set) != VK_SUCCESS) return false;
    const VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT, 0, push};
    VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pl.setLayoutCount = pl.pushConstantRangeCount = 1, pl.pSetLayouts = &set, pl.pPushConstantRanges = &range;
    const VkResult made = vkCreatePipelineLayout(dev.device, &pl, nullptr, &p.layout);
    vkDestroyDescriptorSetLayout(dev.device, set, nullptr);
    if (made != VK_SUCCESS) return false;
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = bytes, mi.pCode = words;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    ci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT, ci.stage.pName = "main", ci.layout = p.layout, ci.basePipelineIndex = -1;
    if (vkCreateShaderModule(dev.device, &mi, nullptr, &ci.stage.module) != VK_SUCCESS) return false;
    const VkResult r = vkCreateComputePipelines(dev.device, VK_NULL_HANDLE, 1, &ci, nullptr, &p.pipe);
    vkDestroyShaderModule(dev.device, ci.stage.module, nullptr);
    return r == VK_SUCCESS;
}
inline VkSampler sampler(VkFilter filter) {
    VkSamplerCreateInfo sc{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    sc.magFilter = sc.minFilter = filter;
    sc.addressModeU = sc.addressModeV = sc.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    VkSampler s{};
    return vkCreateSampler(dev.device, &sc, nullptr, &s) == VK_SUCCESS ? s : VK_NULL_HANDLE;
}
/// layout: the one its pictures are in
inline void run(VkCommandBuffer cmd, const Pass& p, std::initializer_list<Bound> bound, VkImageLayout layout, const void* push, uint32_t bytes, uint32_t w, uint32_t h) {
    VkWriteDescriptorSet ws[kBindings]{};
    VkDescriptorImageInfo images[kBindings]{};
    VkDescriptorBufferInfo buffers[kBindings]{};
    uint32_t n = 0;
    for (const Bound& b : bound) {
        ws[n].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, ws[n].dstBinding = n, ws[n].descriptorCount = 1;
        ws[n].descriptorType = type_of(b.buffer ? 'b' : b.sampler ? 's' : 'i');
        images[n] = {b.sampler, b.view, layout}, buffers[n] = {b.buffer, 0, b.bytes};
        if (b.buffer) ws[n].pBufferInfo = &buffers[n]; else ws[n].pImageInfo = &images[n];
        n++;
    }
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.pipe);
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.layout, 0, n, ws);
    vkCmdPushConstants(cmd, p.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, bytes, push);
    vkCmdDispatch(cmd, (w + 7) / 8, (h + 7) / 8, 1);
}

}   // namespace mkwvk::headset_pass
