// Real Vulkan tests of the title's public FSR1 wrapper, including delayed submissions.
#include <vulkan/vulkan.h>
#include "vk_fsr1.h"
#include "shaders/crt_downsample_comp_spv.h"
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <string>
#include <vector>
namespace mkwvk { void logf(const char* fmt,...) { const char* tag="fsr1";
    std::fprintf(stderr,"[%s] ",tag); va_list ap; va_start(ap,fmt); std::vfprintf(stderr,fmt,ap); va_end(ap); std::fputc('\n',stderr);
} }
namespace {
using namespace mkwvk::fsr1;
enum Kind {Image,Memory,View,Sampler,Shader,SetLayout,PipelineLayout,Pipeline,Pool,Query,Kinds};
int live[Kinds]{},creates[Kinds]{},writes=0;
int failing=-1,fail_at=1;
bool missing=false,unsupported=false,query_failure=false;
bool reject_srgb_format=false,reject_srgb_image=false,reject_srgb_view=false,reject_srgb_props=false;
VkImage srgb_input=VK_NULL_HANDLE;
VkImageUsageFlags output_usage=0;VkImage module_output{};bool sampled_handoff=false;
VkFormat input_format=VK_FORMAT_UNDEFINED; bool input_unorm_view=false;
#define CREATE_HOOK(Name,Type,Info,K) \
VKAPI_ATTR VkResult VKAPI_CALL create_##Name(VkDevice d,const Info* i,const VkAllocationCallbacks* a,Type* o) { \
 if (++creates[K]==fail_at && failing==K) return VK_ERROR_OUT_OF_DEVICE_MEMORY; \
 const auto r=vkCreate##Name(d,i,a,o); if(r==VK_SUCCESS) ++live[K]; return r; }
#define DESTROY_HOOK(Name,Type,K) \
VKAPI_ATTR void VKAPI_CALL destroy_##Name(VkDevice d,Type o,const VkAllocationCallbacks* a) { if(o)--live[K]; vkDestroy##Name(d,o,a); }
VKAPI_ATTR VkResult VKAPI_CALL create_Image(VkDevice d,const VkImageCreateInfo* i,const VkAllocationCallbacks* a,VkImage* o) {
    if (++creates[Image]==fail_at && failing==Image) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    if(reject_srgb_image && i->format==VK_FORMAT_R8G8B8A8_SRGB)return VK_ERROR_FORMAT_NOT_SUPPORTED;
    const auto r=vkCreateImage(d,i,a,o);
    if(r==VK_SUCCESS) {
        ++live[Image];
        if(i->usage&VK_IMAGE_USAGE_STORAGE_BIT && i->usage&VK_IMAGE_USAGE_TRANSFER_SRC_BIT){output_usage=i->usage;module_output=*o;}
        if(i->usage==(VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT)) {
            input_format=i->format; input_unorm_view=false; srgb_input=VK_NULL_HANDLE;
            if(i->format==VK_FORMAT_R8G8B8A8_SRGB) { assert(i->flags&VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT); srgb_input=*o; }
        }
    }
    return r;
}
DESTROY_HOOK(Image,VkImage,Image)
VKAPI_ATTR VkResult VKAPI_CALL create_ImageView(VkDevice d,const VkImageViewCreateInfo* i,const VkAllocationCallbacks* a,VkImageView* o) {
    if (++creates[View]==fail_at && failing==View)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    if(i->image==srgb_input && i->format==VK_FORMAT_R8G8B8A8_UNORM) {
        if(reject_srgb_view)return VK_ERROR_FORMAT_NOT_SUPPORTED;
        input_unorm_view=true;
    }
    const auto r=vkCreateImageView(d,i,a,o);if(r==VK_SUCCESS)++live[View];return r;
}
DESTROY_HOOK(ImageView,VkImageView,View)
CREATE_HOOK(Sampler,VkSampler,VkSamplerCreateInfo,Sampler) DESTROY_HOOK(Sampler,VkSampler,Sampler)
CREATE_HOOK(ShaderModule,VkShaderModule,VkShaderModuleCreateInfo,Shader) DESTROY_HOOK(ShaderModule,VkShaderModule,Shader)
CREATE_HOOK(DescriptorSetLayout,VkDescriptorSetLayout,VkDescriptorSetLayoutCreateInfo,SetLayout) DESTROY_HOOK(DescriptorSetLayout,VkDescriptorSetLayout,SetLayout)
CREATE_HOOK(PipelineLayout,VkPipelineLayout,VkPipelineLayoutCreateInfo,PipelineLayout) DESTROY_HOOK(PipelineLayout,VkPipelineLayout,PipelineLayout)
CREATE_HOOK(DescriptorPool,VkDescriptorPool,VkDescriptorPoolCreateInfo,Pool) DESTROY_HOOK(DescriptorPool,VkDescriptorPool,Pool)
DESTROY_HOOK(Pipeline,VkPipeline,Pipeline) DESTROY_HOOK(QueryPool,VkQueryPool,Query)
#undef CREATE_HOOK
#undef DESTROY_HOOK
VKAPI_ATTR VkResult VKAPI_CALL allocate(VkDevice d,const VkMemoryAllocateInfo* i,const VkAllocationCallbacks* a,VkDeviceMemory* o) {
    if(++creates[Memory]==fail_at && failing==Memory)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    auto r=vkAllocateMemory(d,i,a,o); if(r==VK_SUCCESS)++live[Memory]; return r;
}
VKAPI_ATTR void VKAPI_CALL free_memory(VkDevice d,VkDeviceMemory o,const VkAllocationCallbacks* a) { if(o)--live[Memory]; vkFreeMemory(d,o,a); }
VKAPI_ATTR VkResult VKAPI_CALL create_pipelines(VkDevice d,VkPipelineCache c,uint32_t n,const VkComputePipelineCreateInfo* i,const VkAllocationCallbacks* a,VkPipeline* o) {
    if(++creates[Pipeline]==fail_at && failing==Pipeline)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    auto r=vkCreateComputePipelines(d,c,n,i,a,o); if(r==VK_SUCCESS)live[Pipeline]+=n; return r;
}
VKAPI_ATTR VkResult VKAPI_CALL create_queries(VkDevice d,const VkQueryPoolCreateInfo* i,const VkAllocationCallbacks* a,VkQueryPool* o) {
    if(query_failure)return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    auto r=vkCreateQueryPool(d,i,a,o); if(r==VK_SUCCESS)++live[Query]; return r;
}
VKAPI_ATTR void VKAPI_CALL update(VkDevice d,uint32_t n,const VkWriteDescriptorSet* w,uint32_t c,const VkCopyDescriptorSet* cp) {
    ++writes; vkUpdateDescriptorSets(d,n,w,c,cp);
}
VKAPI_ATTR VkResult VKAPI_CALL allocate_sets(VkDevice d,const VkDescriptorSetAllocateInfo* i,VkDescriptorSet* o) {
    return failing==Kinds ? VK_ERROR_OUT_OF_POOL_MEMORY : vkAllocateDescriptorSets(d,i,o);
}
VKAPI_ATTR void VKAPI_CALL format_properties(VkPhysicalDevice p,VkFormat f,VkFormatProperties* o) {
    vkGetPhysicalDeviceFormatProperties(p,f,o);
    if(unsupported)o->optimalTilingFeatures=0;
    if(reject_srgb_format && f==VK_FORMAT_R8G8B8A8_SRGB)o->optimalTilingFeatures&=~VK_FORMAT_FEATURE_BLIT_DST_BIT;
}
VKAPI_ATTR VkResult VKAPI_CALL image_properties(VkPhysicalDevice p,VkFormat f,VkImageType t,VkImageTiling tiling,VkImageUsageFlags u,VkImageCreateFlags flags,VkImageFormatProperties* out) {
    if(reject_srgb_props && f==VK_FORMAT_R8G8B8A8_SRGB)return VK_ERROR_FORMAT_NOT_SUPPORTED;
    return vkGetPhysicalDeviceImageFormatProperties(p,f,t,tiling,u,flags,out);
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL instance_proc(VkInstance i,const char* n) {
    if(!std::strcmp(n,"vkGetPhysicalDeviceFormatProperties"))return reinterpret_cast<PFN_vkVoidFunction>(format_properties);
    if(!std::strcmp(n,"vkGetPhysicalDeviceImageFormatProperties"))return reinterpret_cast<PFN_vkVoidFunction>(image_properties);
    return vkGetInstanceProcAddr(i,n);
}
VKAPI_ATTR void VKAPI_CALL barrier_hook(VkCommandBuffer cmd,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkDependencyFlags dep,uint32_t mc,const VkMemoryBarrier* m,uint32_t bc,const VkBufferMemoryBarrier* b,uint32_t ic,const VkImageMemoryBarrier* images){
    for(uint32_t i=0;i<ic;i++)if(images[i].image==module_output && images[i].dstAccessMask&VK_ACCESS_SHADER_READ_BIT && dst&VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT)sampled_handoff=true;
    vkCmdPipelineBarrier(cmd,src,dst,dep,mc,m,bc,b,ic,images);
}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL device_proc(VkDevice d,const char* n) {
    if(missing && !std::strcmp(n,"vkCmdDispatch"))return nullptr;
#define HOOK(N,F) if(!std::strcmp(n,"vk" #N))return reinterpret_cast<PFN_vkVoidFunction>(F)
    HOOK(CmdPipelineBarrier,barrier_hook);
    HOOK(CreateImage,create_Image); HOOK(DestroyImage,destroy_Image); HOOK(CreateImageView,create_ImageView); HOOK(DestroyImageView,destroy_ImageView);
    HOOK(CreateSampler,create_Sampler); HOOK(DestroySampler,destroy_Sampler); HOOK(CreateShaderModule,create_ShaderModule); HOOK(DestroyShaderModule,destroy_ShaderModule);
    HOOK(CreateDescriptorSetLayout,create_DescriptorSetLayout); HOOK(DestroyDescriptorSetLayout,destroy_DescriptorSetLayout);
    HOOK(CreatePipelineLayout,create_PipelineLayout); HOOK(DestroyPipelineLayout,destroy_PipelineLayout);
    HOOK(CreateComputePipelines,create_pipelines); HOOK(DestroyPipeline,destroy_Pipeline);
    HOOK(CreateDescriptorPool,create_DescriptorPool); HOOK(DestroyDescriptorPool,destroy_DescriptorPool);
    HOOK(AllocateMemory,allocate); HOOK(FreeMemory,free_memory); HOOK(UpdateDescriptorSets,update); HOOK(AllocateDescriptorSets,allocate_sets);
    HOOK(CreateQueryPool,create_queries); HOOK(DestroyQueryPool,destroy_QueryPool);
#undef HOOK
    return vkGetDeviceProcAddr(d,n);
}
void empty() { assert(!ready() && !input_image() && !output_image()); for(int n:live)assert(n==0 && "upscaler leaked GPU objects"); }
void dump(const std::string& path,const void* bytes,size_t size) {
    auto* f=std::fopen(path.c_str(),"wb"); assert(f); assert(std::fwrite(bytes,1,size,f)==size); std::fclose(f);
}
struct Buffer { VkBuffer buffer{}; VkDeviceMemory memory{}; void* mapped{}; };
// Actual first CRT pass samples the FSR1 view, just as record_crt does. Equal
// extents make its area filter an identity, allowing a precise display ramp.
struct CrtInput {
    VkDevice d;VkImage image{};VkDeviceMemory memory{};VkImageView view{};
    VkSampler sampler{};VkDescriptorSetLayout dl{};VkPipelineLayout pl{};
    VkDescriptorPool pool{};VkDescriptorSet set{};VkPipeline pipe{};
    CrtInput(VkDevice device,VkPhysicalDevice physical):d(device){
        VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};ci.imageType=VK_IMAGE_TYPE_2D;ci.format=VK_FORMAT_R8G8B8A8_UNORM;
        ci.extent={31,23,1};ci.mipLevels=ci.arrayLayers=1;ci.samples=VK_SAMPLE_COUNT_1_BIT;ci.tiling=VK_IMAGE_TILING_OPTIMAL;
        ci.usage=VK_IMAGE_USAGE_STORAGE_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
        assert(vkCreateImage(d,&ci,nullptr,&image)==VK_SUCCESS);
        VkMemoryRequirements req{};vkGetImageMemoryRequirements(d,image,&req);VkPhysicalDeviceMemoryProperties mp{};vkGetPhysicalDeviceMemoryProperties(physical,&mp);
        uint32_t type=0;while(!(req.memoryTypeBits&(1u<<type)))++type;
        VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};ai.allocationSize=req.size;ai.memoryTypeIndex=type;
        assert(vkAllocateMemory(d,&ai,nullptr,&memory)==VK_SUCCESS);assert(vkBindImageMemory(d,image,memory,0)==VK_SUCCESS);
        VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};vi.image=image;vi.viewType=VK_IMAGE_VIEW_TYPE_2D;vi.format=ci.format;
        vi.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};assert(vkCreateImageView(d,&vi,nullptr,&view)==VK_SUCCESS);
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};si.magFilter=si.minFilter=VK_FILTER_NEAREST;si.maxLod=0;
        assert(vkCreateSampler(d,&si,nullptr,&sampler)==VK_SUCCESS);
        VkDescriptorSetLayoutBinding bindings[]={{0,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr},{1,VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr}};
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};li.bindingCount=2;li.pBindings=bindings;
        assert(vkCreateDescriptorSetLayout(d,&li,nullptr,&dl)==VK_SUCCESS);
        VkPipelineLayoutCreateInfo pli{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};pli.setLayoutCount=1;pli.pSetLayouts=&dl;
        assert(vkCreatePipelineLayout(d,&pli,nullptr,&pl)==VK_SUCCESS);
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};mi.codeSize=sizeof(CRT_DOWNSAMPLE_COMP_SPV);mi.pCode=CRT_DOWNSAMPLE_COMP_SPV;VkShaderModule shader{};
        assert(vkCreateShaderModule(d,&mi,nullptr,&shader)==VK_SUCCESS);
        VkComputePipelineCreateInfo pi{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};pi.stage={VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
        pi.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;pi.stage.module=shader;pi.stage.pName="main";pi.layout=pl;
        assert(vkCreateComputePipelines(d,VK_NULL_HANDLE,1,&pi,nullptr,&pipe)==VK_SUCCESS);vkDestroyShaderModule(d,shader,nullptr);
        VkDescriptorPoolSize sizes[]={{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1},{VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,1}};
        VkDescriptorPoolCreateInfo poolinfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};poolinfo.maxSets=1;poolinfo.poolSizeCount=2;poolinfo.pPoolSizes=sizes;
        assert(vkCreateDescriptorPool(d,&poolinfo,nullptr,&pool)==VK_SUCCESS);
        VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};alloc.descriptorPool=pool;alloc.descriptorSetCount=1;alloc.pSetLayouts=&dl;
        assert(vkAllocateDescriptorSets(d,&alloc,&set)==VK_SUCCESS);
        VkDescriptorImageInfo infos[]={{sampler,output_view(),VK_IMAGE_LAYOUT_GENERAL},{VK_NULL_HANDLE,view,VK_IMAGE_LAYOUT_GENERAL}};
        VkWriteDescriptorSet writes[2]{};for(int i=0;i<2;i++){writes[i]={VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};writes[i].dstSet=set;writes[i].dstBinding=i;writes[i].descriptorCount=1;writes[i].descriptorType=bindings[i].descriptorType;writes[i].pImageInfo=&infos[i];}
        vkUpdateDescriptorSets(d,2,writes,0,nullptr);
    }
    void record(VkCommandBuffer cmd){
        assert(output_usage&VK_IMAGE_USAGE_SAMPLED_BIT);assert(sampled_handoff);
        VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};b.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;b.newLayout=VK_IMAGE_LAYOUT_GENERAL;
        b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;b.image=image;b.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};b.dstAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,0,nullptr,0,nullptr,1,&b);
        vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipe);vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pl,0,1,&set,0,nullptr);vkCmdDispatch(cmd,4,3,1);
    }
    ~CrtInput(){vkDestroyDescriptorPool(d,pool,nullptr);vkDestroyPipeline(d,pipe,nullptr);vkDestroyPipelineLayout(d,pl,nullptr);vkDestroyDescriptorSetLayout(d,dl,nullptr);vkDestroySampler(d,sampler,nullptr);vkDestroyImageView(d,view,nullptr);vkDestroyImage(d,image,nullptr);vkFreeMemory(d,memory,nullptr);}
};

}
int main(int argc,char** argv) {
    assert(argc==3);
    reject_srgb_format=!std::strcmp(argv[2],"fallback-format");
    reject_srgb_image=!std::strcmp(argv[2],"fallback-image");
    reject_srgb_view=!std::strcmp(argv[2],"fallback-view");
    reject_srgb_props=!std::strcmp(argv[2],"fallback-properties");
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.apiVersion=VK_API_VERSION_1_1;
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo=&app;
    VkInstance inst{}; assert(vkCreateInstance(&ci,nullptr,&inst)==VK_SUCCESS);
    uint32_t n=1; VkPhysicalDevice physical{}; assert(vkEnumeratePhysicalDevices(inst,&n,&physical)==VK_SUCCESS);
    float priority=1; VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO}; qi.queueCount=1; qi.pQueuePriorities=&priority;
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO}; di.queueCreateInfoCount=1; di.pQueueCreateInfos=&qi;
    VkDevice device{}; assert(vkCreateDevice(physical,&di,nullptr,&device)==VK_SUCCESS);
    VkFormat presentation_format=VK_FORMAT_R8G8B8A8_SRGB;
    if(!std::strcmp(argv[2],"present-unorm"))presentation_format=VK_FORMAT_R8G8B8A8_UNORM;
    if(!std::strcmp(argv[2],"present-bgra-unorm"))presentation_format=VK_FORMAT_B8G8R8A8_UNORM;
    if(!std::strcmp(argv[2],"present-bgra-srgb"))presentation_format=VK_FORMAT_B8G8R8A8_SRGB;
    auto start=[&](uint32_t iw=13,uint32_t ih=9,uint32_t ow=31,uint32_t oh=23,uint32_t slots=6) {
        std::fill(std::begin(creates),std::end(creates),0);
        return init(inst,physical,device,iw,ih,ow,oh,instance_proc,device_proc,slots,presentation_format);
    };
    assert(!start(0) && !start(13,9,13,9) && !start(13,9,12,23) && !start(13,9,31,23,0) && !start(13,9,31,23,9)); empty();
    assert(!init(inst,physical,device,13,9,31,23,nullptr,device_proc,6)); empty();
    prepare(VK_NULL_HANDLE); assert(!record(VK_NULL_HANDLE,0,0,.2f)); empty();
    missing=true; assert(!start()); empty(); missing=false;
    unsupported=true; assert(!start()); empty(); unsupported=false;
    for (int kind=Image;kind<Query;++kind) {
        failing=kind; fail_at=kind==Image || kind==Memory || kind==View || kind==Shader || kind==Pipeline ? 2 : 1;
        assert(!start()); empty();
    }
    for (int kind : {Image,Memory,View}) {
        failing=kind; fail_at=1; assert(!start()); empty();
    }
    failing=Kinds; assert(!start()); empty(); failing=-1;
    assert(start());
    if(reject_srgb_format || reject_srgb_image || reject_srgb_view || reject_srgb_props) assert(input_format==VK_FORMAT_R8G8B8A8_UNORM);
    else assert(input_format==VK_FORMAT_R8G8B8A8_SRGB && input_unorm_view && "optimized input must encode sRGB on blit and sample encoded values through compatible UNORM view");
    assert(output_usage & VK_IMAGE_USAGE_SAMPLED_BIT);
    const int immutable_writes=writes;
    VkQueue queue{}; vkGetDeviceQueue(device,0,0,&queue);
    VkCommandPoolCreateInfo pci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO}; pci.queueFamilyIndex=0; pci.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    VkCommandPool pool{}; assert(vkCreateCommandPool(device,&pci,nullptr,&pool)==VK_SUCCESS);
    VkCommandBufferAllocateInfo cai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    cai.commandPool=pool; cai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY; cai.commandBufferCount=6;
    VkCommandBuffer commands[6]{}; assert(vkAllocateCommandBuffers(device,&cai,commands)==VK_SUCCESS);
    VkPhysicalDeviceMemoryProperties mp{}; vkGetPhysicalDeviceMemoryProperties(physical,&mp);
    auto buffer=[&](VkDeviceSize size,VkBufferUsageFlags usage) {
        Buffer b; VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; info.size=size; info.usage=usage;
        assert(vkCreateBuffer(device,&info,nullptr,&b.buffer)==VK_SUCCESS);
        VkMemoryRequirements req{}; vkGetBufferMemoryRequirements(device,b.buffer,&req);
        uint32_t type=~0u;
        for(uint32_t i=0;i<mp.memoryTypeCount;++i)if((req.memoryTypeBits&(1u<<i)) && (mp.memoryTypes[i].propertyFlags&6)==6){type=i;break;}
        assert(type!=~0u); VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize=req.size; ai.memoryTypeIndex=type;
        assert(vkAllocateMemory(device,&ai,nullptr,&b.memory)==VK_SUCCESS); assert(vkBindBufferMemory(device,b.buffer,b.memory,0)==VK_SUCCESS);
        assert(vkMapMemory(device,b.memory,0,VK_WHOLE_SIZE,0,&b.mapped)==VK_SUCCESS); return b;
    };
    auto release=[&](Buffer& b){vkUnmapMemory(device,b.memory);vkDestroyBuffer(device,b.buffer,nullptr);vkFreeMemory(device,b.memory,nullptr);};
    Buffer upload=buffer(128*64*4*12,VK_BUFFER_USAGE_TRANSFER_SRC_BIT), readback=buffer(128*64*4*12,VK_BUFFER_USAGE_TRANSFER_DST_BIT);
    // A real sRGB presentation-format target checks that the module returns linear
    // bytes and the final Vulkan blit applies exactly one display transfer function.
    VkImageCreateInfo sci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO}; sci.imageType=VK_IMAGE_TYPE_2D;
    sci.format=presentation_format; sci.extent={31,23,1}; sci.mipLevels=sci.arrayLayers=1;
    sci.samples=VK_SAMPLE_COUNT_1_BIT; sci.tiling=VK_IMAGE_TILING_OPTIMAL;
    sci.usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    VkImage scanout{}; assert(vkCreateImage(device,&sci,nullptr,&scanout)==VK_SUCCESS);
    VkMemoryRequirements sr{}; vkGetImageMemoryRequirements(device,scanout,&sr);
    uint32_t st=0; while(!(sr.memoryTypeBits&(1u<<st)))++st;
    VkMemoryAllocateInfo sai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; sai.allocationSize=sr.size; sai.memoryTypeIndex=st;
    VkDeviceMemory sm{}; assert(vkAllocateMemory(device,&sai,nullptr,&sm)==VK_SUCCESS);
    assert(vkBindImageMemory(device,scanout,sm,0)==VK_SUCCESS);
    VkImageCreateInfo lci=sci;lci.format=VK_FORMAT_R8G8B8A8_UNORM;lci.extent={13,9,1};
    VkImage linear_source{};assert(vkCreateImage(device,&lci,nullptr,&linear_source)==VK_SUCCESS);
    VkMemoryRequirements lr{};vkGetImageMemoryRequirements(device,linear_source,&lr);
    uint32_t lt=0;while(!(lr.memoryTypeBits&(1u<<lt)))++lt;
    sai.allocationSize=lr.size;sai.memoryTypeIndex=lt;VkDeviceMemory lm{};
    assert(vkAllocateMemory(device,&sai,nullptr,&lm)==VK_SUCCESS);assert(vkBindImageMemory(device,linear_source,lm,0)==VK_SUCCESS);
    auto upload_blit=[&](VkCommandBuffer cmd) {
        VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        barrier.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;barrier.newLayout=VK_IMAGE_LAYOUT_GENERAL;
        barrier.srcQueueFamilyIndex=barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.image=linear_source;barrier.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};barrier.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&barrier);
        VkBufferImageCopy copy{};copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={13,9,1};
        vkCmdCopyBufferToImage(cmd,upload.buffer,linear_source,VK_IMAGE_LAYOUT_GENERAL,1,&copy);
        barrier.oldLayout=VK_IMAGE_LAYOUT_GENERAL;barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;barrier.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&barrier);
        VkImageBlit blit{};blit.srcSubresource=blit.dstSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};
        blit.srcOffsets[1]=blit.dstOffsets[1]={13,9,1};
        vkCmdBlitImage(cmd,linear_source,VK_IMAGE_LAYOUT_GENERAL,input_image(),VK_IMAGE_LAYOUT_GENERAL,1,&blit,VK_FILTER_NEAREST);
    };
    auto begin=[&](VkCommandBuffer cmd) { VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; assert(vkBeginCommandBuffer(cmd,&bi)==VK_SUCCESS); };
    auto copyout=[&](VkCommandBuffer cmd,uint32_t w,uint32_t h,VkDeviceSize offset) {
        VkBufferImageCopy copy{}; copy.bufferOffset=offset; copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}; copy.imageExtent={w,h,1};
        vkCmdCopyImageToBuffer(cmd,output_image(),VK_IMAGE_LAYOUT_GENERAL,readback.buffer,1,&copy);
    };
    auto end=[&](VkCommandBuffer cmd,bool wait) {
        VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; host.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT; host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,nullptr,0,nullptr);
        assert(vkEndCommandBuffer(cmd)==VK_SUCCESS); VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO}; submit.commandBufferCount=1; submit.pCommandBuffers=&cmd;
        assert(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE)==VK_SUCCESS); if(wait)assert(vkQueueWaitIdle(queue)==VK_SUCCESS);
    };
    auto color=[&](VkCommandBuffer cmd,float r,float g,float b) {
        prepare(cmd); VkClearColorValue c{{r,g,b,.25f}}; VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        vkCmdClearColorImage(cmd,input_image(),VK_IMAGE_LAYOUT_GENERAL,&c,1,&range);
    };
    // Noninteger sizes, bounds and gamma: constant linear values must stay constant
    // through perceptual filtering, including all border pixels; alpha is opaque.
    for(uint32_t k=0;k<6;++k) {
        CrtInput crt_input(device,physical);
        assert(vkResetCommandBuffer(commands[0],0)==VK_SUCCESS); begin(commands[0]);
        const float v=float(k)/5; color(commands[0],v,.18f,1-v);
        assert(!record(commands[0],6,0,.2f) && !record(commands[0],0,2,.2f));
        assert(!record(commands[0],0,0,std::numeric_limits<float>::quiet_NaN()));
        assert(record(commands[0],0,0,k%2 ? 0.0f : 1.0f)); assert(!record(commands[0],0,0,.2f));
        copyout(commands[0],31,23,0);
        {
            VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
            barrier.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;barrier.newLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
            barrier.srcQueueFamilyIndex=barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
            barrier.image=scanout;barrier.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};barrier.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
            vkCmdPipelineBarrier(commands[0],VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&barrier);
            VkImageBlit blit{};blit.srcSubresource=blit.dstSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};
            blit.srcOffsets[1]=blit.dstOffsets[1]={31,23,1};
            VkImage final_image=output_image();
            if(k%2){crt_input.record(commands[0]);final_image=crt_input.image;}
            assert(present(commands[0],final_image,scanout,{{0,0},{31,23}}));
            barrier.oldLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;barrier.newLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
            barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;barrier.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
            vkCmdPipelineBarrier(commands[0],VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&barrier);
            VkBufferImageCopy copy{};copy.bufferOffset=31*23*4;copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};copy.imageExtent={31,23,1};
            vkCmdCopyImageToBuffer(commands[0],scanout,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,readback.buffer,1,&copy);
        }
        end(commands[0],true);
        const auto* p=static_cast<uint8_t*>(readback.mapped);
        for(uint32_t i=0;i<31*23;++i) {
            assert(std::abs(int(p[i*4])-int(v*255+.5f))<=3);
            assert(std::abs(int(p[i*4+1])-46)<=3);
            assert(std::abs(int(p[i*4+2])-int((1-v)*255+.5f))<=3);
            assert(p[i*4+3]==255);
        }
        {
            auto encode=[](float x){return x<=.0031308f ? 12.92f*x : 1.055f*std::pow(x,1/2.4f)-.055f;};
            for(uint32_t i=0;i<31*23;++i) {
                const auto* q=static_cast<uint8_t*>(readback.mapped)+(31*23+i)*4;
                assert(std::abs(int(q[presentation_format==VK_FORMAT_B8G8R8A8_UNORM || presentation_format==VK_FORMAT_B8G8R8A8_SRGB ? 2 : 0])-int(encode(v)*255+.5f))<=3);
                assert(std::abs(int(q[1])-int(encode(.18f)*255+.5f))<=3);
                assert(std::abs(int(q[presentation_format==VK_FORMAT_B8G8R8A8_UNORM || presentation_format==VK_FORMAT_B8G8R8A8_SRGB ? 0 : 2])-int(encode(1-v)*255+.5f))<=3 && q[3]==255);
            }
        }
    }
    std::vector<uint8_t> edge(13*9*4);
    for(int y=0;y<9;++y)for(int x=0;x<13;++x) {
        auto* p=edge.data()+(y*13+x)*4;
        const int c=x*3+y*2>22 ? 205 : 24; p[0]=c;p[1]=c;p[2]=c;p[3]=37;
    }
    std::memcpy(upload.mapped,edge.data(),edge.size());
    assert(vkResetCommandBuffer(commands[0],0)==VK_SUCCESS); begin(commands[0]); prepare(commands[0]);
    upload_blit(commands[0]);
    assert(record(commands[0],0,0,0)); copyout(commands[0],31,23,0); end(commands[0],true);
    dump(std::string(argv[1])+"/edge-input.rgba",edge.data(),edge.size());
    dump(std::string(argv[1])+"/edge-output.rgba",readback.mapped,31*23*4);
    assert(vkResetCommandBuffer(commands[0],0)==VK_SUCCESS);begin(commands[0]);prepare(commands[0]);
    upload_blit(commands[0]);
    assert(record(commands[0],0,1,1));copyout(commands[0],31,23,0);end(commands[0],true);
    dump(std::string(argv[1])+"/edge-sharp.rgba",readback.mapped,31*23*4);
    std::vector<uint8_t> ramp(13*9*4);
    for(size_t i=0;i<13*9;++i) {
        ramp[i*4]=(i*2)%256;ramp[i*4+1]=(i*5+17)%256;ramp[i*4+2]=(i*11+45)%256;ramp[i*4+3]=255;
    }
    std::memcpy(upload.mapped,ramp.data(),ramp.size());
    assert(vkResetCommandBuffer(commands[0],0)==VK_SUCCESS);begin(commands[0]);prepare(commands[0]);upload_blit(commands[0]);
    assert(record(commands[0],0,1,.2f));copyout(commands[0],31,23,0);end(commands[0],true);
    dump(std::string(argv[1])+"/ramp-output.rgba",readback.mapped,31*23*4);
    // Six protected slots, two phases each, all submitted before waiting. Different
    // phase colours detect an intermediate/output overwrite or stale descriptor.
    double mean=0,maximum=0;uint32_t count=0;
    gpu_time(mean,maximum,count); assert(!gpu_time(mean,maximum,count));
    for(uint32_t slot=0;slot<6;++slot) {
        assert(vkResetCommandBuffer(commands[slot],0)==VK_SUCCESS); begin(commands[slot]);
        for(uint32_t phase=0;phase<2;++phase) {
            color(commands[slot],phase ? 0.0f : 1.0f,float(slot)/5,phase ? 1.0f : 0.0f);
            assert(record(commands[slot],slot,phase,.2f)); copyout(commands[slot],31,23,(slot*2+phase)*31*23*4);
            if(slot==0 && phase==0) {
                assert(gpu_time(mean,maximum,count) && count==1); assert(!gpu_time(mean,maximum,count));
            }
        }
        end(commands[slot],false);
    }
    assert(vkQueueWaitIdle(queue)==VK_SUCCESS); assert(writes==immutable_writes);
    const auto* pixels=static_cast<uint8_t*>(readback.mapped);
    for(uint32_t slot=0;slot<6;++slot)for(uint32_t phase=0;phase<2;++phase)for(uint32_t i=0;i<31*23;++i) {
        const auto* p=pixels+((slot*2+phase)*31*23+i)*4;
        assert(std::abs(int(p[0])-(phase?0:255))<=3 && std::abs(int(p[2])-(phase?255:0))<=3);
        assert(std::abs(int(p[1])-int(float(slot)/5*255+.5f))<=3 && p[3]==255);
    }
    // Resize after drain and exercise the new extent without timestamps.
    shutdown();empty();shutdown();empty(); query_failure=true; assert(start(64,32,128,64));
    assert(vkResetCommandBuffer(commands[0],0)==VK_SUCCESS);begin(commands[0]);color(commands[0],.25f,.5f,.75f);
    assert(record(commands[0],0,0,.2f));copyout(commands[0],128,64,0);end(commands[0],true);
    assert(!gpu_time(mean,maximum,count));shutdown();empty();
    vkDestroyImage(device,linear_source,nullptr);vkFreeMemory(device,lm,nullptr);
    vkDestroyImage(device,scanout,nullptr);vkFreeMemory(device,sm,nullptr);
    release(upload);release(readback);vkDestroyCommandPool(device,pool,nullptr);vkDestroyDevice(device,nullptr);vkDestroyInstance(inst,nullptr);
    std::puts("FSR1: constants/gamma/alpha/borders, failures, resize, immutable descriptors, six queued two-phase slots and timestamps passed");
}
