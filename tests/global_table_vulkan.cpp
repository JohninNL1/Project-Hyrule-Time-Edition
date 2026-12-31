// Execute an Eden compute stage using Oberon's table/push ABI and its original store/atomic descriptors.
#include <vulkan/vulkan.h>
#include "shader_recompiler/backend/spirv/emit_spirv.h"
#include "shader_recompiler/backend/spirv/guest_page_layout.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <vector>
#define OK(op) do { auto status = (op); if (status != VK_SUCCESS) { std::fprintf(stderr,"%s: %d\n",#op,int(status)); return 1; } } while (0)
struct Buffer { VkBuffer buffer{}; VkDeviceMemory memory{}; uint8_t* map{}; uint64_t address{}; };
int main(int argc, char** argv) {
    if (argc != 2) return 1;
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.apiVersion=VK_API_VERSION_1_3;
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo=&app;
    VkInstance instance;
    OK(vkCreateInstance(&ci,nullptr,&instance));
    uint32_t n=0;
    OK(vkEnumeratePhysicalDevices(instance,&n,nullptr));
    std::vector<VkPhysicalDevice> devices(n);
    OK(vkEnumeratePhysicalDevices(instance,&n,devices.data()));
    VkPhysicalDevice gpu{};
    VkPhysicalDeviceVulkan12Features f12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
    VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};features.pNext=&f12;
    uint32_t family=0;
    for (auto d : devices) {
        vkGetPhysicalDeviceFeatures2(d,&features);
        if (!features.features.shaderInt64 || !f12.bufferDeviceAddress || !f12.uniformBufferStandardLayout) continue;
        vkGetPhysicalDeviceQueueFamilyProperties(d,&n,nullptr);
        std::vector<VkQueueFamilyProperties> families(n);
        vkGetPhysicalDeviceQueueFamilyProperties(d,&n,families.data());
        for (family=0;family<n;++family) if (families[family].queueFlags & VK_QUEUE_COMPUTE_BIT) break;
        if (family<n) {gpu=d;break;}
    }
    if (!gpu) {std::puts("No compatible Vulkan compute/BDA device");return 77;}
    float priority=1;
    VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qci.queueFamilyIndex=family;qci.queueCount=1;qci.pQueuePriorities=&priority;
    VkDeviceCreateInfo dc{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};dc.pNext=&features;dc.queueCreateInfoCount=1;dc.pQueueCreateInfos=&qci;
    VkDevice device{};OK(vkCreateDevice(gpu,&dc,nullptr,&device));
    VkQueue queue;vkGetDeviceQueue(device,family,0,&queue);
    VkPhysicalDeviceMemoryProperties props;vkGetPhysicalDeviceMemoryProperties(gpu,&props);
    auto make=[&](Buffer& b,size_t bytes,VkBufferUsageFlags usage) {
        VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};bi.size=bytes;bi.usage=usage|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT;
        OK(vkCreateBuffer(device,&bi,nullptr,&b.buffer));
        VkMemoryRequirements req{};vkGetBufferMemoryRequirements(device,b.buffer,&req);
        VkMemoryAllocateFlagsInfo flags{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};flags.flags=VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
        VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};ai.pNext=&flags;ai.allocationSize=req.size;
        for (;ai.memoryTypeIndex<props.memoryTypeCount;++ai.memoryTypeIndex) {
            const auto need=VK_MEMORY_PROPERTY_HOST_COHERENT_BIT|VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT;
            if ((req.memoryTypeBits & (1u<<ai.memoryTypeIndex)) && (props.memoryTypes[ai.memoryTypeIndex].propertyFlags & need)==need) break;
        }
        if (ai.memoryTypeIndex==props.memoryTypeCount) return 1;
        OK(vkAllocateMemory(device,&ai,nullptr,&b.memory));
        OK(vkBindBufferMemory(device,b.buffer,b.memory,0));
        void* mapped;OK(vkMapMemory(device,b.memory,0,VK_WHOLE_SIZE,0,&mapped));b.map=(uint8_t*)mapped;
        std::memset(mapped,0,bytes);
        VkBufferDeviceAddressInfo addr{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};addr.buffer=b.buffer;b.address=vkGetBufferDeviceAddress(device,&addr);
        return b.address ? 0:1;
    };
    const bool probe = std::strstr(argv[1], "-probe.spv");
    const unsigned diagnostic_bytes = probe ? (4224+128)*4 : 1024;
    Buffer table,backing,other,ubo,result;
    if (make(table,mkwvk::kPageTableEntries*8,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_DST_BIT) ||
        make(backing,8192,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT) || make(other,diagnostic_bytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT) ||
        make(ubo,65536,VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT) || make(result,256,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT)) return 1;
    const uint64_t output=0x410000000ull, input=(1ull<<40)+65536;
    const uint32_t range_out=256, range_in=4096;
    std::memcpy(ubo.map+0x40,&output,8); std::memcpy(ubo.map+0x48,&range_out,4);
    std::memcpy(ubo.map+0x50,&input,8); std::memcpy(ubo.map+0x58,&range_in,4);
    VkDescriptorSetLayoutBinding bindings[4]{};
    for (unsigned i=0;i<4;++i) bindings[i]={i,i?VK_DESCRIPTOR_TYPE_STORAGE_BUFFER:VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};
    VkDescriptorSetLayoutCreateInfo sci{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};sci.bindingCount=4;sci.pBindings=bindings;
    VkDescriptorSetLayout set_layout;OK(vkCreateDescriptorSetLayout(device,&sci,nullptr,&set_layout));
    VkDescriptorPoolSize sizes[2]={{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,3}};
    VkDescriptorPoolCreateInfo pci{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};pci.poolSizeCount=2;pci.pPoolSizes=sizes;pci.maxSets=1;
    VkDescriptorPool pool;OK(vkCreateDescriptorPool(device,&pci,nullptr,&pool));
    VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};alloc.descriptorPool=pool;alloc.descriptorSetCount=1;alloc.pSetLayouts=&set_layout;
    VkDescriptorSet set;OK(vkAllocateDescriptorSets(device,&alloc,&set));
    VkDescriptorBufferInfo buffers[4]={{ubo.buffer,0,65536},{result.buffer,0,256},{backing.buffer,0,4096},{other.buffer,0,diagnostic_bytes}};
    VkWriteDescriptorSet writes[4]{};
    for(unsigned i=0;i<4;++i){auto& w=writes[i];w.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;w.dstSet=set;w.dstBinding=i;w.descriptorCount=1;w.descriptorType=bindings[i].descriptorType;w.pBufferInfo=&buffers[i];}
    vkUpdateDescriptorSets(device,4,writes,0,nullptr);
    constexpr auto offset=Shader::Backend::SPIRV::GUEST_PAGES_PUSH_OFFSET;
    VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT,0,offset+8};
    VkPipelineLayoutCreateInfo li{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};li.setLayoutCount=1;li.pSetLayouts=&set_layout;li.pushConstantRangeCount=1;li.pPushConstantRanges=&range;
    VkPipelineLayout layout;OK(vkCreatePipelineLayout(device,&li,nullptr,&layout));
    std::ifstream in(argv[1],std::ios::binary|std::ios::ate);size_t bytes=in.tellg();std::vector<uint32_t> code(bytes/4);in.seekg(0);in.read((char*)code.data(),bytes);
    VkShaderModuleCreateInfo si{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};si.codeSize=bytes;si.pCode=code.data();VkShaderModule module;OK(vkCreateShaderModule(device,&si,nullptr,&module));
    VkComputePipelineCreateInfo cp{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};cp.layout=layout;cp.stage={VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};cp.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;cp.stage.module=module;cp.stage.pName="main";
    VkPipeline pipe;OK(vkCreateComputePipelines(device,VK_NULL_HANDLE,1,&cp,nullptr,&pipe));
    VkCommandPoolCreateInfo cpi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};cpi.queueFamilyIndex=family;VkCommandPool command_pool;OK(vkCreateCommandPool(device,&cpi,nullptr,&command_pool));
    VkCommandBufferAllocateInfo cai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};cai.commandPool=command_pool;cai.commandBufferCount=1;VkCommandBuffer cmd;OK(vkAllocateCommandBuffers(device,&cai,&cmd));
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};OK(vkBeginCommandBuffer(cmd,&begin));
    // Upload the protected mapping and issue a real global load from a 16-byte element near its end.
    vkCmdUpdateBuffer(cmd,table.buffer,mkwvk::kPS5PageWindows[2].first*8,8,&backing.address);
    const bool compare=std::strstr(argv[1],"execution2");
    const uint64_t bound_page=backing.address+(compare?4096:0);
    vkCmdUpdateBuffer(cmd,table.buffer,(mkwvk::kPS5PageWindows[2].first+16)*8,8,&bound_page);
    uint32_t first[]={1,2,3,4,5};
    std::memcpy(backing.map, first, sizeof first);
    VkMemoryBarrier memory{VK_STRUCTURE_TYPE_MEMORY_BARRIER};memory.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;memory.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&memory,0,nullptr,0,nullptr);
    uint32_t expected[4]={0x15263748,0x52637485,0x293a4b5c,0xa1b2c3d4};
    std::memcpy(backing.map+4080,expected,16);
    vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,layout,0,1,&set,0,nullptr);
    vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipe);
    vkCmdPushConstants(cmd,layout,VK_SHADER_STAGE_COMPUTE_BIT,offset,8,&table.address);vkCmdDispatch(cmd,1,1,1);
    memory.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;memory.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&memory,0,nullptr,0,nullptr);
    OK(vkEndCommandBuffer(cmd));VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};submit.commandBufferCount=1;submit.pCommandBuffers=&cmd;OK(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE));OK(vkQueueWaitIdle(queue));
    const auto* words=(const uint32_t*)result.map;
    const uint32_t want[]={0,0,0,0, 0,0,0,0, 0,0xa1b2,1,0,
        2,3,4,5, 0,0,0,0, 2,3,0,0,
        1,2,3,4, expected[0],expected[1],expected[2],expected[3], 1,2,expected[2],expected[3], 1};
    const auto* diagnostics=(const uint32_t*)other.map;
    const unsigned comparison_word=probe?4224:128;
    if (std::memcmp(words,want,sizeof want) || diagnostics[comparison_word] != unsigned(compare) ||
        (compare && (!diagnostics[0] || diagnostics[comparison_word+1]!=uint32_t(input) ||
                     diagnostics[comparison_word+2]!=uint32_t(input>>32))) ||
        (probe && (diagnostics[4096]!=1 || diagnostics[4128]!=1))) {
        if (probe) std::fprintf(stderr,"probe3968=%u probe4000=%u differences=%u\n",
                               diagnostics[4096],diagnostics[4128],diagnostics[comparison_word]);
        for(unsigned i=0;i<sizeof(want)/4;++i) std::fprintf(stderr,"%08x ",words[i]);
        std::fputs("\nincorrect global loads, descriptor stores or atomic result\n",stderr); return 1;
    }
    vkDestroyCommandPool(device,command_pool,nullptr);vkDestroyPipeline(device,pipe,nullptr);vkDestroyShaderModule(device,module,nullptr);
    vkDestroyPipelineLayout(device,layout,nullptr);vkDestroyDescriptorPool(device,pool,nullptr);vkDestroyDescriptorSetLayout(device,set_layout,nullptr);
    for(auto b:{table,backing,other,ubo,result}){vkUnmapMemory(device,b.memory);vkDestroyBuffer(device,b.buffer,nullptr);vkFreeMemory(device,b.memory,nullptr);}
    vkDestroyDevice(device,nullptr);vkDestroyInstance(instance,nullptr);
    std::puts("PASS: actual global 128/32/U16 loads across a virtual page end, missing pages, descriptor stores and atomic");
}
