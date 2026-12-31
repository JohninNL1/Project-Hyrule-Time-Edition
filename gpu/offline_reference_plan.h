#pragma once
namespace offline_reference {
struct Plan {std::unique_ptr<mkwvk::Program> program;uint64_t natural=0;std::vector<mkwvk::Program::Answer> portable;};
inline bool load(const char* plans_path,const char* rows_path,std::vector<Plan>& plans,std::vector<uint64_t>& rows) {
 using namespace mkwvk;
 FILE* f=fopen(plans_path,"rb");if(!f)return false;char magic[8];uint64_t count=0;
 if(fread(magic,1,8,f)!=8 || memcmp(magic,"OBPLAN01",8) || fread(&count,8,1,f)!=1 || count>1000000){fclose(f);return false;}
 plans.reserve(size_t(count));
 for(uint64_t n=0;n<count;++n){
  uint64_t size=0;if(fread(&size,8,1,f)!=1 || size>(16u<<20)){fclose(f);return false;}
  std::vector<uint8_t> bytes(size);if(fread(bytes.data(),1,bytes.size(),f)!=bytes.size()){fclose(f);return false;}
  Reader r{bytes.data(),bytes.data()+bytes.size()};Plan plan;plan.program=std::make_unique<Program>();auto& p=*plan.program;
  p.key=r.get<uint64_t>();plan.natural=r.get<uint64_t>();p.fallback=r.get<uint32_t>()!=0;uint32_t stages=r.get<uint32_t>();
  if(stages>8){fclose(f);return false;}
  for(uint32_t s=0;s<stages && !r.bad;++s){
   p.stages.emplace_back();auto& stage=p.stages.back();stage.nvn_stage=int32_t(r.get<uint32_t>());stage.vk_stage=r.get<VkShaderStageFlagBits>();
   uint64_t info_size=r.get<uint64_t>();if(!r.has(info_size))break;if(!info_wire::read(r.p,size_t(info_size),stage.info))r.bad=true;r.p+=info_size;r.list(stage.c1);
  }
  uint32_t answers=r.get<uint32_t>();if(answers>4096){fclose(f);return false;}
  for(uint32_t a=0;a<answers && !r.bad;++a){uint32_t word=r.get<uint32_t>();plan.portable.push_back({uint16_t(word>>28),uint16_t(word>>12&65535),uint8_t(word&255),(word>>8&1)!=0});}
  uint32_t questions=r.get<uint32_t>();if(!r.has(questions))break;p.questions.assign(r.p,r.p+questions);r.p+=questions;
  p.answers=answers_here(p,plan.portable);p.variant=answers_hash(p);
  if(r.bad || r.p!=r.end || !answers_fit(p,p.answers) || answers_hash_of(plan.portable)!=plan.natural){fclose(f);return false;}
  plans.push_back(std::move(plan));
 }
 bool ok=fgetc(f)==EOF;fclose(f);if(!ok || plans.size()!=count)return false;
 f=fopen(rows_path,"rb");if(!f)return false;
 if(fread(magic,1,8,f)!=8 || memcmp(magic,"OBPROWS1",8) || fread(&count,8,1,f)!=1 || count>1000000){fclose(f);return false;}
 rows.reserve(size_t(count));
 for(uint64_t n=0;n<count;++n){uint64_t row=0,plan=0;if(fread(&row,8,1,f)!=1 || fread(&plan,8,1,f)!=1 || row!=n || plan>=plans.size()){fclose(f);return false;}rows.push_back(plan);}
 ok=fgetc(f)==EOF;fclose(f);return ok;
}
}
