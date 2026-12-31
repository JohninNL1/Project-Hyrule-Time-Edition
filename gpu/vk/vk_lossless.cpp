// Optional colour-only Lossless Vulkan backend. Private shaders come from the builder's pack.
#include "vk_lossless.h"

#if defined(__PROSPERO__) && defined(HOOKSHOT_LOSSLESS)
#include "vk_lossless_loader.h"
#include "lossless_pack.h"

using namespace mkwvk::lossless::vk; // vendor inline Vulkan helpers use the isolated table
#include "lsfg_backend.h"
#include "lsfg_translate.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>

namespace mkwvk { void logf(const char*, ...); }
#define HLOG(tag, ...) mkwvk::logf(__VA_ARGS__)
namespace mkwvk::lossless {
namespace {
using namespace vk;
struct State {
    VkDevice device = VK_NULL_HANDLE;
    VmaAllocator allocator = VK_NULL_HANDLE;
    std::unique_ptr<lsfg::Backend> backend;
    VkImageLayout inputs[2] = {VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_UNDEFINED};
    uint32_t slots = 0, current = 0;
    bool prepared = false, recorded = false;
    VkQueryPool queries = VK_NULL_HANDLE;
    bool pending[8]{};
    double tick_ns = 0, sum_ms = 0, max_ms = 0;
    uint32_t samples = 0;
} g;


void memory_barrier(VkCommandBuffer cmd, VkPipelineStageFlags stage, VkAccessFlags access) {
    VkMemoryBarrier b{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    b.srcAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
    b.dstAccessMask = access;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, stage, 0, 1, &b, 0, nullptr, 0, nullptr);
}

void collect(uint32_t slot) {
    if (!g.queries || !g.pending[slot]) return;
    uint64_t ticks[2]{};
    // record() is called after the renderer waited for this submission slot's fence.
    const VkResult result = vkGetQueryPoolResults(g.device, g.queries, slot * 2, 2,
        sizeof(ticks), ticks, sizeof(ticks[0]), VK_QUERY_RESULT_64_BIT);
    g.pending[slot] = false;
    if (result != VK_SUCCESS || ticks[1] < ticks[0]) return;
    const double ms = static_cast<double>(ticks[1] - ticks[0]) * g.tick_ns / 1e6;
    g.sum_ms += ms; g.max_ms = std::max(g.max_ms, ms); ++g.samples;
}
}

void shutdown() {
    if (g.queries) vkDestroyQueryPool(g.device, g.queries, nullptr);
    g.backend.reset();
    if (g.allocator) vmaDestroyAllocator(g.allocator);
    g = {};
}

bool init(VkInstance instance, VkPhysicalDevice physical, VkDevice device, uint32_t w, uint32_t h,
          PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa, uint32_t slots) {
    if (ready()) return true;
    if (!instance || !physical || !device || !gipa || !gdpa || !w || !h || !slots || slots > 8) return false;
    lsfg::ShaderModules modules; std::string error;
    // Bad or absent private assets must not create even an allocator or shader module.
    const char* path = std::getenv("RX_VK_LOSSLESS_PACK");
    if (!path || !*path) path = "/app0/lossless.spvpack";
    if (!load_pack(path, modules, error)) { HLOG("framegen", "Lossless off: %s", error.c_str()); return false; }
    const char* missing = nullptr;
    if (!vk::load(instance, device, gipa, gdpa, &missing)) {
        HLOG("framegen", "Lossless off: Vulkan entry point missing (%s)", missing ? missing : "?"); return false;
    }
    VkPhysicalDeviceShaderFloat16Int8Features fp16{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_FLOAT16_INT8_FEATURES};
    VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2}; features.pNext = &fp16;
    vkGetPhysicalDeviceFeatures2(physical, &features);
    if (!fp16.shaderFloat16 || !features.features.shaderStorageImageExtendedFormats ||
        !features.features.shaderStorageImageWriteWithoutFormat) {
        HLOG("framegen", "Lossless off: shaderFloat16 or required storage-image features unavailable"); return false;
    }
    VkPhysicalDeviceProperties props{}; vkGetPhysicalDeviceProperties(physical, &props);
    if (w > props.limits.maxImageDimension2D || h > props.limits.maxImageDimension2D) return false;
    VmaVulkanFunctions functions{};
    functions.vkGetInstanceProcAddr = gipa;
    functions.vkGetDeviceProcAddr = gdpa;
#define LSFG_VMA_FN(name) functions.name = vk::name;
    LSFG_VMA_FN(vkGetPhysicalDeviceProperties) LSFG_VMA_FN(vkGetPhysicalDeviceMemoryProperties)
    LSFG_VMA_FN(vkAllocateMemory) LSFG_VMA_FN(vkFreeMemory) LSFG_VMA_FN(vkMapMemory) LSFG_VMA_FN(vkUnmapMemory)
    LSFG_VMA_FN(vkFlushMappedMemoryRanges) LSFG_VMA_FN(vkInvalidateMappedMemoryRanges)
    LSFG_VMA_FN(vkBindBufferMemory) LSFG_VMA_FN(vkBindImageMemory)
    LSFG_VMA_FN(vkGetBufferMemoryRequirements) LSFG_VMA_FN(vkGetImageMemoryRequirements)
    LSFG_VMA_FN(vkCreateBuffer) LSFG_VMA_FN(vkDestroyBuffer) LSFG_VMA_FN(vkCreateImage) LSFG_VMA_FN(vkDestroyImage)
    LSFG_VMA_FN(vkCmdCopyBuffer)
#undef LSFG_VMA_FN
    functions.vkGetBufferMemoryRequirements2KHR = vkGetBufferMemoryRequirements2;
    functions.vkGetImageMemoryRequirements2KHR = vkGetImageMemoryRequirements2;
    functions.vkBindBufferMemory2KHR = vkBindBufferMemory2;
    functions.vkBindImageMemory2KHR = vkBindImageMemory2;
    functions.vkGetPhysicalDeviceMemoryProperties2KHR = vkGetPhysicalDeviceMemoryProperties2;
    VmaAllocatorCreateInfo aci{};
    aci.instance = instance; aci.physicalDevice = physical; aci.device = device;
    aci.vulkanApiVersion = VK_API_VERSION_1_1; aci.pVulkanFunctions = &functions;
    g.device = device; g.slots = slots;
    if (vmaCreateAllocator(&aci, &g.allocator) != VK_SUCCESS) {
        HLOG("framegen", "Lossless off: cannot create native Vulkan allocator"); shutdown(); return false;
    }
    g.backend = std::make_unique<lsfg::Backend>();
    if (!g.backend->Create(physical, device, g.allocator, modules, w, h, VK_FORMAT_R8G8B8A8_UNORM, 1.0f, error)) {
        HLOG("framegen", "Lossless off: %s", error.c_str()); shutdown(); return false;
    }
    g.tick_ns = props.limits.timestampPeriod;
    if (props.limits.timestampComputeAndGraphics) {
        VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qi.queryType = VK_QUERY_TYPE_TIMESTAMP; qi.queryCount = slots * 2;
        if (vkCreateQueryPool(device, &qi, nullptr, &g.queries) != VK_SUCCESS) g.queries = VK_NULL_HANDLE;
    }
    HLOG("framegen", "Lossless colour-only ready at %ux%u, %u slots; %s; GPU timestamps %s", w, h, slots,
         g.backend->Notes().c_str(), g.queries ? "on" : "off");
    return true;
}
bool ready() { return g.backend && g.backend->Ready(); }
void prepare(VkCommandBuffer cmd) {
    if (!ready() || !cmd || g.prepared) return;
    // A single queue serializes frame copies and all LSFG work, including reused history,
    // temporary images and output. Descriptors and mapped uniform buffers are immutable.
    memory_barrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
    const auto image = g.backend->FrameImage();
    g.current = image == g.backend->FrameImage(0) ? 0 : 1;
    VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
    b.oldLayout = g.inputs[g.current]; b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image; b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    b.srcAccessMask = b.oldLayout == VK_IMAGE_LAYOUT_UNDEFINED ? 0 : VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
    b.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 1, &b);
    g.inputs[g.current] = VK_IMAGE_LAYOUT_GENERAL;
    g.prepared = true; g.recorded = false;
}
VkImage frame_image() { return ready() ? g.backend->FrameImage() : VK_NULL_HANDLE; }
VkImage output_image() { return ready() ? g.backend->OutputImage() : VK_NULL_HANDLE; }
bool record(VkCommandBuffer cmd, bool reset, uint32_t slot) {
    if (!ready() || !cmd || !g.prepared || g.recorded || slot >= g.slots) return false;
    collect(slot);
    if (reset) g.backend->Reset(); // Preserves the image already filled by prepare/copy.
    memory_barrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT);
    if (g.queries) {
        vkCmdResetQueryPool(cmd, g.queries, slot * 2, 2);
        vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, g.queries, slot * 2);
    }
    const bool made = g.backend->Record(cmd); // The chain advances its input index here.
    g.recorded = true;
    if (g.queries) {
        vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, g.queries, slot * 2 + 1);
        g.pending[slot] = made;
    }
    if (made) memory_barrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_READ_BIT);
    return made;
}
void advance() {
    if (!ready() || !g.prepared || !g.recorded) return;
    g.prepared = false; g.recorded = false; // Backend::Record already advanced exactly once.
}
bool gpu_time(double& mean_ms, double& max_ms, uint32_t& count) {
    if (!ready() || !g.samples) return false;
    count = g.samples; mean_ms = g.sum_ms / count; max_ms = g.max_ms;
    g.samples = 0; g.sum_ms = g.max_ms = 0;
    return true;
}
}
#endif
