#pragma once
#include "startup_content.h"
#include <vulkan/vulkan.h>
namespace mkwvk::loading_ui {
inline void submitted(const VkSubmitInfo2& submit,VkResult result) {
    for (uint32_t i=0;i<submit.commandBufferInfoCount;i++)
        content_command_submitted((uintptr_t)submit.pCommandBufferInfos[i].commandBuffer,result==VK_SUCCESS);
}
}
