// SPDX-License-Identifier: GPL-3.0-or-later
// vk_texture_kernels.h says what this is
#include "vk_texture_kernels.h"

#include "host_kernel.h"
#include "texture_tiles.h"   // (BcStrip)
#include "vk_builtin_spv.h"   // (RX_VK_SHADER_DIR)
#include "vk_draw.h"          // (extern_guarded_shader_module)
#include "host_shaders/astc_decoder_comp_spv.h"
#include "host_shaders/astc_decoder_old_comp_spv.h"   // (2026-11-23: RX_VK_ASTC_LDS=0)
#include "host_shaders/astc_decoder_lds_comp_spv.h"   // (2026-11-25: RX_VK_ASTC_EXACT=0, #2194 as it was)
#include "host_shaders/bc_encoder_comp_spv.h"
#include "host_shaders/bc7_encoder_comp_spv.h"
#include "host_shaders/block_linear_unswizzle_2d_comp_spv.h"
#include "shaders/block_linear_unswizzle_bc_comp_spv.h"

namespace mkwvk::texture_kernels {
namespace {

struct Wanted {
    BuiltinSpv spv;
    VkDescriptorType types[2];   // (bindings 0 and 1)
    uint32_t push;
    bool prepared_only = false;   // (new since there is a pack: without its record the CPU goes on doing it)
};
Wanted wanted(Program which) {
    constexpr VkDescriptorType B = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    switch (which) {
    case Program::astc: return {BUILTIN_SPV(ASTC_DECODER_COMP_SPV), {B, I}, sizeof(AstcPush)};
    case Program::astc_lds: return {BUILTIN_SPV(ASTC_DECODER_LDS_COMP_SPV), {B, I}, sizeof(AstcPush)};
    case Program::astc_old: return {BUILTIN_SPV(ASTC_DECODER_OLD_COMP_SPV), {B, I}, sizeof(AstcPush)};
    case Program::bc: return {BUILTIN_SPV(BC_ENCODER_COMP_SPV), {I, B}, sizeof(BcPush)};
    case Program::bc7: return {BUILTIN_SPV(BC7_ENCODER_COMP_SPV), {I, B}, sizeof(BcPush)};
    case Program::unswizzle: return {BUILTIN_SPV(BLOCK_LINEAR_UNSWIZZLE_2D_COMP_SPV), {B, I}, sizeof(UnswizzlePush)};
    case Program::unswizzle_bc: return {BUILTIN_SPV(BLOCK_LINEAR_UNSWIZZLE_BC_COMP_SPV), {B, B}, sizeof(texture_tiles::BcStrip), true};
    }
    return {};
}

} // namespace

bool make(Program which, Kernel& k) {
    const Wanted w = wanted(which);
    Kernel made = k;
    made.pipe = VK_NULL_HANDLE;
    const auto undo = [&] {
        if (!k.layout && made.layout) vkDestroyPipelineLayout(dev.device, made.layout, nullptr);
        if (!k.set && made.set) vkDestroyDescriptorSetLayout(dev.device, made.set, nullptr);
        return false;
    };
    if (!made.set) {
        const VkDescriptorSetLayoutBinding b[2] = {{0, w.types[0], 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
                                                   {1, w.types[1], 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr}};
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
        li.bindingCount = 2, li.pBindings = b;
        if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &made.set) != VK_SUCCESS) return made.set = VK_NULL_HANDLE, undo();
    }
    if (!made.layout) {
        const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, w.push};
        VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pi.setLayoutCount = 1, pi.pSetLayouts = &made.set;
        pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
        if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &made.layout) != VK_SUCCESS) return made.layout = VK_NULL_HANDLE, undo();
    }
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = w.spv.size, mi.pCode = w.spv.code;
    VkShaderModule m = VK_NULL_HANDLE;
    IntelDriverGate gate;
    if (extern_guarded_shader_module(&mi, &m) != VK_SUCCESS) return undo();
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
    ci.layout = made.layout;
    // (without the pack's record the others are compiled here, as before there was one)
    const bool ok = host_kernel(&ci, &made.pipe, w.prepared_only) == VK_SUCCESS;
    vkDestroyShaderModule(dev.device, m, nullptr);
    if (!ok) return undo();
    k = made;
    return true;
}

} // namespace mkwvk::texture_kernels

#ifdef HYRULE_OFFLINE_DRIVER
#include "../renderer_kernels.h"
bool mkwvk::offline_make_texture() {   // (what a player's settings can ask for; not the two older ASTC decoders, a developer's switches)
    using namespace texture_kernels;
    bool ok = true;
    for (const Program which : {Program::astc, Program::bc, Program::bc7, Program::unswizzle, Program::unswizzle_bc}) {
        Kernel k;
        ok = make(which, k) && ok;
        if (k.pipe) vkDestroyPipeline(dev.device, k.pipe, nullptr);
        if (k.layout) vkDestroyPipelineLayout(dev.device, k.layout, nullptr);
        if (k.set) vkDestroyDescriptorSetLayout(dev.device, k.set, nullptr);
    }
    return ok;
}
#endif
