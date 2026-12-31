// Optional Lossless colour-history frame generation. The renderer owns the pacing and presents.
#pragma once
#ifdef __PROSPERO__
#ifndef VK_NO_PROTOTYPES
#define VK_NO_PROTOTYPES
#endif
#include <vulkan/vulkan.h>
#include <cstdint>

namespace mkwvk::lossless {
bool init(VkInstance instance, VkPhysicalDevice physical, VkDevice device, uint32_t w, uint32_t h,
          PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa, uint32_t slots);
// Caller waits for all work using this backend before shutdown.
void shutdown();
bool ready();
void prepare(VkCommandBuffer cmd); // current colour becomes GENERAL, ready for transfer writes
VkImage frame_image();
// slot is the renderer submission slot whose previous work has completed.
bool record(VkCommandBuffer cmd, bool reset, uint32_t slot);
VkImage output_image(); // GENERAL, compute writes made visible to transfer reads
bool gpu_time(double& mean_ms, double& max_ms, uint32_t& count);
void advance();
}
#endif
