// CPU preparation invokes the actual runtime translator, seed variants and program serializer.
// This translation unit intentionally includes the runtime implementation to inspect the seed inventory.
#define HYRULE_OFFLINE_TRANSLATOR 1
#include "../host/nvn_depth_mode.h"
#include "vk/vk_shader.cpp"
#include <cstdarg>
#include "vk/vk_programs.h"
#include "vk/program_info_wire.h"
#include "offline_state_requests.h"
#include <filesystem>
#include "offline_binding_replay.h"
#include "offline_reference_plan.h"
#include "offline_seed_catalog.h"
#include <sys/stat.h>
#include <unistd.h>
namespace {
std::string output_root;
uint64_t module_id=1;
VkResult fake_module(const VkShaderModuleCreateInfo*, VkShaderModule* out) { *out=reinterpret_cast<VkShaderModule>(module_id++); return VK_SUCCESS; }
void VKAPI_PTR drop_module(VkDevice,VkShaderModule,const VkAllocationCallbacks*) {}
int read_zero(uint64_t gpu,void* out,uint64_t size) { std::memset(out,0,size);for(const auto& [at,word]:offline_replay::uniform_words)if(at>=gpu && at+4<=gpu+size)std::memcpy(static_cast<uint8_t*>(out)+at-gpu,&word,4); return 1; }
int depth() { return HOS_NVN_INITIAL_DEPTH_MINUS_W; }
}
extern "C" DWORD GetModuleFileNameA(HMODULE,LPSTR out,DWORD cap) { auto p=output_root+"/offline-bank"; if(p.size()>=cap)return cap; std::memcpy(out,p.c_str(),p.size()+1);return p.size(); }
extern "C" DWORD GetFileAttributesA(LPCSTR path) { struct stat s{}; return stat(path,&s)==0?0:INVALID_FILE_ATTRIBUTES; }
extern "C" BOOL CreateDirectoryA(LPCSTR path,void*) { return mkdir(path,0755)==0 || errno==EEXIST; }
namespace vkx {
PFN_vkDestroyShaderModule vkDestroyShaderModule=drop_module;
PFN_vkGetPhysicalDeviceFormatProperties vkGetPhysicalDeviceFormatProperties=[](VkPhysicalDevice,VkFormat,VkFormatProperties*) { throw std::runtime_error("unexpected offline texture-format query"); };
}
namespace mkwvk {
Device dev;
ProgramCensus census;
thread_local UseCounters use_counters;
std::atomic<bool> programs_in_play{false};
bool ub_read(uint64_t gpu,void* out,uint64_t size) { return read_zero(gpu,out,size)!=0; }
bool memory_read_as_submitted(uint64_t,void* out,uint64_t size) { std::memset(out,0,size);return true; }
uint64_t gpu_pool_end(uint64_t) { return 0; }
uint64_t gpu_pool_start(uint64_t) { return 0; }
MkwVkHost callbacks{};
const MkwVkHost* host=&callbacks;
void logf(const char* fmt,...) { va_list v;va_start(v,fmt);vfprintf(stderr,fmt,v);va_end(v);fputc('\n',stderr); }
void logf_at(LogLevel,const char* fmt,...) { va_list v;va_start(v,fmt);vfprintf(stderr,fmt,v);va_end(v);fputc('\n',stderr); }
void module_id_learned(uint64_t,uint64_t,VkShaderModule) {}
bool scene_tonemap_on() { return false; } // both approved SDR profiles have hdr_tone_mapper=0
bool driver_faulted_program(uint64_t) { return false; }
void driver_faulted_module(uint64_t) {}
VkResult extern_guarded_shader_module(const VkShaderModuleCreateInfo* info,VkShaderModule* out) { return fake_module(info,out); }
}
namespace {
std::unique_ptr<mkwvk::Program> translate_request(const OfflineStateRequest& request,bool search,std::vector<std::vector<uint32_t>>& words,const mkwvk::Program* reference=nullptr,const std::vector<mkwvk::Program::Answer>* desired=nullptr) {
 using namespace mkwvk;
 offline_replay::clear();
 const int want[3]={request.mesh?7:0,1,request.mesh?6:-1};
 Code stages[8],primitive;const Code* by_stage[8]{};
 for(int k=0;k<4;++k) {
  if(!request.code[k])continue;
  auto it=seed.index.find(request.code[k]);if(it==seed.index.end())return nullptr;
  Code code=stage_of_seed(seed.stages[it->second]);if(!code.ok)return nullptr;
  if(k==3) {if(!code.header_only)return nullptr;primitive=std::move(code);continue;}
  if(want[k]<0 || code.stage!=want[k])return nullptr;
  stages[want[k]]=std::move(code);by_stage[want[k]]=&stages[want[k]];
 }
 if(!by_stage[want[0]])return nullptr;
 auto blank=std::make_unique<NvnState>();blank->nvattr=16;std::memcpy(blank->vattr,request.vattr,sizeof blank->vattr);
 if(reference && desired && !offline_replay::bind(*blank,*reference,*desired))return nullptr;
 auto p=std::make_unique<Program>();const Code* fs=by_stage[1];const Code* prim=request.code[3]?&primitive:nullptr;
 p->scene_tonemap=!request.mesh && scene_tonemap_for(fs);
 p->key=request.mesh?mesh_key(by_stage[6],*by_stage[7],fs,prim,request.color_types):graphics_key(*by_stage[0],fs,request.vattr,request.color_types,p->scene_tonemap);
 p->fallback=request.mesh && dev.uses_mesh_fallback(by_stage[6]!=nullptr);p->mesh=request.mesh && !p->fallback;
 std::memcpy(p->codes,request.code,sizeof p->codes);
 std::vector<uint8_t> questions(request.questions,request.questions+request.nquestions);
 std::vector<Program::Answer> answers(request.nanswers);
 for(size_t n=0;n<answers.size();++n) {uint32_t a=request.answers[n];answers[n]={uint16_t(a>>28),uint16_t(a>>12&0xffff),uint8_t(a&0xff),(a>>8&1)!=0};}
 const bool plain=!request.nanswers && !request.nquestions;
 if(!reference && !plain){questions_in=&questions;questions_at=0;answers_in=&answers;}
 seed_capture=&words;Shader::Backend::SPIRV::force_search_loads=search;
 if(request.mesh)translate_mesh_into(*p,*blank,by_stage[6],*by_stage[7],prim,fs,request.color_types);
 else translate_into(*p,*blank,by_stage[0],fs,nullptr,request.color_types);
 questions_in=nullptr;answers_in=nullptr;seed_capture=nullptr;Shader::Backend::SPIRV::force_search_loads=false;
 if(p->failed || (!reference && request.variant && portable_variant(*p)!=request.variant)) {
  logf("offline state variant refused: requested %016llx, actual %016llx, answers %u questions %u, plain %d",(unsigned long long)request.variant,(unsigned long long)portable_variant(*p),request.nanswers,request.nquestions,plain);return nullptr;
 }
 p->search_twin=search;p->variant=answers_hash(*p);return p;
}
}
int main(int argc,char** argv) {
 if(argc<2) { fprintf(stderr,"usage: offline_program_bank OUT [LIMIT]\n");return 2; }
 const bool reference_mode=std::string(argv[1])=="--reference-export";
 const bool states_mode=std::string(argv[1])=="--states";
 const bool lazy_verify=std::string(argv[1])=="--verify-lazy";
 const bool verify=lazy_verify || std::string(argv[1])=="--verify";
 if(verify && argc<3)return 2;
 output_root=argv[(verify||states_mode||reference_mode)?2:1]; const size_t limit=!verify && !states_mode && !reference_mode && argc>2?strtoull(argv[2],nullptr,10):0;
 using namespace mkwvk;
 callbacks.depth_minus_w=depth;callbacks.gpu_read=read_zero;
 dev.props.vendorID=0x1002;dev.driver_id=VK_DRIVER_ID_MESA_RADV;
 dev.props.limits.minStorageBufferOffsetAlignment=256;
 dev.props.limits.maxPerStageDescriptorSampledImages=4096;
 dev.props.limits.maxPerStageDescriptorSamplers=4096;dev.props.limits.maxPerStageResources=4096;
 dev.props.limits.maxDescriptorSetSampledImages=4096;dev.props.limits.maxDescriptorSetSamplers=4096;
 dev.subgroup_size=64;dev.subgroup_max=64;dev.sg32_stages=VK_SHADER_STAGE_COMPUTE_BIT|VK_SHADER_STAGE_FRAGMENT_BIT;
 dev.mesh_fallback=true;dev.native_mma=true;dev.vk12.shaderFloat16=true;
 dev.vk12.shaderSampledImageArrayNonUniformIndexing=true;
 dev.vk12.shaderStorageImageArrayNonUniformIndexing=true;
 dev.vk12.shaderUniformTexelBufferArrayNonUniformIndexing=true;
 dev.vk12.shaderStorageTexelBufferArrayNonUniformIndexing=true;
 dev.features.shaderInt64=true;dev.features.robustBufferAccess=true;
 dev.float_atomic_add=false;
 dev.fixes=vendor_fixes({0x1002,VK_DRIVER_ID_MESA_RADV,VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU,""});
 vendor_fixes_env(dev.fixes,[](const char* n){return getenv(n);});
 using namespace Shader::Backend::SPIRV;
 configure_offline_table();frag_nan_guard=true;position_invariant=true;
 fetch_bounds=dev.fixes.fetch_bounds;nan_bits=dev.fixes.nan_bits;fetch_bounds_buffers=false;
 mma_software=true;
 fprintf(stderr,"target translator %016llx, cache %016llx\n",(unsigned long long)HYRULE_SHADER_STAMP,(unsigned long long)program_cache_stamp());
 if(verify) {
  disk_init();size_t count=0,failed_read=0;
  if(!disk_on || !disk_in)return 6;
  if(lazy_verify) {
   const std::string meta=output_root+"/cache/hyrule_programs.meta.bin";
   FILE* mi=fopen((output_root+"/cache/hyrule_programs.meta.idx").c_str(),"rb");char magic[8];uint64_t stamp=0,count=0;
   if(!mi || fread(magic,1,8,mi)!=8 || memcmp(magic,"OBMIDX02",8) || fread(&stamp,8,1,mi)!=1 || stamp!=program_cache_stamp() || fread(&count,8,1,mi)!=1 || count>1000000)return 13;
   std::vector<std::array<uint64_t,4>> blocks(count);if(fread(blocks.data(),sizeof blocks[0],count,mi)!=count)return 13;fclose(mi);program_cache_metadata_layer(meta,blocks);
  }
  size_t light_records=0,completed_records=0;
  for(const auto& [key,recs]:disk_records)for(const auto& rec:recs) {
   std::vector<std::unique_ptr<Program>> got;
   program_cache_read(disk_in,nullptr,key,{rec},got);
   if(got.size()!=1) {++failed_read;continue;}
   auto& p=*got[0];
   if(lazy_verify && p.compute && !p.substituted_network) {
    const uint64_t before=module_id;
    auto light=program_cache_read_light(disk_in,nullptr,key,rec);
    if(!light || module_id!=before || light->variant!=p.variant || light->stages.size()!=p.stages.size() || light->questions!=p.questions || light->answers.size()!=p.answers.size()) {++failed_read;continue;}
    for(size_t n=0;n<p.stages.size();++n) {
     std::vector<uint8_t> a,b;info_wire::write(a,p.stages[n].info);info_wire::write(b,light->stages[n].info);
     if(a!=b || p.stages[n].c1!=light->stages[n].c1 || light->stages[n].module)++failed_read;
    }
    ++light_records;
    if(completed_records==0) {
     if(!program_cache_complete_unshared(*light,disk_in) || !light->stages[0].module || module_id!=before+1)++failed_read;
     ++completed_records;
    }
   }

   if(p.substituted_network && (!p.failed || !p.compute || !p.stages.empty()))++failed_read;
   if(p.variant!=answers_hash(p))++failed_read;
   for(auto& stage:p.stages) {std::vector<uint8_t> bytes;info_wire::write(bytes,stage.info);Shader::Info round;if(!info_wire::read(bytes.data(),bytes.size(),round))++failed_read;}
   ++count;
  }
  fprintf(stderr,"VERIFY records=%zu light=%zu completed=%zu failed=%zu\n",count,light_records,completed_records,failed_read);return failed_read?7:0;
 }
 if(std::string(argv[1])=="--selftest-preimage") {
  Program reference;reference.stages.emplace_back();auto& stage=reference.stages[0];stage.nvn_stage=1;stage.vk_stage=VK_SHADER_STAGE_FRAGMENT_BIT;
  std::vector<Program::Answer> base;
  for(uint16_t i=0;i<30;++i){Shader::TextureDescriptor d{};d.type=Shader::TextureType::Color2D;d.type_fixed=true;d.count=1;d.cbuf_index=2;d.cbuf_offset=0x168+8*i;d.shift_left=20;d.has_secondary=true;d.secondary_cbuf_index=2;d.secondary_cbuf_offset=0x168+8*i;d.secondary_shift_left=0;stage.info.texture_descriptors.push_back(d);base.push_back({0,i,2,false});}
  auto wanted=base;for(size_t n:{1u,7u,19u,28u})wanted[n].type|=128;
  std::vector<Program::Answer> recovered;if(!offline_replay::preimage(reference,base,answers_hash_of(wanted),recovered) || answers_hash_of(recovered)!=answers_hash_of(wanted))return 25;
  auto bindings=std::make_unique<NvnState>();if(!offline_replay::bind(*bindings,reference,recovered))return 26;
  for(const auto& a:recovered){const uint32_t handle=descriptor_handle(*bindings,stage,stage.info.texture_descriptors[a.desc]);if(handle_is_integer(handle)!=bool(a.type&128) || handle_texture_type(handle)!=Shader::TextureType::Color2D)return 27;}
  Program tied;tied.stages.emplace_back();auto& ts=tied.stages[0];ts.nvn_stage=1;ts.vk_stage=VK_SHADER_STAGE_FRAGMENT_BIT;
  for(uint16_t i=0;i<4;++i){Shader::TextureDescriptor d{};d.type=Shader::TextureType(i<2?2:3);d.type_fixed=true;d.count=i==1?64:1;d.handle_program=0;ts.info.texture_descriptors.push_back(d);if(i!=1)tied.answers.push_back({0,i,uint8_t(d.type),false});}
  for(uint16_t hole:{0u,3u}){std::vector<Program::Answer> historical;size_t n=0;for(uint16_t i=0;i<4;++i)if(i!=hole)historical.push_back({0,i,uint8_t(n++==0?2:3),false});if(!offline_replay::tied_preimage(tied,answers_hash_of(historical),recovered) || answers_hash_of(recovered)!=answers_hash_of(historical))return 28;}
  Program legacy;legacy.stages.emplace_back();auto& ls=legacy.stages[0];ls.nvn_stage=1;ls.vk_stage=VK_SHADER_STAGE_FRAGMENT_BIT;
  for(uint16_t i=0;i<4;++i){Shader::TextureDescriptor d{};d.type=Shader::TextureType(i==2?2:3);d.type_fixed=true;d.count=1;d.handle_program=i==3?~0u:0;d.cbuf_offset=i==3?0x520:0;ls.info.texture_descriptors.push_back(d);legacy.answers.push_back({0,i,uint8_t(d.type),false});}
  auto historical=legacy.answers;std::swap(historical[1].type,historical[2].type);if(!offline_replay::tied_preimage(legacy,answers_hash_of(historical),recovered) || answers_hash_of(recovered)!=answers_hash_of(historical) || recovered.back().desc!=3 || recovered.back().type!=legacy.answers.back().type)return 29;
  auto old_dimension=legacy.answers;old_dimension.back().type=2;if(!offline_replay::fixed_dimension_preimage(legacy,legacy.answers,answers_hash_of(old_dimension),recovered) || recovered.back().type!=2)return 30;
  Shader::TextureDescriptor ordinary{};ordinary.type=Shader::TextureType::Color2D;ordinary.type_fixed=true;ordinary.count=1;ordinary.cbuf_index=2;ordinary.cbuf_offset=0x168;ls.info.texture_descriptors.push_back(ordinary);legacy.answers.push_back({0,4,2,false});old_dimension=legacy.answers;old_dimension[3].type=2;old_dimension[4].type=3;if(!offline_replay::fixed_dimension_preimage(legacy,legacy.answers,answers_hash_of(old_dimension),recovered) || answers_hash_of(recovered)!=answers_hash_of(old_dimension))return 31;
  fprintf(stderr,"SELFTEST FNV preimage, live NVN replay, tied permutations and two fixed-dimension canonical equivalents passed\n");return 0;
 }
 if(std::string(argv[1])=="--identity") {
  printf("{\"translator_stamp\":\"%016llx\",\"cache_stamp\":\"%016llx\",\"metadata_wire_version\":2,\"depth_minus_w\":%d,\"graphics_table_mode\":%d,\"layout\":\"ps5\",\"ssbo_alignment\":%llu,\"subgroup_max\":%u,\"sg32_stages\":%u}\n",(unsigned long long)HYRULE_SHADER_STAMP,(unsigned long long)program_cache_stamp(),depth(),graphics_table_loads,(unsigned long long)storage_binding_align(),dev.subgroup_max,unsigned(dev.sg32_stages));return 0;
 }
 size_t n=seed_open();if(!n) return 3;
 if(reference_mode) {
  if(argc<4 || handle_tables_on())return 20;
  FILE* in=fopen(argv[3],"rb");if(!in)return 20;char magic[8];uint64_t total=0;
  if(fread(magic,1,8,in)!=8 || memcmp(magic,"OBSTATE1",8) || fread(&total,8,1,in)!=1 || total>1000000)return 20;
  FILE* plans=fopen((output_root+"/plans.bin").c_str(),"wb"),*rows=fopen((output_root+"/rows.bin").c_str(),"wb");if(!plans || !rows)return 20;
  fwrite("OBPLAN01",1,8,plans);uint64_t unique=0;fwrite(&unique,8,1,plans);fwrite("OBPROWS1",1,8,rows);fwrite(&total,8,1,rows);
  std::unordered_map<uint64_t,uint64_t> seen;size_t failed=0;
  for(uint64_t row=0;row<total;++row){
   OfflineStateRequest request{};if(fread(&request,sizeof request,1,in)!=1)return 20;
   uint64_t fingerprint=hash_bytes(request.code,sizeof request.code);fingerprint=hash_bytes(request.color_types,8,fingerprint);
   for(uint32_t attr:request.vattr){auto t=attribute_type_of(attr);fingerprint=hash_bytes(&t,sizeof t,fingerprint);}
   uint64_t plan_id=0;
   if(auto it=seen.find(fingerprint);it!=seen.end())plan_id=it->second;
   else {
    request.variant=0;request.nanswers=request.nquestions=0;
    std::vector<std::vector<uint32_t>> words;auto p=translate_request(request,false,words);
    if(!p){++failed;return 21;}
    std::vector<uint8_t> bytes;
    const auto put=[&](auto value){auto b=reinterpret_cast<const uint8_t*>(&value);bytes.insert(bytes.end(),b,b+sizeof value);};
    put(p->key);put(portable_variant(*p));put(uint32_t(p->fallback));put(uint32_t(p->stages.size()));
    for(const auto& stage:p->stages){put(uint32_t(stage.nvn_stage));put(uint32_t(stage.vk_stage));std::vector<uint8_t> info;info_wire::write(info,stage.info);put(uint64_t(info.size()));bytes.insert(bytes.end(),info.begin(),info.end());put(uint64_t(stage.c1.size()));bytes.insert(bytes.end(),stage.c1.begin(),stage.c1.end());}
    const auto answers=answers_portable(*p);put(uint32_t(answers.size()));
    for(const auto& a:answers)put(uint32_t(uint32_t(a.stage)<<28|uint32_t(a.desc)<<12|uint32_t(a.image)<<8|a.type));
    put(uint32_t(p->questions.size()));bytes.insert(bytes.end(),p->questions.begin(),p->questions.end());
    uint64_t size=bytes.size();fwrite(&size,8,1,plans);fwrite(bytes.data(),1,bytes.size(),plans);plan_id=unique++;seen.emplace(fingerprint,plan_id);
   }
   fwrite(&row,8,1,rows);fwrite(&plan_id,8,1,rows);
   if(row%1000==0){fflush(plans);fflush(rows);fprintf(stderr,"REFERENCE %llu/%llu unique=%llu failed=%zu\n",(unsigned long long)row,(unsigned long long)total,(unsigned long long)unique,failed);}
  }
  fseek(plans,8,SEEK_SET);fwrite(&unique,8,1,plans);fclose(plans);fclose(rows);fclose(in);seed_close();return failed?21:0;
 }
 if(states_mode) {
  if(argc<4)return 2;
  FILE* in=fopen(argv[3],"rb");if(!in)return 8;
  char magic[8];uint64_t total=0;
  if(fread(magic,1,8,in)!=8 || memcmp(magic,"OBSTATE1",8) || fread(&total,8,1,in)!=1 || total>1000000)return 9;
  size_t lo=0,hi=size_t(total);const char* reference_plans=nullptr,*reference_rows=nullptr,*seed_banks=nullptr;size_t numeric=0;
  for(int arg=4;arg<argc;++arg){std::string option=argv[arg];if(option=="--reference-plans" && arg+1<argc)reference_plans=argv[++arg];else if(option=="--reference-rows" && arg+1<argc)reference_rows=argv[++arg];else if(option=="--seed-banks" && arg+1<argc)seed_banks=argv[++arg];else {size_t value=strtoull(argv[arg],nullptr,10);if(numeric++==0)lo=value;else hi=std::min<size_t>(size_t(total),value);}}
  std::vector<offline_reference::Plan> reference;std::vector<uint64_t> reference_map;
  if((reference_plans || reference_rows) && (!reference_plans || !reference_rows || !offline_reference::load(reference_plans,reference_rows,reference,reference_map) || reference_map.size()!=total))return 22;
  if(seed_banks && !offline_seed::open(seed_banks))return 23;
  FILE* known=fopen((output_root+"/known_states.bin").c_str(),"wb");if(!known)return 10;
  fwrite("OBKNOWN1",1,8,known);uint64_t completed=0;fwrite(&completed,8,1,known);
  FILE* report=fopen((output_root+"/states-inventory.jsonl").c_str(),"w");if(!report)return 10;
  std::unordered_map<uint64_t,std::pair<uint64_t,uint64_t>> made;
  size_t failed=0;
  std::unordered_map<uint64_t,std::vector<Program::Answer>> recorded_patterns;
  if(!reference.empty()) {
   const long begin=ftell(in);
   for(size_t row=0;row<total;++row){OfflineStateRequest request{};if(fread(&request,sizeof request,1,in)!=1)return 9;if(!request.nanswers || request.nanswers>24)continue;std::vector<Program::Answer> answers;for(uint32_t n=0;n<request.nanswers;++n){uint32_t a=request.answers[n];answers.push_back({uint16_t(a>>28),uint16_t(a>>12&65535),uint8_t(a&255),(a>>8&1)!=0});}if(answers_hash_of(answers)!=request.variant)continue;uint64_t id=hash_bytes(request.code,sizeof request.code);id=hash_bytes(&request.variant,8,id);recorded_patterns.emplace(id,std::move(answers));}
   fseek(in,begin,SEEK_SET);
  }
  for(size_t row=0;row<total;++row) {
   OfflineStateRequest request{};if(fread(&request,sizeof request,1,in)!=1)return 9;
   if(row<lo || row>=hi)continue;
   if(request.nanswers>24 || request.nquestions>32)return 9;
   uint64_t identity=hash_bytes(request.code,sizeof request.code);identity=hash_bytes(&request.variant,8,identity);
   for(uint32_t attr:request.vattr){auto t=attribute_type_of(attr);identity=hash_bytes(&t,sizeof t,identity);}
   identity=hash_bytes(request.color_types,8,identity);identity=hash_bytes(request.answers,request.nanswers*4,identity);identity=hash_bytes(request.questions,request.nquestions,identity);
   uint64_t key=0,variant=0;
   if(auto it=made.find(identity);it!=made.end()){key=it->second.first;variant=it->second.second;}
   else {
    std::vector<std::vector<uint32_t>> words;std::unique_ptr<Program> p;const Program* ref=nullptr;std::vector<Program::Answer> desired;const std::vector<Program::Answer>* replay_values=nullptr;const Program* reused=nullptr;
    if(!reference.empty()) {
     const auto& plan=reference[reference_map[row]];ref=plan.program.get();
     if(seed_banks){const auto* current=offline_seed::get(ref->key);if(current && (!request.variant || portable_variant(*current)==request.variant))reused=current;}
     if(!reused) {
     if(!request.variant || request.variant==plan.natural)desired=plan.portable;
     else if(request.nanswers){replay_values=&desired;for(size_t n=0;n<request.nanswers;++n){uint32_t a=request.answers[n];desired.push_back({uint16_t(a>>28),uint16_t(a>>12&65535),uint8_t(a&255),(a>>8&1)!=0});}if(answers_hash_of(desired)!=request.variant)desired.clear();}
     else {
      replay_values=&desired;
      const Program* current=seed_banks?offline_seed::get(ref->key):nullptr;
      if(current && offline_replay::preimage(*current,answers_portable(*current),request.variant,desired))ref=current;
      else {uint64_t pattern=hash_bytes(request.code,sizeof request.code);pattern=hash_bytes(&request.variant,8,pattern);if(auto found=recorded_patterns.find(pattern);found!=recorded_patterns.end())desired=found->second;else if(!offline_replay::preimage(*ref,plan.portable,request.variant,desired) && current) {if(offline_replay::fixed_dimension_preimage(*ref,plan.portable,request.variant,desired)){}else if(offline_replay::fixed_dimension_preimage(*current,answers_portable(*current),request.variant,desired))ref=current;else if(offline_replay::tied_preimage(*ref,request.variant,desired)){}else if(offline_replay::tied_preimage(*current,request.variant,desired))ref=current;else offline_replay::legacy_preimage(*ref,*current,plan.portable,request.variant,desired);}}
     }
     if(!desired.empty() || !request.variant || !plan.natural) {
      if(seed_banks) {
       const Program* candidate=offline_seed::get(ref->key);
       if(candidate) {
        bool valid=!replay_values;
        if(replay_values){auto bindings=std::make_unique<NvnState>();bindings->nvattr=16;std::memcpy(bindings->vattr,request.vattr,sizeof bindings->vattr);valid=offline_replay::bind(*bindings,*ref,*replay_values) && still_valid(*bindings,*candidate);}
        if(valid)reused=candidate;
       }
      }
      if(!reused)p=translate_request(request,false,words,ref,replay_values);
     }
     }
    } else p=translate_request(request,false,words);
    if(!p && !reused) {++failed;logf("semantic state %zu refused: %s",row,offline_replay::last_error);fprintf(report,"{\"row\":%zu,\"status\":\"failed-state-variant\"}\n",row);continue;}
    key=reused?reused->key:p->key;variant=reused?reused->variant:p->variant;
    if(p)program_cache_save(*p,words);
    if(p && Shader::Backend::SPIRV::graphics_table_loads) {
     words.clear();auto twin=translate_request(request,true,words,ref,replay_values);
     if(!twin){++failed;fprintf(report,"{\"row\":%zu,\"status\":\"failed-state-search\"}\n",row);continue;}
     program_cache_save(*twin,words);
    }
    made.emplace(identity,std::make_pair(key,variant));
   }
   fwrite(&key,8,1,known);fwrite(&variant,8,1,known);fwrite(&request,sizeof request,1,known);++completed;
   fprintf(report,"{\"row\":%zu,\"key\":\"%016llx\",\"variant\":\"%016llx\",\"status\":\"translated\"}\n",row,(unsigned long long)key,(unsigned long long)variant);
   if(row%100==0){fflush(report);fprintf(stderr,"STATES %zu/%llu failed=%zu\n",row,(unsigned long long)total,failed);}
  }
  fseek(known,8,SEEK_SET);fwrite(&completed,8,1,known);fclose(known);fclose(report);fclose(in);seed_close();
  fprintf(stderr,"STATES RESULT completed=%llu expected=%zu failed=%zu\n",(unsigned long long)completed,hi-lo,failed);return failed || completed!=hi-lo?11:0;
 }

 FILE* report=fopen((output_root+"/inventory.jsonl").c_str(),"w");if(!report)return 4;
 size_t failed=0,skipped=0,records=0,capped=0,substituted=0;
 for(size_t i=argc>3?strtoull(argv[3],nullptr,10):0;i<n && (!limit || i<limit);++i) {
  if(seed_is_compute(i)) {
   const int64_t left_before=st_left_out.load();
   auto r=seed_compute(i,65536,[&](Program& p){ ++records; fprintf(report,"{\"program\":%zu,\"key\":\"%016llx\",\"variant\":\"%016llx\",\"compute\":true,\"status\":\"translated\"}\n",i,(unsigned long long)p.key,(unsigned long long)p.variant); });
   if(r.failed) {
    if(st_left_out.load()==left_before+1) {
     Program replacement;replacement.compute=true;replacement.substituted_network=true;replacement.failed=true;
     for(uint32_t st:seed.programs[i])if((seed.stages[st].stage&7)==5)replacement.key=seed.stages[st].key;
     program_cache_save(replacement,{});++records;++substituted;
     fprintf(report,"{\"program\":%zu,\"key\":\"%016llx\",\"status\":\"substituted-network\",\"reason\":\"actual-runtime-network_left_out\",\"replacement\":\"vk_draw.cpp::upscale_stub/movie_upscale; earlier network passes intentionally omitted as runtime\"}\n",i,(unsigned long long)replacement.key);
    } else {++failed;fprintf(report,"{\"program\":%zu,\"status\":\"failed-compute\"}\n",i);}
   }
   if(r.capped)++capped;
  } else {
   for(int a=0;a<3;++a) {
    auto p=seed_program(i,a);
    if(p) { if(p->failed) {++failed;fprintf(report,"{\"program\":%zu,\"inputs\":%d,\"status\":\"failed-graphics\"}\n",i,a);}
      else {
       ++records;fprintf(report,"{\"program\":%zu,\"key\":\"%016llx\",\"variant\":\"%016llx\",\"inputs\":%d,\"fallback\":%s,\"status\":\"translated\"}\n",i,(unsigned long long)p->key,(unsigned long long)p->variant,a,p->fallback?"true":"false");
       if(graphics_table_loads) {
        auto base=disk_records.extract(p->key);
        std::vector<std::vector<uint32_t>> words;
        seed_capture=&words;force_search_loads=true;
        auto twin=seed_program(i,a);
        seed_capture=nullptr;force_search_loads=false;
        if(!base.empty())disk_records.insert(std::move(base));
        if(!twin || twin->failed || words.size()!=twin->stages.size()) {
         ++failed;fprintf(report,"{\"program\":%zu,\"inputs\":%d,\"status\":\"failed-search-twin\"}\n",i,a);
        } else {
         twin->search_twin=true;twin->variant=answers_hash(*twin);program_cache_save(*twin,words);++records;
         fprintf(report,"{\"program\":%zu,\"key\":\"%016llx\",\"variant\":\"%016llx\",\"inputs\":%d,\"search_twin\":true,\"status\":\"translated\"}\n",i,(unsigned long long)twin->key,(unsigned long long)twin->variant,a);
        }
       }
      }
    } else if(a==0) {++skipped;fprintf(report,"{\"program\":%zu,\"status\":\"skipped-base\"}\n",i);}
   }
  }
  if(i%100==0) { fflush(report);fprintf(stderr,"progress %zu/%zu records=%zu failed=%zu skipped=%zu\n",i,n,records,failed,skipped); }
 }
 seed_close();fclose(report);
 fprintf(stderr,"RESULT records=%zu failed=%zu skipped=%zu capped=%zu substituted=%zu\n",records,failed,skipped,capped,substituted);
 return failed||skipped||capped?5:0;
}
