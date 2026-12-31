// Vulkan commands isolated from the title renderer; no console Vulkan loader import.
#pragma once
#ifndef VK_NO_PROTOTYPES
#define VK_NO_PROTOTYPES
#endif
#include <vulkan/vulkan.h>
#ifndef VMA_STATIC_VULKAN_FUNCTIONS
#define VMA_STATIC_VULKAN_FUNCTIONS 0
#endif
#ifndef VMA_DYNAMIC_VULKAN_FUNCTIONS
#define VMA_DYNAMIC_VULKAN_FUNCTIONS 1
#endif
#define PS5_LOSSLESS_INSTANCE_FUNCTIONS(X) \
 X(vkGetPhysicalDeviceMemoryProperties) X(vkGetPhysicalDeviceProperties) \
 X(vkGetPhysicalDeviceFormatProperties) X(vkGetPhysicalDeviceFeatures2) \
 X(vkGetPhysicalDeviceMemoryProperties2)
#define PS5_LOSSLESS_DEVICE_FUNCTIONS(X) \
 X(vkAllocateDescriptorSets) X(vkAllocateMemory) X(vkBindBufferMemory) X(vkBindImageMemory) \
 X(vkBindBufferMemory2) X(vkBindImageMemory2) X(vkGetBufferMemoryRequirements2) X(vkGetImageMemoryRequirements2) \
 X(vkCmdBindDescriptorSets) X(vkCmdBindPipeline) X(vkCmdClearColorImage) X(vkCmdCopyBuffer) X(vkCmdDispatch) \
 X(vkCmdPipelineBarrier) X(vkCmdWriteTimestamp) X(vkCmdResetQueryPool) \
 X(vkCreateBuffer) X(vkCreateComputePipelines) X(vkCreateDescriptorPool) X(vkCreateDescriptorSetLayout) \
 X(vkCreateImage) X(vkCreateImageView) X(vkCreatePipelineLayout) X(vkCreateSampler) \
 X(vkCreateShaderModule) X(vkCreateQueryPool) X(vkDestroyBuffer) X(vkDestroyDescriptorPool) \
 X(vkDestroyDescriptorSetLayout) X(vkDestroyImage) X(vkDestroyImageView) X(vkDestroyPipeline) \
 X(vkDestroyPipelineLayout) X(vkDestroySampler) X(vkDestroyShaderModule) X(vkDestroyQueryPool) \
 X(vkFreeMemory) X(vkGetBufferMemoryRequirements) X(vkGetImageMemoryRequirements) \
 X(vkMapMemory) X(vkUnmapMemory) X(vkFlushMappedMemoryRanges) X(vkInvalidateMappedMemoryRanges) \
 X(vkUpdateDescriptorSets) X(vkGetQueryPoolResults)
namespace mkwvk::lossless::vk {
#define PS5_LOSSLESS_DECLARE(name) extern PFN_##name name;
PS5_LOSSLESS_INSTANCE_FUNCTIONS(PS5_LOSSLESS_DECLARE)
PS5_LOSSLESS_DEVICE_FUNCTIONS(PS5_LOSSLESS_DECLARE)
#undef PS5_LOSSLESS_DECLARE
bool load(VkInstance instance, VkDevice device, PFN_vkGetInstanceProcAddr gipa,
          PFN_vkGetDeviceProcAddr gdpa, const char** missing);
}
#ifdef PS5_LOSSLESS_SOURCE
using namespace mkwvk::lossless::vk;
#endif
