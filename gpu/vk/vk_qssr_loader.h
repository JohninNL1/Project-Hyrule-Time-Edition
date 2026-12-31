// The shared QSSR bridge and the image exporter call Vulkan by name. The names are the renderer's loaded pointers (vk_loader.h), as for
// PS5_MihawkGen, and these four more. vk_qssr_ps5.cpp loads them; only the last is ever called (the bridge's own images and submits are not used).
#pragma once

#include "vk_loader.h"

#define QSSR_DEVICE_FUNCTIONS(X) X(vkQueueSubmit) X(vkResetCommandBuffer) X(vkFreeCommandBuffers) X(vkGetDescriptorEXT)
namespace mkwvk::qssr_vk {
#define QSSR_DECLARE(f) extern PFN_##f f;
QSSR_DEVICE_FUNCTIONS(QSSR_DECLARE)
#undef QSSR_DECLARE
}  // namespace mkwvk::qssr_vk
using namespace mkwvk::qssr_vk;
