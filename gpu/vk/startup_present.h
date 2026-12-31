#pragma once
#include <vulkan/vulkan.h>
namespace mkwvk::loading_ui {
// After a rejected copy submit the acquire signal still belongs to WSI. Consume it on the
// same queue before retiring/retrying the swapchain; never destroy a possibly pending semaphore.
inline VkResult consume_failed_acquisition(PFN_vkQueueSubmit2 submit,VkQueue queue,VkSemaphore acquired,VkFence done) {
    VkSemaphoreSubmitInfo wait{VK_STRUCTURE_TYPE_SEMAPHORE_SUBMIT_INFO};
    wait.semaphore=acquired; wait.stageMask=VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    VkSubmitInfo2 recovery{VK_STRUCTURE_TYPE_SUBMIT_INFO_2};
    recovery.waitSemaphoreInfoCount=1; recovery.pWaitSemaphoreInfos=&wait;
    return submit(queue,1,&recovery,done);
}
}
