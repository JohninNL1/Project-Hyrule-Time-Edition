// Native spatial FSR1 output. The renderer owns submission, pacing and presentation.
#pragma once
#if defined(__PROSPERO__) || defined(HYRULE_OFFLINE_DRIVER)
#ifndef VK_NO_PROTOTYPES
#define VK_NO_PROTOTYPES
#endif
#include <vulkan/vulkan.h>
#include <cstdint>
namespace mkwvk::fsr1 {
// Makes one of the two pipelines in place of the driver's own call: the renderer takes them from the PC's pack (host_kernel.h),
// so that the first upscaled present compiles nothing. Null: vkCreateComputePipelines.
using PipelineMaker = VkResult (*)(const VkComputePipelineCreateInfo* info, VkPipeline* pipeline);
bool init(VkInstance instance, VkPhysicalDevice physical, VkDevice device,
          uint32_t input_width, uint32_t input_height, uint32_t output_width, uint32_t output_height,
          PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa, uint32_t slots,
          VkFormat presentation_format = VK_FORMAT_R8G8B8A8_SRGB, PipelineMaker make = nullptr);
// Caller drains all GPU work using this module before resize/shutdown.
void shutdown();
bool ready();
void prepare(VkCommandBuffer cmd); // input becomes GENERAL, transfer writable
// Blit linear source colours into this image: the preferred SRGB format encodes
// once on transfer. Raw buffer copies must already contain the image's encoding.
// A compatible UNORM view supplies perceptual taps; unsupported devices retain
// the old linear UNORM input/software transfer path. Alpha is ignored.
VkImage input_image();
// slot's previous submission has completed; phase 0/1 distinguishes two upscales.
// sharpness [0,1]: 0 bypasses sharpening, 1 is strongest. Non-finite values reject.
bool record(VkCommandBuffer cmd, uint32_t slot, uint32_t phase, float sharpness);
VkImage output_image();           // RGBA8_UNORM, linear RGB, opaque; GENERAL transfer readable
VkImageView output_view(); // sampled linear RGB; compute-read and transfer-read visible
// Final SDR transfer: source is linear GENERAL (FSR1 or its optional CRT result),
// destination is TRANSFER_DST_OPTIMAL in the format supplied to init(). Encodes
// exactly once for SRGB surfaces and nonlinear UNORM surfaces alike.
bool present(VkCommandBuffer cmd, VkImage source, VkImage destination, VkRect2D rect);
bool gpu_time(double& mean_ms, double& max_ms, uint32_t& count);
}
#endif
