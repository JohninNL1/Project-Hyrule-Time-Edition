// The production Lossless wrapper on real Vulkan; private shader packs never enter this tree.
#include <vulkan/vulkan.h>
#include "vk_lossless.h"
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
namespace mkwvk { void logf(const char* fmt, ...) { const char* tag="lossless";
    std::fprintf(stderr, "[%s] ", tag); va_list ap; va_start(ap, fmt); std::vfprintf(stderr, fmt, ap); va_end(ap);
    std::fputc('\n', stderr);
} }
namespace {
constexpr uint32_t W=160,H=96;
int images=0,memories=0,modules=0,descriptor_calls=0,image_calls=0,descriptor_writes=0;
bool fail_images=false,fail_queries=false,missing_entry=false,fail_descriptors=false,fail_memory=false,fail_modules=false;
VKAPI_ATTR VkResult VKAPI_CALL create_image(VkDevice d,const VkImageCreateInfo* ci,const VkAllocationCallbacks* a,VkImage* out) {
    if (++image_calls==3 && fail_images) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    VkResult r=vkCreateImage(d,ci,a,out); if (r==VK_SUCCESS) ++images; return r;
}
VKAPI_ATTR void VKAPI_CALL destroy_image(VkDevice d,VkImage i,const VkAllocationCallbacks* a) {
    if (i) --images; vkDestroyImage(d,i,a);
}
VKAPI_ATTR VkResult VKAPI_CALL allocate(VkDevice d,const VkMemoryAllocateInfo* ai,const VkAllocationCallbacks* a,VkDeviceMemory* out) {
    if (fail_memory) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    VkResult r=vkAllocateMemory(d,ai,a,out); if (r==VK_SUCCESS) ++memories; return r;
}
VKAPI_ATTR void VKAPI_CALL free_memory(VkDevice d,VkDeviceMemory m,const VkAllocationCallbacks* a) {
    if (m) --memories; vkFreeMemory(d,m,a);
}
VKAPI_ATTR VkResult VKAPI_CALL create_queries(VkDevice d,const VkQueryPoolCreateInfo* ci,const VkAllocationCallbacks* a,VkQueryPool* out) {
    return fail_queries ? VK_ERROR_OUT_OF_DEVICE_MEMORY : vkCreateQueryPool(d,ci,a,out);
}
VKAPI_ATTR VkResult VKAPI_CALL allocate_descriptors(VkDevice d,const VkDescriptorSetAllocateInfo* ci,VkDescriptorSet* out) {
    ++descriptor_calls;
    return fail_descriptors ? VK_ERROR_OUT_OF_POOL_MEMORY : vkAllocateDescriptorSets(d,ci,out);
}
VKAPI_ATTR VkResult VKAPI_CALL create_module(VkDevice d,const VkShaderModuleCreateInfo* ci,const VkAllocationCallbacks* a,VkShaderModule* out) {
    if (fail_modules) return VK_ERROR_OUT_OF_HOST_MEMORY;
    VkResult r=vkCreateShaderModule(d,ci,a,out); if (r==VK_SUCCESS) ++modules; return r;
}
VKAPI_ATTR void VKAPI_CALL destroy_module(VkDevice d,VkShaderModule m,const VkAllocationCallbacks* a) {
    if (m) --modules; vkDestroyShaderModule(d,m,a);
}
VKAPI_ATTR void VKAPI_CALL update_descriptors(VkDevice d,uint32_t n,const VkWriteDescriptorSet* writes,uint32_t copies,const VkCopyDescriptorSet* copy) {
    ++descriptor_writes; vkUpdateDescriptorSets(d,n,writes,copies,copy);
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL device_proc(VkDevice d,const char* name) {
    if (missing_entry && !std::strcmp(name,"vkAllocateMemory")) return nullptr;
#define HOOK(n,f) if (!std::strcmp(name,n)) return reinterpret_cast<PFN_vkVoidFunction>(f)
    HOOK("vkCreateImage",create_image); HOOK("vkDestroyImage",destroy_image);
    HOOK("vkAllocateMemory",allocate); HOOK("vkFreeMemory",free_memory);
    HOOK("vkUpdateDescriptorSets",update_descriptors); HOOK("vkCreateQueryPool",create_queries); HOOK("vkAllocateDescriptorSets",allocate_descriptors);
    HOOK("vkCreateShaderModule",create_module); HOOK("vkDestroyShaderModule",destroy_module);
#undef HOOK
    return vkGetDeviceProcAddr(d,name);
}
void write_file(const std::string& path,const std::vector<uint32_t>& data) {
    FILE* file=std::fopen(path.c_str(),"wb"); assert(file);
    assert(std::fwrite(data.data(),4,data.size(),file)==data.size()); std::fclose(file);
}
std::vector<uint32_t> synthetic_pack() {
    // Structurally complete module, used only to reach pack-level duplicate/missing/trailing checks.
    std::vector<uint32_t> module{0x07230203,0x00010300,0,8,0,
        0x00020011,1,0x0003000e,0,1,0x0005000f,5,1,0x6e69616d,0,
        0x00050036,2,1,0,3,0x00010038};
    std::vector<uint32_t> data{0x4746534c,0x31565053,25}; // LSFGSPV1
    for (uint32_t i=0;i<25;++i) {
        data.push_back(i<2 ? 255+i : 278+i); data.push_back(module.size());
        data.insert(data.end(),module.begin(),module.end());
    }
    return data;
}
}
int main(int argc,char** argv) {
    assert(argc==3);
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.apiVersion=VK_API_VERSION_1_2;
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo=&app;
    VkInstance inst{}; assert(vkCreateInstance(&ci,nullptr,&inst)==VK_SUCCESS);
    uint32_t n=1; VkPhysicalDevice pd{}; assert(vkEnumeratePhysicalDevices(inst,&n,&pd)==VK_SUCCESS);
    float priority=1; VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qi.queueFamilyIndex=0; qi.queueCount=1; qi.pQueuePriorities=&priority;
    VkPhysicalDeviceVulkan12Features fp16{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES}; fp16.shaderFloat16=VK_TRUE;
    VkPhysicalDeviceFeatures enabled{}; enabled.shaderStorageImageExtendedFormats=VK_TRUE;
    enabled.shaderStorageImageWriteWithoutFormat=VK_TRUE;
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO}; di.queueCreateInfoCount=1; di.pQueueCreateInfos=&qi;
    di.pNext=&fp16; di.pEnabledFeatures=&enabled;
    VkDevice dev{}; assert(vkCreateDevice(pd,&di,nullptr,&dev)==VK_SUCCESS);
    auto init=[&](uint32_t slots=6) { return mkwvk::lossless::init(inst,pd,dev,W,H,vkGetInstanceProcAddr,device_proc,slots); };
    auto empty=[] { assert(!mkwvk::lossless::ready() && !mkwvk::lossless::frame_image() && !mkwvk::lossless::output_image());
                    assert(images==0 && memories==0 && modules==0 && "failed init or shutdown leaked GPU allocations"); };
    setenv("RX_VK_LOSSLESS_PACK", "/definitely/missing/lossless.spvpack", 1);
    assert(!init()); empty();
    assert(!init(0) && !init(9)); empty();
    assert(!mkwvk::lossless::init(inst,pd,dev,W,H,nullptr,device_proc,6)); empty();
    assert(!mkwvk::lossless::record(VK_NULL_HANDLE,false,0)); mkwvk::lossless::prepare(VK_NULL_HANDLE); mkwvk::lossless::advance();
    if (!std::strcmp(argv[1],"invalid")) {
        const std::string path=std::string(argv[2])+"/invalid.spvpack";
        auto bad=[&](std::vector<uint32_t> words) {
            write_file(path,words); setenv("RX_VK_LOSSLESS_PACK",path.c_str(),1);
            assert(!init()); empty(); assert(!image_calls && !descriptor_calls && "invalid pack created GPU resources");
        };
        bad({}); bad({1,2,3}); bad(synthetic_pack());
        auto p=synthetic_pack(); p[2]=24; bad(p);
        p=synthetic_pack(); p[3]=999; bad(p);
        p=synthetic_pack(); p[4]=0xffffffff; bad(p);
        p=synthetic_pack(); p[5]=0; bad(p);
        p=synthetic_pack(); p[10]=0; bad(p); // zero-length instruction
        p=synthetic_pack(); p.back()=0xffff0038; bad(p); // malformed final instruction after OpFunction
        p=synthetic_pack(); p.resize(p.size()-1); bad(p);
        p=synthetic_pack(); const size_t stride=p[4]+2; p[3+stride]=255; bad(p);
        p=synthetic_pack(); p.push_back(1); bad(p);
        mkwvk::lossless::shutdown(); empty();
        vkDestroyDevice(dev,nullptr); vkDestroyInstance(inst,nullptr);
        std::puts("Lossless wrapper: invalid arguments, missing/corrupt/duplicate/truncated packs allocate no GPU resources"); return 0;
    }
    // Changing only SPIR-V's generator metadata preserves structure and byte size.
    // The pinned runtime must still reject it before Vulkan sees any unknown module.
    FILE* original=std::fopen(argv[2],"rb"); assert(original);
    assert(!std::fseek(original,0,SEEK_END)); const long pack_bytes=std::ftell(original);
    assert(pack_bytes>32 && !(pack_bytes%4)); std::rewind(original);
    std::vector<uint32_t> altered(static_cast<size_t>(pack_bytes)/4);
    assert(std::fread(altered.data(),4,altered.size(),original)==altered.size()); std::fclose(original);
    altered[7]^=1;
    const std::string tampered=std::string(argv[2])+".tampered";
    write_file(tampered,altered); setenv("RX_VK_LOSSLESS_PACK",tampered.c_str(),1);
    assert(!init()); empty(); assert(!image_calls && !descriptor_calls); std::remove(tampered.c_str());
    setenv("RX_VK_LOSSLESS_PACK", argv[2], 1);
    missing_entry=true; assert(!init()); empty(); missing_entry=false;
    fail_modules=true; assert(!init()); empty(); fail_modules=false;
    fail_memory=true; assert(!init()); empty(); fail_memory=false;
    fail_images=true; image_calls=0; assert(!init()); empty(); fail_images=false;
    fail_descriptors=true; assert(!init()); empty(); fail_descriptors=false;
    assert(init());
    VkQueue queue{}; vkGetDeviceQueue(dev,0,0,&queue);
    VkCommandPoolCreateInfo pci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    VkCommandPool pool{}; assert(vkCreateCommandPool(dev,&pci,nullptr,&pool)==VK_SUCCESS);
    VkCommandBufferAllocateInfo cai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    cai.commandPool=pool; cai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY; cai.commandBufferCount=1;
    VkCommandBuffer cmd{}; assert(vkAllocateCommandBuffers(dev,&cai,&cmd)==VK_SUCCESS);
    VkBufferCreateInfo bci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bci.size=W*H*4*6; bci.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    VkBuffer readback{}; assert(vkCreateBuffer(dev,&bci,nullptr,&readback)==VK_SUCCESS);
    VkMemoryRequirements req{}; vkGetBufferMemoryRequirements(dev,readback,&req);
    VkPhysicalDeviceMemoryProperties mp{}; vkGetPhysicalDeviceMemoryProperties(pd,&mp);
    uint32_t mt=~0u;
    for (uint32_t i=0;i<mp.memoryTypeCount;++i)
        if ((req.memoryTypeBits&(1u<<i)) && (mp.memoryTypes[i].propertyFlags&6)==6) { mt=i; break; }
    assert(mt!=~0u);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize=req.size; ai.memoryTypeIndex=mt;
    VkDeviceMemory memory{}; assert(vkAllocateMemory(dev,&ai,nullptr,&memory)==VK_SUCCESS);
    assert(vkBindBufferMemory(dev,readback,memory,0)==VK_SUCCESS);
    void* mapped{}; assert(vkMapMemory(dev,memory,0,VK_WHOLE_SIZE,0,&mapped)==VK_SUCCESS);
    // Separate upload allocation lets a moving scene exercise optical flow on real pixels.
    VkBufferCreateInfo uci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; uci.size=W*H*4; uci.usage=VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
    VkBuffer upload{}; assert(vkCreateBuffer(dev,&uci,nullptr,&upload)==VK_SUCCESS);
    VkMemoryRequirements ureq{}; vkGetBufferMemoryRequirements(dev,upload,&ureq);
    uint32_t umt=~0u;
    for (uint32_t i=0;i<mp.memoryTypeCount;++i)
        if ((ureq.memoryTypeBits&(1u<<i)) && (mp.memoryTypes[i].propertyFlags&6)==6) { umt=i; break; }
    assert(umt!=~0u); ai.allocationSize=ureq.size; ai.memoryTypeIndex=umt;
    VkDeviceMemory umemory{}; assert(vkAllocateMemory(dev,&ai,nullptr,&umemory)==VK_SUCCESS);
    assert(vkBindBufferMemory(dev,upload,umemory,0)==VK_SUCCESS);
    void* uploaded{}; assert(vkMapMemory(dev,umemory,0,VK_WHOLE_SIZE,0,&uploaded)==VK_SUCCESS);
    const int initial_writes=descriptor_writes;
    auto frame=[&](bool reset,uint32_t slot,bool want,float r,float green,float b,bool exact=true,
                   const std::vector<uint8_t>* pattern=nullptr) {
        assert(vkResetCommandPool(dev,pool,0)==VK_SUCCESS);
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; assert(vkBeginCommandBuffer(cmd,&bi)==VK_SUCCESS);
        mkwvk::lossless::prepare(cmd); const VkImage prepared=mkwvk::lossless::frame_image();
        VkClearColorValue color{{r,green,b,1}}; VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        if (pattern) {
            std::memcpy(uploaded,pattern->data(),pattern->size());
            VkBufferImageCopy copy{}; copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}; copy.imageExtent={W,H,1};
            vkCmdCopyBufferToImage(cmd,upload,prepared,VK_IMAGE_LAYOUT_GENERAL,1,&copy);
        } else vkCmdClearColorImage(cmd,prepared,VK_IMAGE_LAYOUT_GENERAL,&color,1,&range);
        assert(!mkwvk::lossless::record(cmd,false,6));
        const bool made=mkwvk::lossless::record(cmd,reset,slot); assert(made==want);
        assert(mkwvk::lossless::frame_image()!=prepared && "chain must advance once in record");
        assert(!mkwvk::lossless::record(cmd,reset,slot) && "duplicate record consumed history");
        if (made) {
            VkBufferImageCopy copy{}; copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}; copy.imageExtent={W,H,1};
            vkCmdCopyImageToBuffer(cmd,mkwvk::lossless::output_image(),VK_IMAGE_LAYOUT_GENERAL,readback,1,&copy);
            VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; host.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT; host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,nullptr,0,nullptr);
        }
        const VkImage next=mkwvk::lossless::frame_image(); mkwvk::lossless::advance(); mkwvk::lossless::advance();
        assert(mkwvk::lossless::frame_image()==next && "wrapper advance must not double advance chain");
        assert(vkEndCommandBuffer(cmd)==VK_SUCCESS);
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO}; submit.commandBufferCount=1; submit.pCommandBuffers=&cmd;
        assert(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE)==VK_SUCCESS); assert(vkQueueWaitIdle(queue)==VK_SUCCESS);
        if (made && exact) {
            auto* p=static_cast<uint8_t*>(mapped);
            for (uint32_t y=12;y<H-12;++y) for(uint32_t x=12;x<W-12;++x) {
                const uint32_t i=y*W+x;
                assert(std::abs(int(p[i*4])-int(r*255+0.5f))<=3);
                assert(std::abs(int(p[i*4+1])-int(green*255+0.5f))<=3);
                assert(std::abs(int(p[i*4+2])-int(b*255+0.5f))<=3);
                assert(p[i*4+3]==255);
            }
        }
    };
    frame(true,0,false,1,0,0); frame(false,1,false,1,0,0); frame(false,2,true,1,0,0);
    // Reset on an odd index: prepare already selected and filled this image.
    frame(true,3,false,0,0,1); frame(false,4,false,0,0,1); frame(false,5,true,0,0,1);
    double mean=0,maximum=0; uint32_t count=0;
    assert(!mkwvk::lossless::gpu_time(mean,maximum,count));
    frame(false,2,true,0,0,1);
    assert(mkwvk::lossless::gpu_time(mean,maximum,count)); assert(count==1 && mean>0 && maximum>=mean);
    assert(!mkwvk::lossless::gpu_time(mean,maximum,count));
    // Both history parity and all three alpha history indices vary over repeated resets.
    for (uint32_t i=0;i<4;++i) {
        frame(true,0,false,0,1,0); frame(false,1,false,0,1,0); frame(false,3,true,0,1,0);
        frame(false,4,true,0,1,0);
    }
    // A translated textured square has an independently known halfway position. Its
    // generated image must improve on presenting either unchanged endpoint.
    auto scene=[](uint32_t shift) {
        std::vector<uint8_t> pixels(W*H*4);
        for (uint32_t y=0;y<H;++y) for (uint32_t x=0;x<W;++x) {
            auto* p=pixels.data()+(y*W+x)*4;
            const bool object=x>=40+shift && x<96+shift && y>=20 && y<76;
            const int checker=((x-shift)/7+y/7)%2;
            p[0]=object ? (checker?230:110) : 18;
            p[1]=object ? (checker?170:220) : 27;
            p[2]=object ? (checker?70:180) : 39; p[3]=255;
        }
        return pixels;
    };
    const auto a=scene(0),b=scene(4),c=scene(8),half=scene(6);
    frame(true,0,false,0,0,0,false,&a); frame(false,1,false,0,0,0,false,&b); frame(false,2,true,0,0,0,false,&c);
    auto error=[&](const uint8_t* pixels) {
        uint64_t value=0;
        for (size_t i=0;i<half.size();++i) if(i%4!=3) value+=std::abs(int(pixels[i])-int(half[i]));
        return value;
    };
    const auto interpolated_error=error(static_cast<uint8_t*>(mapped));
    const auto repeated_error=std::min(error(b.data()),error(c.data()));
    std::fprintf(stderr,"moving square L1: generated=%llu repeated=%llu\n",
                 (unsigned long long)interpolated_error,(unsigned long long)repeated_error);
    assert(interpolated_error<repeated_error && "generated motion must improve on either repeated endpoint");
    // Record six submissions before waiting. Shared images are safe because all copies
    // and chain work execute serially on one queue; descriptors remain unchanged.
    frame(true,3,false,0,1,0); frame(false,4,false,0,1,0);
    VkCommandBuffer inflight[6]{}; cai.commandBufferCount=6;
    assert(vkAllocateCommandBuffers(dev,&cai,inflight)==VK_SUCCESS);
    for (uint32_t slot=0;slot<6;++slot) {
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; assert(vkBeginCommandBuffer(inflight[slot],&bi)==VK_SUCCESS);
        mkwvk::lossless::prepare(inflight[slot]);
        VkClearColorValue green{{0,1,0,1}}; VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        vkCmdClearColorImage(inflight[slot],mkwvk::lossless::frame_image(),VK_IMAGE_LAYOUT_GENERAL,&green,1,&range);
        assert(mkwvk::lossless::record(inflight[slot],false,slot)); mkwvk::lossless::advance();
        VkBufferImageCopy copy{}; copy.bufferOffset=VkDeviceSize(slot)*W*H*4;
        copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}; copy.imageExtent={W,H,1};
        vkCmdCopyImageToBuffer(inflight[slot],mkwvk::lossless::output_image(),VK_IMAGE_LAYOUT_GENERAL,readback,1,&copy);
        VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; host.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT; host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(inflight[slot],VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,nullptr,0,nullptr);
        assert(vkEndCommandBuffer(inflight[slot])==VK_SUCCESS);
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO}; submit.commandBufferCount=1; submit.pCommandBuffers=&inflight[slot];
        assert(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE)==VK_SUCCESS);
    }
    assert(vkQueueWaitIdle(queue)==VK_SUCCESS);
    for (uint32_t slot=0;slot<6;++slot) for(uint32_t y=12;y<H-12;++y) for(uint32_t x=12;x<W-12;++x) {
        const auto* p=static_cast<uint8_t*>(mapped)+(slot*W*H+y*W+x)*4;
        assert(p[0]<=3 && p[1]>=252 && p[2]<=3 && p[3]==255);
    }
    assert(descriptor_writes==initial_writes && "descriptors changed while submissions could be in flight");
    mkwvk::lossless::shutdown(); empty(); mkwvk::lossless::shutdown(); empty();
    fail_queries=true; assert(init());
    frame(true,0,false,0,1,0); frame(false,1,false,0,1,0); frame(false,2,true,0,1,0);
    assert(!mkwvk::lossless::gpu_time(mean,maximum,count)); mkwvk::lossless::shutdown(); empty();
    vkDestroyCommandPool(dev,pool,nullptr);
    vkUnmapMemory(dev,umemory); vkDestroyBuffer(dev,upload,nullptr); vkFreeMemory(dev,umemory,nullptr);
    vkUnmapMemory(dev,memory); vkDestroyBuffer(dev,readback,nullptr); vkFreeMemory(dev,memory,nullptr);
    vkDestroyDevice(dev,nullptr); vkDestroyInstance(inst,nullptr);
    std::puts("Lossless wrapper: 25 real shaders, allocation cleanup, reset parity, history, GPU pixels and optional timestamps passed");
}
