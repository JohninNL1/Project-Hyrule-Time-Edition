// Headless host frontend for the exact PS5 driver and renderer pipeline recipes.
#define HYRULE_OFFLINE_TRANSLATOR 1
#include "../host/nvn_depth_mode.h"
#include "vk/vk_shader.cpp"
#include "vk/vk_programs.h"
#include "offline_state_requests.h"
#include <dlfcn.h>
#include <sys/stat.h>
#include <unistd.h>
#include <cstdarg>
#include <set>
#include <filesystem>
#include "vk/sha256.h"
#include "vk/program_info_wire.h"
namespace {
std::string output_root;
std::string pool_path(uint64_t key,uint64_t variant){
 const char* base=getenv("HYRULE_DRIVER_POOL");if(!base||!*base)return {};
 char leaf[80];snprintf(leaf,sizeof leaf,"/%016llx/%016llx-%016llx.cache",(unsigned long long)mkwvk::program_cache_stamp(),(unsigned long long)key,(unsigned long long)variant);
 return std::string(base)+leaf;
}
std::string bytes_hash(const std::vector<uint8_t>& data){mkwvk::asset_hash::Sha256 h;h.update(data.data(),data.size());return h.finish();}
std::map<VkShaderModule,std::string> module_hashes;
PFN_vkCreateShaderModule real_module;
PFN_vkDestroyShaderModule real_drop_module;
VKAPI_ATTR VkResult VKAPI_CALL create_module(VkDevice device,const VkShaderModuleCreateInfo* info,const VkAllocationCallbacks* alloc,VkShaderModule* out){
 auto result=real_module(device,info,alloc,out);if(result==VK_SUCCESS){mkwvk::asset_hash::Sha256 hash;hash.update(info->pCode,info->codeSize);module_hashes[*out]=hash.finish();}return result;
}
VKAPI_ATTR void VKAPI_CALL drop_module(VkDevice device,VkShaderModule module,const VkAllocationCallbacks* alloc){module_hashes.erase(module);real_drop_module(device,module,alloc);}
struct CacheProof {uint64_t pipelines=0,libraries=0,computes=0,known=0;};
bool cache_proof(const std::string& path,const std::string& program,const std::vector<uint8_t>& cache,CacheProof& result){
 const char* frontend=getenv("HYRULE_DRIVER_FRONTEND_SHA");if(path.empty()||!frontend||strlen(frontend)!=64)return false;
 FILE* f=fopen((path+".verified").c_str(),"rb");if(!f)return false;
 char magic[32]{},recipe[65]{},binary[65]{},identity[65]{},data[65]{};
 const int n=fscanf(f,"%31s %64s %64s %64s %64s %lu %lu %lu %lu",magic,recipe,binary,identity,data,&result.pipelines,&result.libraries,&result.computes,&result.known);
 bool tail=true;for(int c;(c=fgetc(f))!=EOF;)if(c!=' '&&c!='\n'&&c!='\r'&&c!='\t')tail=false;fclose(f);
 return n==9&&tail&&!strcmp(magic,"OBDRVPROOF1")&&!strcmp(recipe,HYRULE_DRIVER_RECIPE)&&!strcmp(binary,frontend)&&program==identity&&bytes_hash(cache)==data;
}
void save_cache_proof(const std::string& path,const std::string& program,const std::vector<uint8_t>& cache,const CacheProof& proof){
 const char* frontend=getenv("HYRULE_DRIVER_FRONTEND_SHA");if(path.empty()||!frontend||strlen(frontend)!=64)return;
 const auto temp=path+".verified.tmp."+std::to_string((long long)getpid());FILE* f=fopen(temp.c_str(),"wb");if(!f)return;
 const bool ok=fprintf(f,"OBDRVPROOF1\n%s\n%s\n%s\n%s\n%lu %lu %lu %lu\n",HYRULE_DRIVER_RECIPE,frontend,program.c_str(),bytes_hash(cache).c_str(),proof.pipelines,proof.libraries,proof.computes,proof.known)>0;
 if(fclose(f)==0&&ok)rename(temp.c_str(),(path+".verified").c_str());else remove(temp.c_str());
}
void read_pool(const std::string& path,std::vector<uint8_t>& data){
 if(path.empty())return;FILE* f=fopen(path.c_str(),"rb");if(!f)return;
 if(fseek(f,0,SEEK_END)){fclose(f);return;}long bytes=ftell(f);if(bytes<32||bytes>(64u<<20)){fclose(f);return;}rewind(f);data.resize(bytes);bool ok=fread(data.data(),1,data.size(),f)==data.size();fclose(f);
 char hash[65]{};f=fopen((path+".sha256").c_str(),"rb");if(!f){data.clear();return;}ok=fread(hash,1,64,f)==64&&fgetc(f)==EOF&&ok;fclose(f);if(!ok||bytes_hash(data)!=hash)data.clear();
}
void write_pool(const std::string& path,const std::vector<uint8_t>& data){
 if(path.empty())return;std::filesystem::create_directories(std::filesystem::path(path).parent_path());
 const auto suffix=".tmp."+std::to_string((long long)getpid());const auto tmp=path+suffix;FILE* f=fopen(tmp.c_str(),"wb");if(!f)return;bool ok=fwrite(data.data(),1,data.size(),f)==data.size();ok=fclose(f)==0&&ok;if(!ok){remove(tmp.c_str());return;}
 const auto hash=bytes_hash(data),htmp=path+".sha256"+suffix;f=fopen(htmp.c_str(),"wb");if(!f){remove(tmp.c_str());return;}ok=fwrite(hash.data(),1,hash.size(),f)==hash.size();ok=fclose(f)==0&&ok;if(ok){rename(tmp.c_str(),path.c_str());rename(htmp.c_str(),(path+".sha256").c_str());}
}

bool probe_only=false;
PFN_vkCreateGraphicsPipelines real_graphics;
PFN_vkCreateComputePipelines real_compute;
uint64_t graphics_calls=0,compute_calls=0,cache_misses=0;
VKAPI_ATTR VkResult VKAPI_CALL compile_graphics(VkDevice device,VkPipelineCache cache,uint32_t count,const VkGraphicsPipelineCreateInfo* info,const VkAllocationCallbacks* alloc,VkPipeline* out) {
 std::vector<VkGraphicsPipelineCreateInfo> items(info,info+count);
 if(probe_only)for(auto& i:items)if(i.stageCount)i.flags|=VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT;
 auto r=real_graphics(device,cache,count,items.data(),alloc,out);graphics_calls+=count;
 if(r!=VK_SUCCESS)++cache_misses;return r;
}
VKAPI_ATTR VkResult VKAPI_CALL compile_compute(VkDevice device,VkPipelineCache cache,uint32_t count,const VkComputePipelineCreateInfo* info,const VkAllocationCallbacks* alloc,VkPipeline* out) {
 std::vector<VkComputePipelineCreateInfo> items(info,info+count);
 if(probe_only)for(auto& i:items)i.flags|=VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT;
 auto r=real_compute(device,cache,count,items.data(),alloc,out);compute_calls+=count;
 if(r!=VK_SUCCESS)++cache_misses;return r;
}
int read_zero(uint64_t,void* out,uint64_t n){std::memset(out,0,n);return 1;}
int depth(){return HOS_NVN_INITIAL_DEPTH_MINUS_W;}
}
extern "C" DWORD GetModuleFileNameA(HMODULE,LPSTR out,DWORD cap){const char* shared=getenv("HYRULE_DRIVER_PROGRAM_ROOT");auto p=(shared&&*shared?std::string(shared):output_root)+"/offline-driver";if(p.size()>=cap)return cap;std::memcpy(out,p.c_str(),p.size()+1);return p.size();}
extern "C" DWORD GetFileAttributesA(LPCSTR path){struct stat s{};return stat(path,&s)==0?0:INVALID_FILE_ATTRIBUTES;}
extern "C" BOOL CreateDirectoryA(LPCSTR path,void*){return mkdir(path,0755)==0 || errno==EEXIST;}
namespace vkx {
#define DEFINE(f) PFN_##f f=nullptr;
VKX_GLOBAL(DEFINE) VKX_INSTANCE(DEFINE) VKX_DEVICE(DEFINE) VKX_DEVICE2(DEFINE) VKX_DEVICE3(DEFINE)
#undef DEFINE
}
namespace mkwvk {
Device dev;
ProgramCensus census;
thread_local UseCounters use_counters;
std::atomic<bool> programs_in_play{false};
int64_t prof_ns[PROF_COUNT]{};
// There are no background program-load jobs in this standalone compiler.
void programs_load_wait(uint64_t) {}
MkwVkHost callbacks{};
const MkwVkHost* host=&callbacks;
void logf(const char* fmt,...){va_list v;va_start(v,fmt);vfprintf(stderr,fmt,v);va_end(v);fputc('\n',stderr);}
void logf_at(LogLevel,const char* fmt,...){va_list v;va_start(v,fmt);vfprintf(stderr,fmt,v);va_end(v);fputc('\n',stderr);}
void offline_driver_set_cache(VkPipelineCache cache);
int offline_driver_compile(Program& p);
size_t offline_driver_library_count(const Program&);
bool offline_driver_probe_link(Program&);
int offline_driver_compile_note(Program& p,const PipeNote& note);
bool offline_driver_self_test();
size_t offline_driver_export_states(const char*,const char*);
int offline_driver_compile_state(Program&,const OfflineStateRequest&);
int offline_driver_kernels(const char* pack,const char* packed_sets,const char* identity,bool verify);
void put_head(std::vector<uint8_t>&,const Program&);
}
static std::string program_identity(const mkwvk::Program& p,const std::string& raw,const std::vector<OfflineStateRequest>* known){
 std::vector<uint8_t> bytes;mkwvk::put_head(bytes,p);
 const auto add=[&](const void* data,size_t n){const auto b=(const uint8_t*)data;bytes.insert(bytes.end(),b,b+n);};
 add(raw.data(),raw.size());
 for(const auto& stage:p.stages){add(&stage.nvn_stage,sizeof stage.nvn_stage);add(&stage.vk_stage,sizeof stage.vk_stage);mkwvk::info_wire::write(bytes,stage.info);add(stage.c1.data(),stage.c1.size());auto found=module_hashes.find(stage.module);if(found==module_hashes.end())throw std::runtime_error("driver proof lacks actual shader module identity");add(found->second.data(),found->second.size());}
 if(known)for(const auto& request:*known)add(&request,sizeof request);
 for(const char* name:{"RADV_DEBUG","RX_VK_GPL","RX_VK_GPL_NO_CACHE","RX_VK_NOOPT","RX_VK_NO_A2C","RX_VK_MESH_OPT"}){add(name,strlen(name)+1);if(const char* value=getenv(name))add(value,strlen(value));const uint8_t end=0;add(&end,1);}
 return bytes_hash(bytes);
}
static void check(VkResult result,const char* what){if(result!=VK_SUCCESS){fprintf(stderr,"%s failed: %d\n",what,(int)result);exit(10);}}
static void initialize(const char* library){
 using namespace mkwvk;
 auto lib=dlopen(library,RTLD_NOW|RTLD_LOCAL);if(!lib){fprintf(stderr,"%s\n",dlerror());exit(11);}
 auto g=(PFN_vkGetInstanceProcAddr)dlsym(lib,"vk_icdGetInstanceProcAddr");if(!g)exit(12);
#define GLOBAL(f) vkx::f=reinterpret_cast<PFN_##f>(g(nullptr,#f));
 VKX_GLOBAL(GLOBAL)
#undef GLOBAL
 VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};app.apiVersion=VK_API_VERSION_1_3;
 VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};ci.pApplicationInfo=&app;
 check(vkCreateInstance(&ci,nullptr,&dev.instance),"vkCreateInstance");
#define INSTANCE(f) vkx::f=reinterpret_cast<PFN_##f>(g(dev.instance,#f));
 VKX_INSTANCE(INSTANCE)
#undef INSTANCE
 uint32_t count=1;check(vkEnumeratePhysicalDevices(dev.instance,&count,&dev.physical),"enumerate device");if(count!=1)exit(13);
 vkGetPhysicalDeviceProperties(dev.physical,&dev.props);
 if(dev.props.vendorID!=0x1002 || dev.props.deviceID || !strstr(dev.props.deviceName,"PlayStation 5"))exit(14);
 // The console renderer applies this minimum before translation and descriptor layout.
 dev.props.limits.minStorageBufferOffsetAlignment=256;
 VkPhysicalDeviceSubgroupSizeControlProperties sg{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_PROPERTIES};
 VkPhysicalDeviceSubgroupProperties sub{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};sub.pNext=&sg;
 VkPhysicalDevicePushDescriptorPropertiesKHR push{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PUSH_DESCRIPTOR_PROPERTIES_KHR};sg.pNext=&push;
 VkPhysicalDeviceProperties2 p{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};p.pNext=&sub;vkGetPhysicalDeviceProperties2(dev.physical,&p);
 dev.subgroup_size=sub.subgroupSize;dev.subgroup_max=sg.maxSubgroupSize;dev.sg32_stages=sg.requiredSubgroupSizeStages;dev.max_push_descriptors=push.maxPushDescriptors;
 uint32_t extn=0;vkEnumerateDeviceExtensionProperties(dev.physical,nullptr,&extn,nullptr);
 std::vector<VkExtensionProperties> exts(extn);vkEnumerateDeviceExtensionProperties(dev.physical,nullptr,&extn,exts.data());
 std::vector<const char*> names;
 auto add=[&](const char* name){for(const auto& x:exts)if(!strcmp(name,x.extensionName)){names.push_back(name);return true;}return false;};
 dev.pipeline_library=add(VK_KHR_PIPELINE_LIBRARY_EXTENSION_NAME);
 dev.graphics_pipeline_library=add(VK_EXT_GRAPHICS_PIPELINE_LIBRARY_EXTENSION_NAME);
 dev.dynamic_state3=add(VK_EXT_EXTENDED_DYNAMIC_STATE_3_EXTENSION_NAME);
 dev.null_descriptor=add(VK_EXT_ROBUSTNESS_2_EXTENSION_NAME);
 dev.push_descriptor=add(VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME);
 dev.vertex_divisor=add(VK_EXT_VERTEX_ATTRIBUTE_DIVISOR_EXTENSION_NAME);
 dev.depth_clip_control=add(VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME);
 dev.provoking_vertex=add(VK_EXT_PROVOKING_VERTEX_EXTENSION_NAME);
 dev.custom_border_color=add(VK_EXT_CUSTOM_BORDER_COLOR_EXTENSION_NAME);
 add(VK_EXT_EXTENDED_DYNAMIC_STATE_EXTENSION_NAME);add(VK_EXT_EXTENDED_DYNAMIC_STATE_2_EXTENSION_NAME);
 VkPhysicalDeviceVulkan11Features f11{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES};
 VkPhysicalDeviceVulkan12Features f12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};f11.pNext=&f12;
 VkPhysicalDeviceVulkan13Features f13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};f12.pNext=&f13;
 VkPhysicalDeviceGraphicsPipelineLibraryFeaturesEXT gpl{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_GRAPHICS_PIPELINE_LIBRARY_FEATURES_EXT};f13.pNext=&gpl;
 VkPhysicalDeviceExtendedDynamicState3FeaturesEXT eds{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTENDED_DYNAMIC_STATE_3_FEATURES_EXT};gpl.pNext=&eds;
 VkPhysicalDeviceRobustness2FeaturesEXT robust{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ROBUSTNESS_2_FEATURES_EXT};eds.pNext=&robust;
 VkPhysicalDeviceVertexAttributeDivisorFeaturesEXT divisor{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VERTEX_ATTRIBUTE_DIVISOR_FEATURES_EXT};robust.pNext=&divisor;
 VkPhysicalDeviceDepthClipControlFeaturesEXT clip{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DEPTH_CLIP_CONTROL_FEATURES_EXT};divisor.pNext=&clip;
 VkPhysicalDeviceProvokingVertexFeaturesEXT pv{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROVOKING_VERTEX_FEATURES_EXT};clip.pNext=&pv;
 VkPhysicalDeviceCustomBorderColorFeaturesEXT border{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_CUSTOM_BORDER_COLOR_FEATURES_EXT};pv.pNext=&border;
 VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};f.pNext=&f11;vkGetPhysicalDeviceFeatures2(dev.physical,&f);
 robust.robustImageAccess2=false;pv.transformFeedbackPreservesProvokingVertex=false;
 dev.features=f.features;dev.vk12=f12;dev.vk13=f13;dev.vk12.pNext=dev.vk13.pNext=nullptr;
 dev.eds3_polygon=eds.extendedDynamicState3PolygonMode;dev.eds3_clamp=eds.extendedDynamicState3DepthClampEnable;
 dev.eds3_blend=eds.extendedDynamicState3ColorBlendEnable&&eds.extendedDynamicState3ColorBlendEquation&&eds.extendedDynamicState3ColorWriteMask;
 dev.eds3_a2c=eds.extendedDynamicState3AlphaToCoverageEnable;dev.mesh_fallback=true;dev.driver_id=VK_DRIVER_ID_MESA_RADV;
 dev.fixes=vendor_fixes({0x1002,VK_DRIVER_ID_MESA_RADV,VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU,""});vendor_fixes_env(dev.fixes,[](const char* n){return getenv(n);});
 dev.float_atomic_add=false;
 float priority=1;VkDeviceQueueCreateInfo q{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};q.queueCount=1;q.pQueuePriorities=&priority;
 VkDeviceCreateInfo dc{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};dc.pNext=&f;dc.queueCreateInfoCount=1;dc.pQueueCreateInfos=&q;dc.enabledExtensionCount=names.size();dc.ppEnabledExtensionNames=names.data();
 check(vkCreateDevice(dev.physical,&dc,nullptr,&dev.device),"vkCreateDevice");
#define DEVICE(f) vkx::f=reinterpret_cast<PFN_##f>(vkGetDeviceProcAddr(dev.device,#f));
 VKX_DEVICE(DEVICE) VKX_DEVICE2(DEVICE) VKX_DEVICE3(DEVICE)
#undef DEVICE
 real_graphics=vkCreateGraphicsPipelines;real_compute=vkCreateComputePipelines;
 vkx::vkCreateGraphicsPipelines=compile_graphics;vkx::vkCreateComputePipelines=compile_compute;
 real_module=vkCreateShaderModule;real_drop_module=vkDestroyShaderModule;vkx::vkCreateShaderModule=create_module;vkx::vkDestroyShaderModule=drop_module;
 callbacks.depth_minus_w=depth;callbacks.gpu_read=read_zero;
 using namespace Shader::Backend::SPIRV;configure_offline_table();frag_nan_guard=true;position_invariant=true;fetch_bounds=dev.fixes.fetch_bounds;nan_bits=dev.fixes.nan_bits;fetch_bounds_buffers=false;mma_software=true;
}
int main(int argc,char**argv){
 if(argc<3){fprintf(stderr,"usage: offline_driver_cache ICD_LIBRARY OUTPUT_ROOT [--self-test|--verify] [LIMIT]\n");return 2;}
 output_root=argv[2];initialize(argv[1]);using namespace mkwvk;
 if(argc>5&&!strcmp(argv[3],"--export-states")){auto n=offline_driver_export_states(argv[4],argv[5]);printf("%zu states exported\n",n);return 0;}
 // The renderer's own kernels (offline_driver_kernels.cpp): PACK SETS IDENTITY, written or (a second, cold process) all found in the pack.
 if(argc>6&&(!strcmp(argv[3],"--kernels")||!strcmp(argv[3],"--verify-kernels"))){
  probe_only=!strcmp(argv[3],"--verify-kernels");const int n=offline_driver_kernels(argv[4],argv[5],argv[6],probe_only);
  if(n<0||cache_misses){fprintf(stderr,"incomplete kernel cache: misses=%llu\n",(unsigned long long)cache_misses);return 8;}
  printf("{\"kernels\":%d,\"cache_misses\":0}\n",n);return 0;
 }
 const bool sample=argc>3&&(!strcmp(argv[3],"--sample")||!strcmp(argv[3],"--verify-sample")||!strcmp(argv[3],"--compile-shard"));
 const bool self=argc>3&&!strcmp(argv[3],"--self-test");probe_only=argc>3&&(!strcmp(argv[3],"--verify")||!strcmp(argv[3],"--verify-sample"));

 VkPipelineCacheCreateInfo cc{VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};VkPipelineCache cache{};
 if(self){
  check(vkCreatePipelineCache(dev.device,&cc,nullptr,&cache),"create selftest cache");offline_driver_set_cache(cache);
  if(!offline_driver_self_test())return 5;
  size_t bytes=0;check(vkGetPipelineCacheData(dev.device,cache,&bytes,nullptr),"selftest size");std::vector<uint8_t> data(bytes);
  check(vkGetPipelineCacheData(dev.device,cache,&bytes,data.data()),"selftest data");vkDestroyPipelineCache(dev.device,cache,nullptr);
  const auto pooltest=output_root+"/selftest.cache";write_pool(pooltest,data);std::vector<uint8_t> reread;read_pool(pooltest,reread);if(reread!=data)return 6;
  FILE* corrupt=fopen((pooltest+".sha256").c_str(),"ab");if(!corrupt)return 6;fputc('x',corrupt);fclose(corrupt);read_pool(pooltest,reread);if(!reread.empty())return 6;remove(pooltest.c_str());remove((pooltest+".sha256").c_str());
  cc.initialDataSize=bytes;cc.pInitialData=data.data();check(vkCreatePipelineCache(dev.device,&cc,nullptr,&cache),"reload selftest cache");offline_driver_set_cache(cache);
  probe_only=true;if(!offline_driver_self_test() || cache_misses)return 6;
  fprintf(stdout,"SELFTEST graphics=%llu compute=%llu cache_misses=%llu\n",(unsigned long long)graphics_calls,(unsigned long long)compute_calls,(unsigned long long)cache_misses);return 0;
 }
 std::string error;
 if(sample)disk_init();else if(!prepared_program_bank_admit(&error)){fprintf(stderr,"program bank: %s\n",error.c_str());return 7;}
 struct Known {uint64_t key,variant;OfflineStateRequest request;};
 std::map<std::pair<uint64_t,uint64_t>,std::vector<OfflineStateRequest>> known;
 const auto knownpath=output_root+"/prepared/known_states.bin";
 FILE* knownfile=fopen(knownpath.c_str(),"rb");if(!knownfile&&!sample){fprintf(stderr,"required device-resolved known states missing: %s\n",knownpath.c_str());return 7;}
 char magic[8];uint64_t nknown=0;
 if(knownfile){
 if(fread(magic,8,1,knownfile)!=1||memcmp(magic,"OBKNOWN1",8)||fread(&nknown,8,1,knownfile)!=1)return 7;
 for(uint64_t i=0;i<nknown;++i){Known item{};if(fread(&item,sizeof item,1,knownfile)!=1)return 7;known[{item.key,item.variant}].push_back(item.request);}
 if(fgetc(knownfile)!=EOF)return 7;fclose(knownfile);
 }
 struct Entry {uint64_t key,variant,offset,size,pipelines;};std::vector<Entry> entries;
 std::map<std::pair<uint64_t,uint64_t>,Entry> verified_entries;
 const auto packpath=output_root+"/prepared/hyrule_driver.pack",idxpath=output_root+"/prepared/hyrule_driver.pack.idx";
 FILE* pack=nullptr;FILE* index=nullptr;
 if(probe_only){
  pack=fopen(packpath.c_str(),"rb");index=fopen(idxpath.c_str(),"rb");if(!pack||!index)return 7;
  uint64_t stamp=0,count=0;char header[8];
  if(fread(header,8,1,index)!=1||memcmp(header,"OBDIX001",8)||fread(&stamp,8,1,index)!=1||stamp!=program_cache_stamp()||fread(&count,8,1,index)!=1)return 7;
  entries.resize(count);if(fread(entries.data(),sizeof(Entry),count,index)!=count||fgetc(index)!=EOF)return 7;fclose(index);
  for(const auto& entry:entries)if(!verified_entries.emplace(std::make_pair(entry.key,entry.variant),entry).second)return 7;
 }else{
  pack=fopen((packpath+".tmp").c_str(),"wb");if(!pack)return 7;
  const uint64_t stamp=program_cache_stamp();
  if(fwrite("OBDRV001",8,1,pack)!=1||fwrite(&stamp,8,1,pack)!=1||fwrite(&dev.props.vendorID,4,1,pack)!=1||fwrite(&dev.props.deviceID,4,1,pack)!=1||fwrite(dev.props.pipelineCacheUUID,16,1,pack)!=1)return 7;
 }
 size_t programs_done=0,pipelines_done=0,failed=0,substituted=0,libraries_expected=0,libraries_completed=0,compute_expected=0,compute_completed=0,known_completed=0,proof_reused=0,proof_checked=0;
 const size_t limit=argc>4?strtoull(argv[4],nullptr,10):0;
 std::vector<Program*> loaded;auto keys=program_cache_keys(&loaded);const auto compute_keys=program_cache_compute_keys();keys.insert(keys.end(),compute_keys.begin(),compute_keys.end());std::sort(keys.begin(),keys.end());keys.erase(std::unique(keys.begin(),keys.end()),keys.end());
 if(!sample&&argc>6){const uint64_t part=strtoull(argv[5],nullptr,10),parts=strtoull(argv[6],nullptr,10);if(!parts||part>=parts)return 2;keys.erase(std::remove_if(keys.begin(),keys.end(),[&](uint64_t key){return key%parts!=part;}),keys.end());nknown=0;const std::unordered_set<uint64_t> selected(keys.begin(),keys.end());for(const auto& [identity,states]:known)if(selected.count(identity.first))nknown+=states.size();}
 if(sample&&argc>5){const uint64_t wanted=strtoull(argv[5],nullptr,16);keys.erase(std::remove_if(keys.begin(),keys.end(),[&](uint64_t key){return key!=wanted;}),keys.end());}
 FILE* identity_in=fopen(program_cache_path().c_str(),"rb");if(!identity_in)return 7;
 for(auto key:keys){if(limit&&programs_done>=limit)break;const auto source_records=program_cache_records(key);size_t source_record=0;program_cache_borrow(key,[&](Program& p){
  if(source_record>=source_records.size()){++failed;return;}const auto source=source_records[source_record++];
  if(limit&&programs_done>=limit)return;
  if(p.substituted_network){++programs_done;++substituted;return;}
  const auto identity=std::make_pair(p.key,p.variant);std::vector<uint8_t> initial;Entry record{};
  if(probe_only){auto found=verified_entries.find(identity);if(found==verified_entries.end()){++failed;return;}record=found->second;initial.resize(record.size);if(fseek(pack,record.offset,SEEK_SET)||fread(initial.data(),1,initial.size(),pack)!=initial.size()){++failed;return;}}
  if(!probe_only)read_pool(pool_path(p.key,p.variant),initial);
  std::vector<uint8_t> raw(source.size);if(fseek(identity_in,source.at,SEEK_SET)||fread(raw.data(),1,raw.size(),identity_in)!=raw.size()){++failed;return;}
  const auto found_known=known.find(identity);const auto* states=found_known==known.end()?nullptr:&found_known->second;
  const auto digest=program_identity(p,bytes_hash(raw),states);const size_t known_count=states?states->size():0;
  size_t computes=p.compute?1:0;size_t libraries=offline_driver_library_count(p);
  if(p.fallback)for(const auto& st:p.stages)computes+=st.vk_stage==VK_SHADER_STAGE_COMPUTE_BIT;
  libraries_expected+=libraries;compute_expected+=computes;
  CacheProof prior;
  if(cache_proof(pool_path(p.key,p.variant),digest,initial,prior)&&prior.libraries==libraries&&prior.computes==computes&&prior.known==known_count){
   ++programs_done;++proof_reused;pipelines_done+=prior.pipelines;libraries_completed+=libraries;compute_completed+=computes;known_completed+=known_count;
   if(!probe_only){record={p.key,p.variant,(uint64_t)ftell(pack),initial.size(),prior.pipelines};if(fwrite(initial.data(),1,initial.size(),pack)!=initial.size())++failed;entries.push_back(record);}return;
  }
  cc.initialDataSize=initial.size();cc.pInitialData=initial.data();check(vkCreatePipelineCache(dev.device,&cc,nullptr,&cache),"create per-program cache");offline_driver_set_cache(cache);
  const auto failed_before=failed,misses_before=cache_misses;
  auto count=offline_driver_compile(p);++programs_done;
  if(probe_only&&!offline_driver_probe_link(p)){++failed;fprintf(stderr,"library link failed for %016llx fallback=%d\n",(unsigned long long)p.key,(int)p.fallback);}
  if(count<0){++failed;fprintf(stderr,"FAILED %016llx/%016llx\n",(unsigned long long)p.key,(unsigned long long)p.variant);}else{pipelines_done+=count;libraries_completed+=libraries;compute_completed+=computes;}
  if(auto found=known.find(identity);found!=known.end())for(const auto& state:found->second){if(offline_driver_compile_state(p,state)<0)++failed;else ++known_completed,++pipelines_done,++count;}
  if(!probe_only){size_t bytes=0;check(vkGetPipelineCacheData(dev.device,cache,&bytes,nullptr),"cache size");std::vector<uint8_t> data(bytes);check(vkGetPipelineCacheData(dev.device,cache,&bytes,data.data()),"cache data");if(bytes>(64u<<20))++failed;else if(count>=0)write_pool(pool_path(p.key,p.variant),data);record={p.key,p.variant,(uint64_t)ftell(pack),bytes,(uint64_t)std::max(count,0)};if(fwrite(data.data(),1,bytes,pack)!=bytes)++failed;entries.push_back(record);}
  if(probe_only&&failed==failed_before&&cache_misses==misses_before&&count>=0){save_cache_proof(pool_path(p.key,p.variant),digest,initial,{(uint64_t)count,libraries,computes,known_count});++proof_checked;}
  offline_driver_set_cache(VK_NULL_HANDLE);vkDestroyPipelineCache(dev.device,cache,nullptr);
 });if(programs_done%100==0)fprintf(stderr,"driver progress programs=%zu pipelines=%zu failures=%zu\n",programs_done,pipelines_done,failed);}
 const bool closed=fclose(pack)==0;fclose(identity_in);fprintf(stderr,"driver cache proof reused=%zu freshly_checked=%zu\n",proof_reused,proof_checked);
 if(failed||cache_misses||!closed||(!limit&&known_completed!=nknown)){fprintf(stderr,"incomplete driver cache: programs=%zu failures=%zu misses=%llu known=%zu/%llu\n",programs_done,failed,(unsigned long long)cache_misses,known_completed,(unsigned long long)nknown);return 8;}
 if(!probe_only){
  std::set<std::pair<uint64_t,uint64_t>> seen;
  for(const auto& item:entries)if(!seen.emplace(item.key,item.variant).second){fprintf(stderr,"duplicate driver program variant\n");return 8;}
  index=fopen((idxpath+".tmp").c_str(),"wb");if(!index)return 9;const uint64_t stamp=program_cache_stamp(),count=entries.size();
  bool ok=fwrite("OBDIX001",8,1,index)==1&&fwrite(&stamp,8,1,index)==1&&fwrite(&count,8,1,index)==1&&fwrite(entries.data(),sizeof(Entry),entries.size(),index)==entries.size();ok=fclose(index)==0&&ok;
  if(!ok||rename((packpath+".tmp").c_str(),packpath.c_str())||rename((idxpath+".tmp").c_str(),idxpath.c_str()))return 9;
 }
 fprintf(stdout,"{\"programs\":%zu,\"pipelines\":%zu,\"graphics_calls\":%llu,\"compute_calls\":%llu,\"libraries_expected\":%zu,\"libraries_completed\":%zu,\"compute_expected\":%zu,\"compute_completed\":%zu,\"known_expected\":%llu,\"known_completed\":%zu,\"substituted_networks\":%zu,\"failed\":%zu,\"cache_misses\":%llu,\"stamp\":\"%016llx\"}\n",programs_done,pipelines_done,(unsigned long long)graphics_calls,(unsigned long long)compute_calls,libraries_expected,libraries_completed,compute_expected,compute_completed,(unsigned long long)nknown,known_completed,substituted,failed,(unsigned long long)cache_misses,(unsigned long long)program_cache_stamp());
 return 0;
}
