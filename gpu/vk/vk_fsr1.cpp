#include "vk_fsr1.h"
namespace mkwvk { void logf(const char*, ...); }
#define HLOG(tag, ...) mkwvk::logf(__VA_ARGS__)
#if defined(__PROSPERO__) || defined(HYRULE_OFFLINE_DRIVER)
#include "vk_fsr1_loader.h"
#include "shaders/fsr1/shaders.h"
#include <algorithm>
#include <cmath>
#include <cstring>
namespace mkwvk::fsr1 {
namespace {
using namespace vk;
struct Image {
    VkImage image = VK_NULL_HANDLE;
    VkImageView view = VK_NULL_HANDLE;
    VkDeviceMemory memory = VK_NULL_HANDLE;
    VkImageLayout layout = VK_IMAGE_LAYOUT_UNDEFINED;
};
struct Constants {
    uint32_t con[4][4];
    uint32_t width, height;
    float strength;
    uint32_t padding;
};
static_assert(sizeof(Constants) == 80);
struct State {
    VkDevice device = VK_NULL_HANDLE;
    VkPhysicalDeviceMemoryProperties memory{};
    Image input, temporary, output, encoded;
    VkSampler sampler = VK_NULL_HANDLE;
    VkDescriptorSetLayout descriptor_layout = VK_NULL_HANDLE;
    VkPipelineLayout pipeline_layout = VK_NULL_HANDLE;
    VkDescriptorPool pool = VK_NULL_HANDLE;
    VkDescriptorSet sets[2]{};
    VkPipeline pipelines[2]{};
    VkQueryPool queries = VK_NULL_HANDLE;
    PipelineMaker make = nullptr;
    Constants constants{};
    uint32_t slots = 0;
    bool ok = false, prepared = false, encoded_input = false;
    bool pending[16]{};
    double tick_ns = 0, sum_ms = 0, max_ms = 0;
    uint32_t samples = 0;
} g;
void drop(Image& i) {
    if (i.view) vkDestroyImageView(g.device, i.view, nullptr);
    if (i.image) vkDestroyImage(g.device, i.image, nullptr);
    if (i.memory) vkFreeMemory(g.device, i.memory, nullptr);
    i = {};
}
VkResult make_image(Image& image, uint32_t w, uint32_t h, VkImageUsageFlags usage,
                    VkFormat format = VK_FORMAT_R8G8B8A8_UNORM, VkImageCreateFlags flags = 0,
                    VkFormat view_format = VK_FORMAT_R8G8B8A8_UNORM) {
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D; ci.format = format; ci.flags = flags;
    ci.extent = {w,h,1}; ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT; ci.tiling = VK_IMAGE_TILING_OPTIMAL;
    ci.usage = usage; ci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    VkResult result = vkCreateImage(g.device, &ci, nullptr, &image.image);
    if (result != VK_SUCCESS) return result;
    VkMemoryRequirements req{}; vkGetImageMemoryRequirements(g.device, image.image, &req);
    uint32_t type = ~0u;
    for (uint32_t i = 0; i < g.memory.memoryTypeCount; ++i)
        if ((req.memoryTypeBits & (1u << i)) && (g.memory.memoryTypes[i].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) {
            type = i; break;
        }
    if (type == ~0u) return VK_ERROR_FEATURE_NOT_PRESENT;
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize = req.size; ai.memoryTypeIndex = type;
    result = vkAllocateMemory(g.device, &ai, nullptr, &image.memory);
    if (result != VK_SUCCESS) return result;
    result = vkBindImageMemory(g.device, image.image, image.memory, 0);
    if (result != VK_SUCCESS) return result;
    if (view_format == VK_FORMAT_UNDEFINED) return VK_SUCCESS;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    // RGBA8 UNORM and SRGB share a Vulkan compatibility class. Reading SRGB
    // storage through UNORM preserves its encoded bytes instead of decoding them.
    vi.image = image.image; vi.viewType = VK_IMAGE_VIEW_TYPE_2D; vi.format = view_format;
    vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
    return vkCreateImageView(g.device, &vi, nullptr, &image.view);
}
bool make_input(VkPhysicalDevice physical, uint32_t w, uint32_t h) {
    constexpr VkImageUsageFlags usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    VkFormatProperties format{};
    vkGetPhysicalDeviceFormatProperties(physical, VK_FORMAT_R8G8B8A8_SRGB, &format);
    const VkFormatFeatureFlags needed = VK_FORMAT_FEATURE_BLIT_DST_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT;
    VkImageFormatProperties image{};
    if ((format.optimalTilingFeatures & needed) == needed &&
        vkGetPhysicalDeviceImageFormatProperties(physical, VK_FORMAT_R8G8B8A8_SRGB, VK_IMAGE_TYPE_2D,
            VK_IMAGE_TILING_OPTIMAL, usage, VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT, &image) == VK_SUCCESS &&
        w <= image.maxExtent.width && h <= image.maxExtent.height) {
        const auto result = make_image(g.input, w, h, usage, VK_FORMAT_R8G8B8A8_SRGB, VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT);
        if (result == VK_SUCCESS) { g.encoded_input = true; return true; }
        // Retry only an unsupported format/view combination. OOM/device failures
        // must leave the module off with the usual complete ownership cleanup.
        if (result != VK_ERROR_FORMAT_NOT_SUPPORTED && result != VK_ERROR_FEATURE_NOT_PRESENT) return false;
        drop(g.input);
    }
    g.encoded_input = false;
    return make_image(g.input, w, h, usage) == VK_SUCCESS;
}
void transition(VkCommandBuffer cmd, Image& image, VkPipelineStageFlags stage, VkAccessFlags access) {
    VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
    b.oldLayout = image.layout; b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image.image; b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
    b.srcAccessMask = image.layout == VK_IMAGE_LAYOUT_UNDEFINED ? 0 : VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
    b.dstAccessMask = access;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, stage, 0, 0, nullptr, 0, nullptr, 1, &b);
    image.layout = VK_IMAGE_LAYOUT_GENERAL;
}
void collect(uint32_t index) {
    if (!g.queries || !g.pending[index]) return;
    uint64_t ticks[2]{};
    const VkResult r = vkGetQueryPoolResults(g.device, g.queries, index * 2, 2,
        sizeof(ticks), ticks, sizeof(ticks[0]), VK_QUERY_RESULT_64_BIT);
    // The slot's renderer fence completed; consume the previous phase exactly once.
    g.pending[index] = false;
    if (r != VK_SUCCESS || ticks[1] < ticks[0]) return;
    const double ms = static_cast<double>(ticks[1] - ticks[0]) * g.tick_ns / 1e6;
    g.sum_ms += ms; g.max_ms = std::max(g.max_ms, ms); ++g.samples;
}
bool pipeline(unsigned index, const uint32_t* words, size_t size) {
    VkShaderModuleCreateInfo si{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO}; si.codeSize = size; si.pCode = words;
    VkShaderModule shader{};
    if (vkCreateShaderModule(g.device, &si, nullptr, &shader) != VK_SUCCESS) return false;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    ci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT; ci.stage.module = shader; ci.stage.pName = "main";
    const VkBool32 encoded = g.encoded_input;
    const VkSpecializationMapEntry entry{0,0,sizeof(encoded)};
    const VkSpecializationInfo specialization{1,&entry,sizeof(encoded),&encoded};
    if (index == 0) ci.stage.pSpecializationInfo = &specialization;
    ci.layout = g.pipeline_layout; ci.basePipelineIndex = -1;
    const auto result = g.make ? g.make(&ci, &g.pipelines[index])
                               : vkCreateComputePipelines(g.device, VK_NULL_HANDLE, 1, &ci, nullptr, &g.pipelines[index]);
    vkDestroyShaderModule(g.device, shader, nullptr);
    return result == VK_SUCCESS;
}
bool pipeline_layout() {
    const VkDescriptorSetLayoutBinding bindings[] = {
        {0,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr},
        {1,VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr}};
    VkDescriptorSetLayoutCreateInfo dl{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO}; dl.bindingCount = 2; dl.pBindings = bindings;
    if (vkCreateDescriptorSetLayout(g.device,&dl,nullptr,&g.descriptor_layout) != VK_SUCCESS) return false;
    const VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(Constants)};
    VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pl.setLayoutCount = 1; pl.pSetLayouts = &g.descriptor_layout; pl.pushConstantRangeCount = 1; pl.pPushConstantRanges = &range;
    return vkCreatePipelineLayout(g.device,&pl,nullptr,&g.pipeline_layout) == VK_SUCCESS;
}
bool pipelines() { return pipeline(0,shaders::easu,sizeof(shaders::easu)) && pipeline(1,shaders::rcas,sizeof(shaders::rcas)); }
}
void shutdown() {
    if (g.queries) vkDestroyQueryPool(g.device, g.queries, nullptr);
    for (auto p : g.pipelines) if (p) vkDestroyPipeline(g.device, p, nullptr);
    if (g.pool) vkDestroyDescriptorPool(g.device, g.pool, nullptr);
    if (g.pipeline_layout) vkDestroyPipelineLayout(g.device, g.pipeline_layout, nullptr);
    if (g.descriptor_layout) vkDestroyDescriptorSetLayout(g.device, g.descriptor_layout, nullptr);
    if (g.sampler) vkDestroySampler(g.device, g.sampler, nullptr);
    drop(g.input); drop(g.temporary); drop(g.output); drop(g.encoded);
    g = {};
}
bool init(VkInstance instance, VkPhysicalDevice physical, VkDevice device,
          uint32_t iw, uint32_t ih, uint32_t ow, uint32_t oh,
          PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa, uint32_t slots, VkFormat presentation_format, PipelineMaker make) {
    if (g.ok) return true;
    if (!instance || !physical || !device || !gipa || !gdpa || !iw || !ih || ow < iw || oh < ih ||
        (ow == iw && oh == ih) || !slots || slots > 8) return false;
    VkFormat encoding_format = VK_FORMAT_UNDEFINED;
    switch (presentation_format) {
    case VK_FORMAT_R8G8B8A8_UNORM: encoding_format = VK_FORMAT_R8G8B8A8_SRGB; break;
    case VK_FORMAT_B8G8R8A8_UNORM: encoding_format = VK_FORMAT_B8G8R8A8_SRGB; break;
    case VK_FORMAT_R8G8B8A8_SRGB: case VK_FORMAT_B8G8R8A8_SRGB: break;
    default: return false; // keep the existing presentation path for other formats
    }
    const char* missing = nullptr;
    if (!vk::load(instance, device, gipa, gdpa, &missing)) {
        HLOG("upscale", "FSR1 off: Vulkan entry point missing (%s)", missing ? missing : "?"); return false;
    }
    VkPhysicalDeviceProperties props{}; vkGetPhysicalDeviceProperties(physical, &props);
    VkFormatProperties format{}; vkGetPhysicalDeviceFormatProperties(physical, VK_FORMAT_R8G8B8A8_UNORM, &format);
    const VkFormatFeatureFlags needed = VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT;
    if ((format.optimalTilingFeatures & needed) != needed || ow > props.limits.maxImageDimension2D ||
        oh > props.limits.maxImageDimension2D || props.limits.maxPushConstantsSize < sizeof(Constants)) {
        HLOG("upscale", "FSR1 off: RGBA8 sampled/storage images or output extent unsupported"); return false;
    }
    g.device = device; g.make = make; g.slots = slots; g.tick_ns = props.limits.timestampPeriod;
    const auto fail = [&]() { HLOG("upscale", "FSR1 off: cannot create %ux%u to %ux%u resources",iw,ih,ow,oh); shutdown(); return false; };
    vkGetPhysicalDeviceMemoryProperties(physical, &g.memory);
    if (!make_input(physical, iw, ih) ||
        make_image(g.temporary, ow, oh, VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT) != VK_SUCCESS ||
        make_image(g.output, ow, oh, VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_SAMPLED_BIT) != VK_SUCCESS) return fail();
    if (encoding_format != VK_FORMAT_UNDEFINED) {
        VkFormatProperties encoding{};
        vkGetPhysicalDeviceFormatProperties(physical, encoding_format, &encoding);
        if (!(encoding.optimalTilingFeatures & VK_FORMAT_FEATURE_BLIT_DST_BIT) ||
            make_image(g.encoded, ow, oh, VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT,
                       encoding_format, 0, VK_FORMAT_UNDEFINED) != VK_SUCCESS) return fail();
    }
    VkSamplerCreateInfo sci{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    sci.magFilter = sci.minFilter = VK_FILTER_NEAREST; sci.mipmapMode = VK_SAMPLER_MIPMAP_MODE_NEAREST;
    sci.addressModeU = sci.addressModeV = sci.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE; sci.maxLod = 0;
    if (vkCreateSampler(device, &sci, nullptr, &g.sampler) != VK_SUCCESS) return fail();
    if (!pipeline_layout() || !pipelines()) return fail();
    const VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,2},{VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,2}};
    VkDescriptorPoolCreateInfo pool{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO}; pool.maxSets = 2; pool.poolSizeCount = 2; pool.pPoolSizes = sizes;
    if (vkCreateDescriptorPool(device,&pool,nullptr,&g.pool) != VK_SUCCESS) return fail();
    const VkDescriptorSetLayout layouts[] = {g.descriptor_layout,g.descriptor_layout};
    VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO}; alloc.descriptorPool = g.pool; alloc.descriptorSetCount = 2; alloc.pSetLayouts = layouts;
    if (vkAllocateDescriptorSets(device,&alloc,g.sets) != VK_SUCCESS) return fail();
    const VkDescriptorImageInfo infos[] = {
        {g.sampler,g.input.view,VK_IMAGE_LAYOUT_GENERAL},{VK_NULL_HANDLE,g.temporary.view,VK_IMAGE_LAYOUT_GENERAL},
        {g.sampler,g.temporary.view,VK_IMAGE_LAYOUT_GENERAL},{VK_NULL_HANDLE,g.output.view,VK_IMAGE_LAYOUT_GENERAL}};
    VkWriteDescriptorSet writes[4]{};
    for (unsigned i = 0; i < 4; ++i) {
        writes[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET; writes[i].dstSet = g.sets[i / 2];
        writes[i].dstBinding = i % 2; writes[i].descriptorCount = 1;
        writes[i].descriptorType = i % 2 ? VK_DESCRIPTOR_TYPE_STORAGE_IMAGE : VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        writes[i].pImageInfo = &infos[i];
    }
    vkUpdateDescriptorSets(device,4,writes,0,nullptr); // Immutable for the entire initialized lifetime.
    // FsrEasuCon for a full viewport, expressed as CPU floats to keep constants out of every pixel invocation.
    const float x = 1.0f / iw, y = 1.0f / ih;
    const float con[4][4] = {{float(iw)/ow,float(ih)/oh,0.5f*iw/ow-0.5f,0.5f*ih/oh-0.5f},
                            {x,y,x,-y},{-x,2*y,x,2*y},{0,4*y,0,0}};
    std::memcpy(g.constants.con,con,sizeof(con)); g.constants.width = ow; g.constants.height = oh;
    if (props.limits.timestampComputeAndGraphics) {
        VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO}; qi.queryType = VK_QUERY_TYPE_TIMESTAMP; qi.queryCount = slots * 4;
        if (vkCreateQueryPool(device,&qi,nullptr,&g.queries) != VK_SUCCESS) g.queries = VK_NULL_HANDLE;
    }
    g.ok = true;
    HLOG("upscale", "FSR1 EASU/RCAS ready: %ux%u linear to %ux%u, %u slots; input transfer %s; GPU timestamps %s",
         iw,ih,ow,oh,slots,g.encoded_input?"hardware sRGB":"software sRGB",g.queries?"on":"off");
    return true;
}
bool ready() { return g.ok; }
VkImage input_image() { return g.ok ? g.input.image : VK_NULL_HANDLE; }
VkImage output_image() { return g.ok ? g.output.image : VK_NULL_HANDLE; }
VkImageView output_view() { return g.ok ? g.output.view : VK_NULL_HANDLE; }
void prepare(VkCommandBuffer cmd) {
    if (!g.ok || !cmd || g.prepared) return;
    transition(cmd,g.input,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_TRANSFER_WRITE_BIT);
    g.prepared = true;
}
bool record(VkCommandBuffer cmd,uint32_t slot,uint32_t phase,float sharpness) {
    if (!g.ok || !cmd || !g.prepared || slot >= g.slots || phase > 1 || !std::isfinite(sharpness)) return false;
    const uint32_t query = slot * 2 + phase;
    collect(query);
    transition(cmd,g.input,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_SHADER_READ_BIT);
    transition(cmd,g.temporary,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_SHADER_WRITE_BIT);
    transition(cmd,g.output,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_SHADER_WRITE_BIT);
    if (g.queries) {
        vkCmdResetQueryPool(cmd,g.queries,query * 2,2);
        vkCmdWriteTimestamp(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,g.queries,query * 2);
    }
    Constants constants = g.constants;
    sharpness = std::clamp(sharpness,0.0f,1.0f);
    constants.strength = sharpness == 0 ? 0 : std::exp2(-2.0f * (1.0f - sharpness));
    vkCmdPushConstants(cmd,g.pipeline_layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(constants),&constants);
    vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,g.pipelines[0]);
    vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,g.pipeline_layout,0,1,&g.sets[0],0,nullptr);
    vkCmdDispatch(cmd,(constants.width + 7)/8,(constants.height + 7)/8,1);
    transition(cmd,g.temporary,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_SHADER_READ_BIT);
    vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,g.pipelines[1]);
    vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,g.pipeline_layout,0,1,&g.sets[1],0,nullptr);
    vkCmdDispatch(cmd,(constants.width + 7)/8,(constants.height + 7)/8,1);
    if (g.queries) {
        vkCmdWriteTimestamp(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,g.queries,query * 2 + 1);
        g.pending[query] = true;
    }
    transition(cmd,g.output,VK_PIPELINE_STAGE_TRANSFER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
               VK_ACCESS_TRANSFER_READ_BIT | VK_ACCESS_SHADER_READ_BIT);
    g.prepared = false;
    return true;
}
bool present(VkCommandBuffer cmd, VkImage source, VkImage destination, VkRect2D rect) {
    if (!g.ok || !cmd || !source || !destination || rect.offset.x < 0 || rect.offset.y < 0 ||
        rect.extent.width != g.constants.width || rect.extent.height != g.constants.height) return false;
    // CRT writes and the RCAS writes are visible to the following transfer read.
    VkMemoryBarrier memory{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    memory.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT; memory.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0, 1, &memory, 0, nullptr, 0, nullptr);
    VkImageBlit blit{};
    blit.srcSubresource = blit.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};
    blit.srcOffsets[1] = {(int)rect.extent.width,(int)rect.extent.height,1};
    if (g.encoded.image) {
        // Encode into matching RGBA/BGRA SRGB storage, then copy its numeric bytes
        // to the nonlinear UNORM surface. A blit there would decode them again.
        transition(cmd,g.encoded,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_TRANSFER_WRITE_BIT);
        blit.dstOffsets[1] = blit.srcOffsets[1];
        vkCmdBlitImage(cmd,source,VK_IMAGE_LAYOUT_GENERAL,g.encoded.image,VK_IMAGE_LAYOUT_GENERAL,1,&blit,VK_FILTER_NEAREST);
        transition(cmd,g.encoded,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_TRANSFER_READ_BIT);
        VkImageCopy copy{};
        copy.srcSubresource = copy.dstSubresource = blit.srcSubresource;
        copy.dstOffset = {rect.offset.x,rect.offset.y,0};
        copy.extent = {rect.extent.width,rect.extent.height,1};
        vkCmdCopyImage(cmd,g.encoded.image,VK_IMAGE_LAYOUT_GENERAL,destination,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,1,&copy);
    } else {
        blit.dstOffsets[0] = {rect.offset.x,rect.offset.y,0};
        blit.dstOffsets[1] = {rect.offset.x+(int)rect.extent.width,rect.offset.y+(int)rect.extent.height,1};
        vkCmdBlitImage(cmd,source,VK_IMAGE_LAYOUT_GENERAL,destination,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,1,&blit,VK_FILTER_NEAREST);
    }
    return true;
}
bool gpu_time(double& mean_ms,double& max_ms,uint32_t& count) {
    if (!g.ok || !g.samples) return false;
    count = g.samples; mean_ms = g.sum_ms / count; max_ms = g.max_ms;
    g.samples = 0; g.sum_ms = g.max_ms = 0;
    return true;
}
#ifdef HYRULE_OFFLINE_DRIVER
// Every pipeline init() can ask for: EASU for an input that decodes sRGB itself and for one that does not, and RCAS.
bool offline_make(VkDevice device, PipelineMaker make) {
    g.device = device; g.make = make;
    bool ok = pipeline_layout();
    for (const bool encoded : {false, true}) {
        g.encoded_input = encoded;
        ok = ok && pipelines();
        for (auto& p : g.pipelines) { if (p) vkDestroyPipeline(g.device, p, nullptr); p = VK_NULL_HANDLE; }
    }
    shutdown();
    return ok;
}
#endif
}
#ifdef HYRULE_OFFLINE_DRIVER
#include "../renderer_kernels.h"
#include "host_kernel.h"
#include "vk_fsr1_loader.cpp"   // (the PC tool compiles the listed modules alone)
/// gpu/renderer_kernels.h. The table above gets the tool's own functions, not the driver's: it follows the shader modules made
/// and counts what the cache did not have (gpu/offline_driver_cache.cpp)
bool mkwvk::offline_make_fsr1() {
#define TAKE(name) fsr1::vk::name = vkx::name;
    TAKE(vkCreateShaderModule) TAKE(vkDestroyShaderModule) TAKE(vkCreateDescriptorSetLayout) TAKE(vkDestroyDescriptorSetLayout)
    TAKE(vkCreatePipelineLayout) TAKE(vkDestroyPipelineLayout) TAKE(vkDestroyPipeline)
#undef TAKE
    return fsr1::offline_make(dev.device, [](const VkComputePipelineCreateInfo* info, VkPipeline* pipeline) { return host_kernel(info, pipeline); });
}
#endif
#endif
