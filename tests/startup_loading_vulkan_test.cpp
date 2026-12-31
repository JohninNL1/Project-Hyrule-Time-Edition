// Real Vulkan/ImGui raster of the production native loading draw routine.
#include <vulkan/vulkan.h>
#include "imgui.h"
#include "imgui_internal.h"
#include "backends/imgui_impl_vulkan.h"
#include "startup_loading_draw.h"
#include "startup_loading_asset.h"
#include "../gpu/start_screen.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#define VK_OK(x) do { VkResult r=(x); if(r!=VK_SUCCESS){fprintf(stderr,"Vulkan error %d line %d\n",int(r),__LINE__);return 1;} } while(0)
int main(int argc,char** argv) {
    assert(argc==7);
    const uint32_t w=std::strtoul(argv[1],nullptr,10), h=std::strtoul(argv[2],nullptr,10);
    const double seconds=std::strtod(argv[3],nullptr);
    mkwvk::loading_ui::Artwork artwork;
    assert(mkwvk::loading_ui::read_artwork(argv[4],artwork));
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};app.apiVersion=VK_API_VERSION_1_3;
    VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};ici.pApplicationInfo=&app;
    VkInstance instance;VK_OK(vkCreateInstance(&ici,nullptr,&instance));
    uint32_t n=1;VkPhysicalDevice gpu;VK_OK(vkEnumeratePhysicalDevices(instance,&n,&gpu));assert(n);
    uint32_t qn=0;vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,nullptr);
    std::vector<VkQueueFamilyProperties> families(qn);vkGetPhysicalDeviceQueueFamilyProperties(gpu,&qn,families.data());
    uint32_t family=0;while(family<qn && !(families[family].queueFlags&VK_QUEUE_GRAPHICS_BIT))++family;assert(family<qn);
    const float priority=1;
    VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};qci.queueFamilyIndex=family;qci.queueCount=1;qci.pQueuePriorities=&priority;
    VkPhysicalDeviceVulkan13Features features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};features.dynamicRendering=VK_TRUE;features.synchronization2=VK_TRUE;
    VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};dci.pNext=&features;dci.queueCreateInfoCount=1;dci.pQueueCreateInfos=&qci;
    VkDevice device;VK_OK(vkCreateDevice(gpu,&dci,nullptr,&device));VkQueue queue;vkGetDeviceQueue(device,family,0,&queue);
    VkPhysicalDeviceMemoryProperties memories;vkGetPhysicalDeviceMemoryProperties(gpu,&memories);
    const auto type=[&](uint32_t bits,VkMemoryPropertyFlags flags){for(uint32_t i=0;i<memories.memoryTypeCount;i++)if((bits&(1u<<i))&&(memories.memoryTypes[i].propertyFlags&flags)==flags)return i;std::abort();};
    VkFormat format=VK_FORMAT_R8G8B8A8_UNORM;
    VkImageCreateInfo image_info{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};image_info.imageType=VK_IMAGE_TYPE_2D;image_info.format=format;image_info.extent={w,h,1};image_info.mipLevels=image_info.arrayLayers=1;image_info.samples=VK_SAMPLE_COUNT_1_BIT;image_info.tiling=VK_IMAGE_TILING_OPTIMAL;image_info.usage=VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    VkImage image;VK_OK(vkCreateImage(device,&image_info,nullptr,&image));
    VkMemoryRequirements req;vkGetImageMemoryRequirements(device,image,&req);
    VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};alloc.allocationSize=req.size;alloc.memoryTypeIndex=type(req.memoryTypeBits,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    VkDeviceMemory memory;VK_OK(vkAllocateMemory(device,&alloc,nullptr,&memory));VK_OK(vkBindImageMemory(device,image,memory,0));
    VkImageViewCreateInfo vci{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};vci.image=image;vci.viewType=VK_IMAGE_VIEW_TYPE_2D;vci.format=format;vci.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
    VkImageView view;VK_OK(vkCreateImageView(device,&vci,nullptr,&view));
    VkBufferCreateInfo bci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};bci.size=uint64_t(w)*h*4;bci.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    VkBuffer buffer;VK_OK(vkCreateBuffer(device,&bci,nullptr,&buffer));vkGetBufferMemoryRequirements(device,buffer,&req);
    alloc.allocationSize=req.size;alloc.memoryTypeIndex=type(req.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VkDeviceMemory readback;VK_OK(vkAllocateMemory(device,&alloc,nullptr,&readback));VK_OK(vkBindBufferMemory(device,buffer,readback,0));
    VkCommandPoolCreateInfo pci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};pci.queueFamilyIndex=family;
    VkCommandPool pool;VK_OK(vkCreateCommandPool(device,&pci,nullptr,&pool));
    VkCommandBufferAllocateInfo cai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};cai.commandPool=pool;cai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;cai.commandBufferCount=1;
    VkCommandBuffer cmd;VK_OK(vkAllocateCommandBuffers(device,&cai,&cmd));
    IMGUI_CHECKVERSION();ImGui::CreateContext();
    ImGuiIO& io=ImGui::GetIO();io.IniFilename=io.LogFilename=nullptr;io.DisplaySize=ImVec2(float(w),float(h));io.DeltaTime=1.f/60;io.Fonts->AddFontDefault();
    ImGui_ImplVulkan_InitInfo ii{};ii.ApiVersion=VK_API_VERSION_1_3;ii.Instance=instance;ii.PhysicalDevice=gpu;ii.Device=device;ii.QueueFamily=family;ii.Queue=queue;ii.DescriptorPoolSize=16;ii.MinImageCount=2;ii.ImageCount=3;ii.UseDynamicRendering=true;
    ii.PipelineInfoMain.PipelineRenderingCreateInfo.sType=VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO;ii.PipelineInfoMain.PipelineRenderingCreateInfo.colorAttachmentCount=1;ii.PipelineInfoMain.PipelineRenderingCreateInfo.pColorAttachmentFormats=&format;
    assert(ImGui_ImplVulkan_Init(&ii));
    auto* texture=IM_NEW(ImTextureData)();texture->Create(ImTextureFormat_RGBA32,int(artwork.width),int(artwork.height));std::memcpy(texture->GetPixels(),artwork.rgba.data(),artwork.rgba.size());texture->UseColors=true;ImGui::RegisterUserTexture(texture);
    ImGui_ImplVulkan_NewFrame();ImGui::NewFrame();
    const char* error=std::strcmp(argv[6],"error")==0 ? "Prepared cache is missing. Rebuild this package on your PC." : nullptr;
    if(std::strncmp(argv[6],"start",5)==0)mkwvk::loading_ui::draw_start(ImGui::GetBackgroundDrawList(),float(w),float(h),seconds,texture->GetTexRef(),float(artwork.width),float(artwork.height),std::strcmp(argv[6],"start-error")==0?"Prepared cache is missing. Rebuild this package on your PC.":nullptr);
    else if(std::strcmp(argv[6],"spinner")==0)mkwvk::loading_ui::draw_spinner(ImGui::GetBackgroundDrawList(),float(w),float(h),seconds);
    else mkwvk::loading_ui::draw(ImGui::GetBackgroundDrawList(),float(w),float(h),seconds,texture->GetTexRef(),float(artwork.width),float(artwork.height),error);
    ImGui::Render();
    // Texture upload uses the fixture's queue before recording the independent output command buffer.
    if(ImGui::GetDrawData()->Textures)for(ImTextureData* t:*ImGui::GetDrawData()->Textures)if(t->Status!=ImTextureStatus_OK)ImGui_ImplVulkan_UpdateTexture(t);
    ImGui::GetDrawData()->Textures=nullptr;
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};VK_OK(vkBeginCommandBuffer(cmd,&begin));
    const auto barrier=[&](VkImageLayout old_layout,VkImageLayout next,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkAccessFlags access_src,VkAccessFlags access_dst){VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};b.srcAccessMask=access_src;b.dstAccessMask=access_dst;b.oldLayout=old_layout;b.newLayout=next;b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;b.image=image;b.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};vkCmdPipelineBarrier(cmd,src,dst,0,0,nullptr,0,nullptr,1,&b);};
    barrier(VK_IMAGE_LAYOUT_UNDEFINED,VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,0,VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT);
    VkRenderingAttachmentInfo color{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};color.imageView=view;color.imageLayout=VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;color.loadOp=VK_ATTACHMENT_LOAD_OP_CLEAR;color.storeOp=VK_ATTACHMENT_STORE_OP_STORE;color.clearValue.color={{0,0,0,1}};
    VkRenderingInfo rendering{VK_STRUCTURE_TYPE_RENDERING_INFO};rendering.renderArea={{0,0},{w,h}};rendering.layerCount=1;rendering.colorAttachmentCount=1;rendering.pColorAttachments=&color;
    vkCmdBeginRendering(cmd,&rendering);ImGui_ImplVulkan_RenderDrawData(ImGui::GetDrawData(),cmd);vkCmdEndRendering(cmd);
    barrier(VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,VK_ACCESS_TRANSFER_READ_BIT);
    VkBufferImageCopy copy{};copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={w,h,1};vkCmdCopyImageToBuffer(cmd,image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,buffer,1,&copy);
    VkMemoryBarrier host_barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};host_barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;host_barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host_barrier,0,nullptr,0,nullptr);
    VK_OK(vkEndCommandBuffer(cmd));VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};submit.commandBufferCount=1;submit.pCommandBuffers=&cmd;VK_OK(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE));VK_OK(vkQueueWaitIdle(queue));
    void* pixels;VK_OK(vkMapMemory(device,readback,0,VK_WHOLE_SIZE,0,&pixels));FILE* output=std::fopen(argv[5],"wb");assert(output);assert(std::fwrite(pixels,1,size_t(w)*h*4,output)==size_t(w)*h*4);std::fclose(output);vkUnmapMemory(device,readback);
    ImGui_ImplVulkan_Shutdown();ImGui::DestroyContext();
    vkDestroyCommandPool(device,pool,nullptr);vkDestroyBuffer(device,buffer,nullptr);vkFreeMemory(device,readback,nullptr);vkDestroyImageView(device,view,nullptr);vkDestroyImage(device,image,nullptr);vkFreeMemory(device,memory,nullptr);vkDestroyDevice(device,nullptr);vkDestroyInstance(instance,nullptr);
    std::printf("PASS: native Vulkan loading raster %ux%u phase %.4f\n",w,h,seconds);
}
