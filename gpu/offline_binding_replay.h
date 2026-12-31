// Host preparation only: replay logical texture types through the real NVN banks/registrations.
#pragma once
#include <map>
#include <bit>
#include <unordered_map>
namespace offline_replay {
inline std::unordered_map<uint64_t,uint32_t> uniform_words;
inline const char* last_error="";
inline std::vector<uint32_t> registered;
inline void clear() {
 uniform_words.clear();
 for(uint32_t id:registered){nvn_tex tex{};tex.serial=id;tex.d.width=tex.d.height=4;tex.d.depth=1;tex.d.target=NVN_TEXTURE_TARGET_2D;tex.d.format=NVN_FORMAT_R32F;mkwvk::register_texture_copy(int(id),tex,nullptr);}
 registered.clear();
}
inline bool bind(mkwvk::NvnState& state,const mkwvk::Program& reference,const std::vector<mkwvk::Program::Answer>& portable) {
 using namespace mkwvk;clear();last_error="binding assignment";
 const auto answers=answers_here(reference,portable);if(!answers_fit(reference,answers))return false;
 std::map<std::tuple<int,uint32_t,uint32_t>,uint32_t> words;uint32_t next=0x1001;
 const auto assign=[&](int stage,uint32_t bank,uint32_t offset) {
  auto key=std::make_tuple(stage,bank,offset);if(words.count(key))return;
  uint32_t value=next++;words.emplace(key,value);
  if(bank==2 && !(offset&7)) {
   if(offset>=0x568 && offset<0x568+8*128)state.samp[stage][(offset-0x568)/8]=value;
   else if(offset>=0x168 && offset<0x168+8*128)state.tex[stage][(offset-0x168)/8]=value;
   else if(offset>=0x120 && offset<0x120+8*9)state.img[stage][(offset-0x120)/8]=value;
   else if(offset>=0x20 && offset<0x20+8*32)state.tex[stage][(offset-0x20)/8]=value;
  } else if(bank>=3 && bank<19){auto& buffer=state.ubo[stage][bank-3];buffer.addr=0x500000000ull+uint64_t(stage)*0x100000+uint64_t(bank)*0x10000;buffer.size=0x10000;uniform_words[buffer.addr+offset]=value;}
 };
 for(const auto& a:answers){const auto& stage=reference.stages[a.stage];if(stage.nvn_stage<0 || stage.nvn_stage>=kNvnStages)return false;if(a.image){const auto& d=stage.info.image_descriptors[a.desc];if(d.handle_program==~0u)assign(stage.nvn_stage,d.cbuf_index,d.cbuf_offset);}else{const auto& d=stage.info.texture_descriptors[a.desc];if(d.handle_program!=~0u)continue;assign(stage.nvn_stage,d.cbuf_index,d.cbuf_offset);if(d.has_secondary)assign(stage.nvn_stage,d.secondary_cbuf_index,d.secondary_cbuf_offset);}}
 struct Want {int dimension=-1,integer=-1;};std::map<uint32_t,Want> wanted;
 for(const auto& a:answers){
  const auto& stage=reference.stages[a.stage];bool fixed=false,depth=false;uint32_t handle=0,program=~0u;
  if(a.image){const auto& d=stage.info.image_descriptors[a.desc];program=d.handle_program;fixed=true;handle=descriptor_handle(state,stage,d);}
  else{const auto& d=stage.info.texture_descriptors[a.desc];program=d.handle_program;fixed=d.type_fixed;depth=d.is_depth && !d.is_integer;handle=descriptor_handle(state,stage,d);}
  const int dim=a.type&127,dimension=(a.image || (fixed && dim!=7 && dim!=8))?-1:dim,integer=depth?-1:((a.type&128)!=0);
  if(program!=~0u){if(integer!=1 && dim!=7 && dim!=8)continue;last_error="nondefault computed handle";return false;}
  if(!handle){if((dimension<0 || dimension==2) && integer!=1)continue;last_error="nondefault zero handle";return false;}
  auto [it,fresh]=wanted.emplace(handle&0xfffff,Want{dimension,integer});
  if(!fresh){if(dimension>=0 && it->second.dimension>=0 && dimension!=it->second.dimension){last_error="conflicting dimensions for shared handle";return false;}if(integer>=0 && it->second.integer>=0 && integer!=it->second.integer){last_error="conflicting integer types for shared handle";return false;}if(dimension>=0)it->second.dimension=dimension;if(integer>=0)it->second.integer=integer;}
 }
 constexpr int targets[]={NVN_TEXTURE_TARGET_1D,NVN_TEXTURE_TARGET_1D_ARRAY,NVN_TEXTURE_TARGET_2D,NVN_TEXTURE_TARGET_2D_ARRAY,NVN_TEXTURE_TARGET_3D,NVN_TEXTURE_TARGET_CUBEMAP,NVN_TEXTURE_TARGET_CUBEMAP_ARRAY,NVN_TEXTURE_TARGET_BUFFER,NVN_TEXTURE_TARGET_RECTANGLE};
 for(const auto& [id,w]:wanted){int dim=w.dimension<0?2:w.dimension;if(dim<0 || dim>8)return false;nvn_tex tex{};tex.serial=id;tex.d.width=tex.d.height=4;tex.d.depth=1;tex.d.target=targets[dim];tex.d.format=w.integer==1?NVN_FORMAT_R32UI:NVN_FORMAT_R32F;register_texture_copy(int(id),tex,nullptr);registered.push_back(id);}
 return true;
}
inline bool preimage(const mkwvk::Program& reference,const std::vector<mkwvk::Program::Answer>& base,uint64_t wanted,std::vector<mkwvk::Program::Answer>& out) {
 using namespace mkwvk;last_error="no constrained integer preimage";
 if(base.size()>64)return false;
 auto here=answers_here(reference,base);if(!answers_fit(reference,here))return false;
 std::vector<std::vector<uint8_t>> options(base.size());
 for(size_t n=0;n<base.size();++n){
  const auto& a=here[n];const auto& info=reference.stages[a.stage].info;bool fixed=false;
  if(a.image){const auto& d=info.image_descriptors[a.desc];fixed=d.is_integer && (d.format==Shader::ImageFormat::R8_UINT || d.format==Shader::ImageFormat::R16_UINT || d.format==Shader::ImageFormat::R32_UINT || d.format==Shader::ImageFormat::R32G32_UINT || d.format==Shader::ImageFormat::R32G32B32A32_UINT);}
  else {const auto& d=info.texture_descriptors[a.desc];fixed=(d.is_depth && !d.is_integer) || (d.handle_program!=~0u && d.type_fixed);}
  if(fixed)options[n]={base[n].type};else options[n]={uint8_t(base[n].type&127),uint8_t(base[n].type|128)};
 }
 const size_t split=base.size()/2;uint64_t left_count=1,right_count=1;
 for(size_t n=0;n<base.size();++n){auto& count=n<split?left_count:right_count;count*=options[n].size();if(count>(1u<<22)){last_error="preimage search exceeds bound";return false;}}
 constexpr uint64_t prime=1099511628211ull,inverse=0xce965057aff6957bull;
 const auto word=[&](size_t n,uint8_t type){const auto& a=base[n];return uint64_t(a.stage)<<32 | uint64_t(a.desc)<<16 | uint64_t(type)<<1 | uint64_t(a.image);};
 std::unordered_map<uint64_t,uint64_t> left;left.reserve(size_t(left_count));
 const auto forward=[&](auto&& self,size_t n,uint64_t h,uint64_t mask)->void {if(n==split){left.emplace(h,mask);return;}for(size_t choice=0;choice<options[n].size();++choice)self(self,n+1,(h^word(n,options[n][choice]))*prime,mask|(uint64_t(choice)<<n));};
 forward(forward,0,0,0);uint64_t match=0;bool found=false;
 const auto backward=[&](auto&& self,size_t n,uint64_t h,uint64_t mask)->void {if(found)return;if(n==split){if(auto it=left.find(h);it!=left.end()){match=it->second|mask;found=true;}return;}--n;for(size_t choice=0;choice<options[n].size();++choice)self(self,n,(h*inverse)^word(n,options[n][choice]),mask|(uint64_t(choice)<<n));};
 backward(backward,base.size(),wanted,0);if(!found)return false;
 out=base;for(size_t n=0;n<out.size();++n)out[n].type=options[n][(match>>n)&1];return answers_hash_of(out)==wanted;
}
// Before canonical_answer normalized standard instruction dimensions, captures retained the
// bound 2D view even for a fixed 3D/array declaration. Only those ignored bits may vary.
inline bool fixed_dimension_preimage(const mkwvk::Program& reference,const std::vector<mkwvk::Program::Answer>& base,uint64_t wanted,std::vector<mkwvk::Program::Answer>& out) {
 using namespace mkwvk;const auto here=answers_here(reference,base);if(!answers_fit(reference,here))return false;
 std::vector<size_t> candidates;
 for(size_t n=0;n<here.size();++n){const auto& a=here[n];if(a.image)continue;const auto& d=reference.stages[a.stage].info.texture_descriptors[a.desc];const uint8_t dim=base[n].type&127;if(d.handle_program==~0u && d.type_fixed && dim<7 && dim!=2)candidates.push_back(n);}
 if(candidates.size()>16)return false;
 const auto attempt=[&](uint32_t mask,bool integers){auto values=base;for(size_t n=0;n<candidates.size();++n)if(mask>>n&1)values[candidates[n]].type=(values[candidates[n]].type&128)|2;if(answers_hash_of(values)==wanted){out=std::move(values);return true;}return integers && preimage(reference,values,wanted,out);};
 for(uint32_t mask=1;mask<(1u<<candidates.size());++mask)if(attempt(mask,false))return true;
 // Historical views could also be another ordinary standard dimension. A bounded two-slot
 // reconstruction covers those captures; every changed bit is explicitly ignored by canonical_answer.
 std::vector<size_t> fixed;
 for(size_t n=0;n<here.size();++n){const auto& a=here[n];if(a.image)continue;const auto& d=reference.stages[a.stage].info.texture_descriptors[a.desc];if(d.handle_program==~0u && d.type_fixed && (base[n].type&127)<7)fixed.push_back(n);}
 for(size_t left=0;left<fixed.size();++left)for(size_t right=left;right<fixed.size();++right)
  for(uint8_t ldim=0;ldim<7;++ldim)for(uint8_t rdim=0;rdim<7;++rdim){if(left==right && ldim!=rdim)continue;auto values=base;values[fixed[left]].type=(values[fixed[left]].type&128)|ldim;values[fixed[right]].type=(values[fixed[right]].type&128)|rdim;if(answers_hash_of(values)==wanted){out=std::move(values);return true;}}
 for(uint32_t mask=1;mask<(1u<<candidates.size());++mask)if(attempt(mask,true))return true;
 return false;
}
inline bool legacy_preimage(const mkwvk::Program& reference,const mkwvk::Program& current,const std::vector<mkwvk::Program::Answer>& base,uint64_t wanted,std::vector<mkwvk::Program::Answer>& out) {
 using namespace mkwvk;
 const auto here=answers_here(reference,base);if(!answers_fit(reference,here))return false;
 std::vector<size_t> obsolete;
 for(size_t n=0;n<here.size();++n){
  const auto& a=here[n];if(a.image)continue;
  const auto& old_stage=reference.stages[a.stage];const auto& old=old_stage.info.texture_descriptors[a.desc];
  bool present=false,array=false;
  for(const auto& stage:current.stages){
   if(stage.nvn_stage!=old_stage.nvn_stage || stage.vk_stage!=old_stage.vk_stage)continue;
   const auto check=[&](const auto& list){for(const auto& d:list)if(d.cbuf_index==old.cbuf_index && d.cbuf_offset==old.cbuf_offset){present=true;array=array || d.count>1;}};
   check(stage.info.texture_descriptors);check(stage.info.texture_buffer_descriptors);
   for(const auto& program:stage.info.handle_programs)for(size_t pc=0;pc+2<program.size();++pc)if(program[pc]==uint32_t(Shader::HandleOp::Cbuf) && program[pc+1]==old.cbuf_index && program[pc+2]==old.cbuf_offset)present=true;
  }
  // Only superseded array entries or non-NVN-handle legacy guesses absent from the actual plan may disappear.
  if(array || (!present && old.cbuf_index!=2))obsolete.push_back(n);
 }
 if(obsolete.empty() || obsolete.size()>8)return false;
 for(uint32_t mask=1;mask<(1u<<obsolete.size());++mask){
  std::vector<Program::Answer> subset;
  for(size_t n=0;n<base.size();++n){bool omit=false;for(size_t k=0;k<obsolete.size();++k)omit=omit || ((mask>>k&1) && obsolete[k]==n);if(!omit)subset.push_back(base[n]);}
  if(answers_hash_of(subset)==wanted){out=std::move(subset);return true;}
  if(preimage(reference,subset,wanted,out))return true;
 }
 last_error="no preimage in current, legacy or proven superseded-entry plans";return false;
}

inline bool tied_preimage(const mkwvk::Program& current,uint64_t wanted,std::vector<mkwvk::Program::Answer>& out) {
 using namespace mkwvk;
 struct Group {uint16_t stage;std::vector<uint16_t> indices;std::vector<uint8_t> types;};std::vector<Group> groups;
 const size_t generated=generated_stage(current);
 for(size_t stage_index=0;stage_index<current.stages.size();++stage_index){
  if(stage_index==generated)continue;const auto& stage=current.stages[stage_index];std::map<std::pair<uint32_t,uint32_t>,std::vector<uint16_t>> equal;
  for(uint16_t n=0;n<stage.info.texture_descriptors.size();++n){const auto& d=stage.info.texture_descriptors[n];if(d.handle_program!=~0u && d.type_fixed && !d.is_integer && uint32_t(d.type)<7)equal[{d.cbuf_index,d.cbuf_offset}].push_back(n);}
  for(const auto& [location,indices]:equal){if(indices.size()<2 || indices.size()>8)continue;Group group{uint16_t(stage_index-(generated<stage_index)),indices,{}};
   for(uint16_t index:indices){const auto& d=stage.info.texture_descriptors[index];if(d.count==1)group.types.push_back(uint8_t(d.type));}
   if(group.types.empty() || group.types.size()>6 || indices.back()-indices.front()+1!=indices.size())continue;
   groups.push_back(std::move(group));
  }
 }
 if(groups.empty())return false;
 size_t trials=0;bool found=false;const auto original=answers_portable(current);
 const auto search=[&](auto&& self,size_t group_index,const std::vector<Program::Answer>& values)->void {
  if(found || trials>100000)return;
  if(group_index==groups.size()){++trials;if(answers_hash_of(values)==wanted){out=values;found=true;}return;}
  const auto& group=groups[group_index];std::vector<Program::Answer> others;
  for(const auto& a:values){bool member=a.stage==group.stage && !a.image && std::find(group.indices.begin(),group.indices.end(),a.desc)!=group.indices.end();if(!member)others.push_back(a);}
  auto types=group.types;std::sort(types.begin(),types.end());
  do {
   for(uint32_t holes=0;holes<(1u<<group.indices.size());++holes){if(std::popcount(holes)!=group.indices.size()-types.size())continue;
    auto candidate=others;size_t type=0;
    for(size_t n=0;n<group.indices.size();++n)if(!(holes>>n&1))candidate.push_back({group.stage,group.indices[n],types[type++],false});
    std::sort(candidate.begin(),candidate.end(),[](const auto& a,const auto& b){return std::tuple(a.stage,a.image,a.desc)<std::tuple(b.stage,b.image,b.desc);});
    self(self,group_index+1,candidate);if(found)return;
   }
  }while(std::next_permutation(types.begin(),types.end()));
 };
 search(search,0,original);if(found)return true;
 // A historical capture may also carry genuine integer answers for ordinary direct bindings.
 // Enumerate those only after preserving the exact declaration multiset of each tied computed group.
 const auto search_integer=[&](auto&& self,size_t group_index,const std::vector<Program::Answer>& values)->void {
  if(found || trials>100000)return;
  if(group_index==groups.size()){++trials;if(preimage(current,values,wanted,out))found=true;return;}
  const auto& group=groups[group_index];std::vector<Program::Answer> others;for(const auto& a:values)if(!(a.stage==group.stage && !a.image && std::find(group.indices.begin(),group.indices.end(),a.desc)!=group.indices.end()))others.push_back(a);
  auto types=group.types;std::sort(types.begin(),types.end());do {for(uint32_t holes=0;holes<(1u<<group.indices.size());++holes){if(std::popcount(holes)!=group.indices.size()-types.size())continue;auto candidate=others;size_t type=0;for(size_t n=0;n<group.indices.size();++n)if(!(holes>>n&1))candidate.push_back({group.stage,group.indices[n],types[type++],false});std::sort(candidate.begin(),candidate.end(),[](const auto& a,const auto& b){return std::tuple(a.stage,a.image,a.desc)<std::tuple(b.stage,b.image,b.desc);});self(self,group_index+1,candidate);if(found)return;}}while(std::next_permutation(types.begin(),types.end()));
 };
 search_integer(search_integer,0,original);if(!found)last_error="no preimage in declared tied-group permutation contexts";return found;
}

}
