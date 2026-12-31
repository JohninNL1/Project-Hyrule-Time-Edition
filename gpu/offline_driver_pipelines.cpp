// The offline compiler deliberately uses the renderer's real layout/pipeline recipes.
// This separate translation unit keeps its anonymous helpers available to the bridge.
#include "vk/vk_draw.cpp"
#include "vk/vk_progcache.h"
#include "offline_state_requests.h"
namespace mkwvk {
void offline_driver_set_cache(VkPipelineCache cache) { pcache=cache; }
int offline_driver_compile(Program& p) {
 if(p.failed || p.stages.empty())return -1;
 ensure_layout(p);if(!p.layout)return -1;
 int count=0;
 if(p.compute) {
  const auto ci=compute_pipeline_info(p,false);VkPipeline pipeline{};
  if(cached_compute(&ci,&pipeline)!=VK_SUCCESS || !pipeline)return -1;
  vkDestroyPipeline(dev.device,pipeline,nullptr);return 1;
 }
 if(p.fallback) {
  if(!fallback_compute_pipelines(p))return -1;
  for(auto pipeline:p.fallback_compute)if(pipeline){++count;vkDestroyPipeline(dev.device,pipeline,nullptr);}
  p.fallback_compute.clear();
  // The fallback's graphics half is a runtime vertex stage plus its real fragment stage.
  // Its vertex module is completed by program_cache_complete_graphics below.
  if(!program_cache_complete_graphics(p))return -1;
 }
 NvnState blank{};blank.nvattr=16;Targets targets{};
 auto pipeline=build_graphics(p,blank,targets,VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,1);
 if(!pipeline)return -1;++count;vkDestroyPipeline(dev.device,pipeline,nullptr);
 const auto samples=dev.props.limits.framebufferColorSampleCounts|dev.props.limits.framebufferDepthSampleCounts;
 for(uint32_t sample=1;sample<=64;sample<<=1)if(samples&sample){
  targets.samples=(VkSampleCountFlagBits)sample;
  pipeline=build_graphics(p,blank,targets,VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,2);
  if(!pipeline)return -1;
  ++count;vkDestroyPipeline(dev.device,pipeline,nullptr);
 }
 return count;
}
int offline_driver_compile_note(Program& p,const PipeNote& note) {
 ensure_layout(p);
 const auto pipeline=build_graphics(p,note.s,note_targets(note),(VkPrimitiveTopology)note.topo);
 if(!pipeline)return -1;
 vkDestroyPipeline(dev.device,pipeline,nullptr);return 1;
}
bool offline_driver_self_test() {
 Program p{};p.key=1;
 Stage v;v.vk_stage=VK_SHADER_STAGE_VERTEX_BIT;v.module=make_module(std::vector<uint32_t>(std::begin(CLEAR_VERT_SPV),std::end(CLEAR_VERT_SPV)));
 Stage f;f.vk_stage=VK_SHADER_STAGE_FRAGMENT_BIT;f.info.stores_frag_color[0]=15;f.module=make_module(std::vector<uint32_t>(std::begin(CLEAR_F_FRAG_SPV),std::end(CLEAR_F_FRAG_SPV)));
 p.stages.push_back(std::move(v));p.stages.push_back(std::move(f));
 const bool graphics_ok=offline_driver_compile(p)>1;
 // Minimal standard compute entry point; no resource layout or driver-specific SPIR-V.
 static const uint32_t cs[]={0x07230203,0x00010000,0,6,0,0x00020011,1,0x0003000e,0,1,0x0005000f,5,4,0x6e69616d,0,0x00060010,4,17,1,1,1,0x00020013,1,0x00030021,2,1,0x00050036,1,4,0,2,0x000200f8,5,0x000100fd,0x00010038};
 Program compute{};compute.key=2;compute.compute=true;compute.workgroup[0]=compute.workgroup[1]=compute.workgroup[2]=1;
 Stage c;c.vk_stage=VK_SHADER_STAGE_COMPUTE_BIT;c.module=make_module(std::vector<uint32_t>(std::begin(cs),std::end(cs)));compute.stages.push_back(std::move(c));
 return graphics_ok&&offline_driver_compile(compute)==1;
}
}

namespace mkwvk {
static_assert(sizeof(OfflineStateRequest)==sizeof(StateRec));
static_assert(offsetof(OfflineStateRequest,questions)==offsetof(StateRec,questions));
static_assert(offsetof(OfflineStateRequest,color_types)==offsetof(StateRec,color_types));
size_t offline_driver_export_states(const char* path,const char* output) {
 FILE* input=fopen(path,"rb");if(!input)throw std::runtime_error("state input missing");
 char magic[8];uint32_t stride=0;bool valid=fread(magic,8,1,input)==1&&!memcmp(magic,"HKSTATE2",8)&&fread(&stride,4,1,input)==1&&stride==sizeof(StateRec2);
 size_t expected=0,compute=0;StateRec2 raw{};
 if(valid)for(;;){const size_t bytes=fread(&raw,1,sizeof raw,input);if(!bytes)break;if(bytes!=sizeof raw||raw.kind>StateRec2::kCompute){valid=false;break;}if(!raw.kind)++expected;else if(raw.code[0])++compute;else {valid=false;break;}}
 valid=valid&&!ferror(input);fclose(input);
 if(!valid)throw std::runtime_error("truncated or invalid portable HKSTATE2 input");
 int version=0;const auto states=state_list_read(path,&version);
 if(version!=2||states.size()!=expected)throw std::runtime_error("portable state inventory has unsupported or invalid records");
 fprintf(stderr,"state input coverage graphics=%zu compute=%zu rejected=0\n",expected,compute);
 FILE* f=fopen(output,"wb");if(!f)throw std::runtime_error("cannot export state requests");
 const uint64_t count=states.size();bool ok=fwrite("OBSTATE1",8,1,f)==1 && fwrite(&count,8,1,f)==1;
 for(const auto& state:states)ok=fwrite(&state,sizeof state,1,f)==1&&ok;
 ok=fclose(f)==0&&ok;if(!ok)throw std::runtime_error("incomplete state request export");return count;
}
}

namespace mkwvk {
int offline_driver_compile_state(Program& p,const OfflineStateRequest& r) {
 NvnState s{};
 for(int k=0;k<16;k++)s.vattr[k]=r.vattr[k],s.vstream[k].stride=r.stride[k],s.vstream[k].divisor=r.divisor[k];
 s.nvattr=(int)r.nvattr;for(int k=0;k<8;k++)std::memcpy(&s.blend[k],&r.blend[k],8);
 s.color.blend_en=r.blend_en;s.chmask.mask=r.chmask;s.poly.mode=r.poly_mode;s.depth_clamp=r.depth_clamp!=0;s.ms.a2c=(uint8_t)r.a2c;
 Targets at{};at.n=(int)r.n;at.samples=(VkSampleCountFlagBits)r.samples;at.depth_format=(VkFormat)r.depth_format;at.depth=r.has_depth?(Texture*)1:nullptr;
 for(int k=0;k<8;k++)at.color_format[k]=(VkFormat)r.color_format[k];
 const auto topology=pipeline_topology(p,(VkPrimitiveTopology)r.topo);
 ensure_layout(p);auto pipeline=build_graphics(p,s,at,topology);
 if(!pipeline)return -1;vkDestroyPipeline(dev.device,pipeline,nullptr);return 1;
}
}

namespace mkwvk {
size_t offline_driver_library_count(const Program& p){
 if(p.compute)return 0;size_t count=1;const auto samples=dev.props.limits.framebufferColorSampleCounts|dev.props.limits.framebufferDepthSampleCounts;
 for(uint32_t sample=1;sample<=64;sample<<=1)count+=(samples&sample)!=0;return count;
}
bool offline_driver_probe_link(Program& p){
 if(p.compute||p.substituted_network)return true;
 const auto clear=[] {for(auto& [key,pipeline]:gpl_libs)if(pipeline)vkDestroyPipeline(dev.device,pipeline,nullptr);gpl_libs.clear();};
 clear();bool ok=true;NvnState blank{};blank.nvattr=16;
 for(VkFormat format:{VK_FORMAT_R8G8B8A8_UNORM,VK_FORMAT_R16G16B16A16_SFLOAT}){
  Targets target{};target.n=1;target.color_format[0]=format;uint64_t cold[2]{};
  auto pipeline=gpl_link(p,blank,target,VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,cold);
  if(!pipeline||cold[0]||cold[1])ok=false;if(pipeline)vkDestroyPipeline(dev.device,pipeline,nullptr);
 }
 clear();return ok;
}
}
