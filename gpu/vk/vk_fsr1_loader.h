// Independent Vulkan function table for spatial upscaling. No Vulkan loader import.
#pragma once
#ifndef VK_NO_PROTOTYPES
#define VK_NO_PROTOTYPES
#endif
#include <vulkan/vulkan.h>
#define PS5_FSR1_INSTANCE_FUNCTIONS(X) \
 X(vkGetPhysicalDeviceMemoryProperties) X(vkGetPhysicalDeviceProperties) X(vkGetPhysicalDeviceFormatProperties) X(vkGetPhysicalDeviceImageFormatProperties)
#define PS5_FSR1_DEVICE_FUNCTIONS(X) \
 X(vkCreateImage) X(vkDestroyImage) X(vkGetImageMemoryRequirements) X(vkAllocateMemory) X(vkFreeMemory) \
 X(vkBindImageMemory) X(vkCreateImageView) X(vkDestroyImageView) X(vkCreateSampler) X(vkDestroySampler) \
 X(vkCreateShaderModule) X(vkDestroyShaderModule) X(vkCreateDescriptorSetLayout) X(vkDestroyDescriptorSetLayout) \
 X(vkCreatePipelineLayout) X(vkDestroyPipelineLayout) X(vkCreateComputePipelines) X(vkDestroyPipeline) \
 X(vkCreateDescriptorPool) X(vkDestroyDescriptorPool) X(vkAllocateDescriptorSets) X(vkUpdateDescriptorSets) \
 X(vkCmdBlitImage) X(vkCmdCopyImage) X(vkCmdPipelineBarrier) X(vkCmdBindPipeline) X(vkCmdBindDescriptorSets) X(vkCmdPushConstants) X(vkCmdDispatch) \
 X(vkCreateQueryPool) X(vkDestroyQueryPool) X(vkGetQueryPoolResults) X(vkCmdWriteTimestamp) X(vkCmdResetQueryPool)
namespace mkwvk::fsr1::vk {
#define PS5_FSR1_DECLARE(name) extern PFN_##name name;
PS5_FSR1_INSTANCE_FUNCTIONS(PS5_FSR1_DECLARE)
PS5_FSR1_DEVICE_FUNCTIONS(PS5_FSR1_DECLARE)
#undef PS5_FSR1_DECLARE
bool load(VkInstance instance, VkDevice device, PFN_vkGetInstanceProcAddr gipa,
          PFN_vkGetDeviceProcAddr gdpa, const char** missing);
}
