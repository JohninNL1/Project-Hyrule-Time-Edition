"""A rejected copy must consume acquisition without presenting or reusing an unsignalled fence."""
from pathlib import Path
import subprocess,tempfile,os
ROOT=Path(__file__).resolve().parents[1]
def main():
    header=ROOT/'gpu/vk/startup_present.h'
    assert header.exists(),'failed startup submit has no acquisition-consumption recovery'
    source=r'''
#include <vulkan/vulkan.h>
#include "startup_present.h"
#include <cassert>
#include <vector>
static int failures=0;
static VkResult VKAPI_CALL reject(VkQueue,uint32_t,const VkSubmitInfo2*,VkFence) { ++failures; return VK_ERROR_OUT_OF_HOST_MEMORY; }
int main() {
 VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};app.apiVersion=VK_API_VERSION_1_3;
 VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};ci.pApplicationInfo=&app;VkInstance instance;
 assert(vkCreateInstance(&ci,nullptr,&instance)==VK_SUCCESS);
 uint32_t n=1;VkPhysicalDevice gpu;assert(vkEnumeratePhysicalDevices(instance,&n,&gpu)==VK_SUCCESS && n);
 uint32_t count=0;vkGetPhysicalDeviceQueueFamilyProperties(gpu,&count,nullptr);std::vector<VkQueueFamilyProperties> families(count);vkGetPhysicalDeviceQueueFamilyProperties(gpu,&count,families.data());
 uint32_t family=0;while(family<count && !(families[family].queueFlags&VK_QUEUE_GRAPHICS_BIT))++family;assert(family<count);
 float priority=1;VkDeviceQueueCreateInfo q{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};q.queueFamilyIndex=family;q.queueCount=1;q.pQueuePriorities=&priority;
 VkPhysicalDeviceVulkan13Features feature{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};feature.synchronization2=VK_TRUE;
 VkDeviceCreateInfo d{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};d.pNext=&feature;d.queueCreateInfoCount=1;d.pQueueCreateInfos=&q;
 VkDevice device;assert(vkCreateDevice(gpu,&d,nullptr,&device)==VK_SUCCESS);VkQueue queue;vkGetDeviceQueue(device,family,0,&queue);
 VkSemaphoreCreateInfo si{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};VkSemaphore acquired;assert(vkCreateSemaphore(device,&si,nullptr,&acquired)==VK_SUCCESS);
 VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};VkFence done;assert(vkCreateFence(device,&fi,nullptr,&done)==VK_SUCCESS);
 // Stand in for a successful WSI acquire: queue a binary semaphore signal.
 VkSemaphoreSubmitInfo signal{VK_STRUCTURE_TYPE_SEMAPHORE_SUBMIT_INFO};signal.semaphore=acquired;signal.stageMask=VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
 VkSubmitInfo2 submit{VK_STRUCTURE_TYPE_SUBMIT_INFO_2};submit.signalSemaphoreInfoCount=1;submit.pSignalSemaphoreInfos=&signal;
 assert(vkQueueSubmit2(queue,1,&submit,VK_NULL_HANDLE)==VK_SUCCESS);
 // Failure is reported unchanged, and the same fence remains available to a successful retry.
 assert(mkwvk::loading_ui::consume_failed_acquisition(reject,queue,acquired,done)==VK_ERROR_OUT_OF_HOST_MEMORY && failures==1);
 assert(mkwvk::loading_ui::consume_failed_acquisition(vkQueueSubmit2,queue,acquired,done)==VK_SUCCESS);
 assert(vkWaitForFences(device,1,&done,VK_TRUE,1000000000)==VK_SUCCESS);
 // A second signal/consume proves the binary semaphore was consumed, not left signalled.
 assert(vkResetFences(device,1,&done)==VK_SUCCESS);
 assert(vkQueueSubmit2(queue,1,&submit,VK_NULL_HANDLE)==VK_SUCCESS);
 assert(mkwvk::loading_ui::consume_failed_acquisition(vkQueueSubmit2,queue,acquired,done)==VK_SUCCESS);
 assert(vkWaitForFences(device,1,&done,VK_TRUE,1000000000)==VK_SUCCESS);
 vkDestroyFence(device,done,nullptr);vkDestroySemaphore(device,acquired,nullptr);vkDestroyDevice(device,nullptr);vkDestroyInstance(instance,nullptr);
}'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);c=d/'recovery.cpp';c.write_text(source);exe=d/'recovery'
        subprocess.run(['c++','-std=c++17','-I'+str(ROOT/'gpu/vk'),'-I'+str(ROOT/'deps/cpm/vulkanheaders/v1.4.345/include'),str(c),'-Wl,-l:libvulkan.so.1','-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True,env=dict(os.environ,VK_ICD_FILENAMES='/usr/share/vulkan/icd.d/lvp_icd.json'))
    print('PASS: real Vulkan failed-submit acquisition recovery, rejected retry, reusable fence and semaphore')
if __name__=='__main__':main()
