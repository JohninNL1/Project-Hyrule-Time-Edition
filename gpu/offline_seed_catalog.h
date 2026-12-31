#pragma once
namespace offline_seed {
struct Entry {std::string path;mkwvk::DiskRecord record;};
inline std::unordered_map<uint64_t,Entry> catalog;
inline std::unordered_map<uint64_t,std::unique_ptr<mkwvk::Program>> loaded;
inline bool open(const std::string& root) {
 using namespace mkwvk;
 catalog.clear();loaded.clear();
 for(const auto& folder:std::filesystem::directory_iterator(root)) {
  if(!folder.is_directory() || folder.path().filename().string().find("shard-")!=0)continue;
  if(!std::filesystem::exists(folder.path()/"verified.json"))return false;
  const std::string bank=(folder.path()/"cache/hyrule_programs.zst.bin").string(),index=(folder.path()/"cache/hyrule_programs.zst.idx").string();
  FILE* f=fopen(bank.c_str(),"rb"),*idx=fopen(index.c_str(),"rb");uint32_t h[2]{},ih[2]{};uint64_t stamp=0,is=0;
  bool ok=f && idx && fread(h,4,2,f)==2 && fread(&stamp,8,1,f)==1 && h[0]==0x32505348 && h[1]==0 && stamp==program_cache_stamp() && fread(ih,4,2,idx)==2 && fread(&is,8,1,idx)==1 && ih[0]==0x58495048 && ih[1]==1 && is==stamp;
  if(f)fclose(f);if(!ok){if(idx)fclose(idx);return false;}
  int64_t at=16;uint64_t key=0,size=0;uint32_t kind=0;
  while(fread(&key,8,1,idx)==1){if(fread(&size,8,1,idx)!=1 || fread(&kind,4,1,idx)!=1 || !size || size>(256u<<20)){fclose(idx);return false;}if(!(kind&(1|32|64)))catalog.emplace(key,Entry{bank,{at+20,size,kind}});at+=20+int64_t(size);}
  fclose(idx);
  if(uint64_t(at)!=std::filesystem::file_size(bank))return false;
 }
 return !catalog.empty();
}
inline const mkwvk::Program* get(uint64_t key) {
 using namespace mkwvk;
 if(auto it=loaded.find(key);it!=loaded.end())return it->second.get();
 auto it=catalog.find(key);if(it==catalog.end())return nullptr;
 FILE* f=fopen(it->second.path.c_str(),"rb");if(!f)return nullptr;
 std::vector<std::unique_ptr<Program>> programs;program_cache_read(f,nullptr,key,{it->second.record},programs);fclose(f);
 if(programs.size()!=1 || programs[0]->failed || programs[0]->search_twin)return nullptr;
 auto p=programs[0].get();loaded.emplace(key,std::move(programs[0]));return p;
}
}
