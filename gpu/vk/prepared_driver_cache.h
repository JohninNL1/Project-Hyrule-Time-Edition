// Immutable per-program PS5 driver caches, admitted before the guest starts.
#pragma once
#include <array>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <map>
#include <mutex>
#include <string>
#include <vector>
#include "prepared_record_hashes.h"
#include "verified_file_hash.h"
namespace mkwvk::prepared_driver {
inline constexpr char archive_sha256[]="621fbc738e6726737d1e6f72211a245f5434ddac74881e6ff1ca752ac6df0b1e";
struct Identity { uint64_t stamp=0;uint32_t vendor=0,device=0;std::array<uint8_t,16> uuid{};std::string recipe; };
struct Entry { uint64_t offset=0,size=0,pipelines=0; };
class Catalog {
 std::map<std::pair<uint64_t,uint64_t>,Entry> entries_;
 prepared_hashes::Table hashes_;
 std::FILE* pack_=nullptr;
 Identity identity_;
 std::mutex mu_;
public:
 ~Catalog(){if(pack_)std::fclose(pack_);}
 size_t count()const{return entries_.size();}
 bool has(uint64_t key,uint64_t variant)const{return pack_&&entries_.count({key,variant})!=0;}
 bool read(uint64_t key,uint64_t variant,std::vector<uint8_t>& out,const char** reason=nullptr){
  const auto fail=[&](const char* text){if(reason)*reason=text;return false;};
  const auto i=entries_.find({key,variant});if(i==entries_.end()||!pack_)return fail("program variant is absent");
  out.resize(size_t(i->second.size));
  {
   std::lock_guard<std::mutex> guard(mu_);
   if(_fseeki64(pack_,int64_t(i->second.offset),SEEK_SET)!=0||std::fread(out.data(),1,out.size(),pack_)!=out.size())
    return fail("driver cache record read failed");
  }
  if(!hashes_.verify(i->second.offset,out.data(),out.size()))return fail("driver cache record SHA-256 differs");
  uint32_t words[4]{};std::memcpy(words,out.data(),16);
  if(words[0]<32||words[0]>out.size()||words[1]!=1||words[2]!=identity_.vendor||words[3]!=identity_.device||
     std::memcmp(out.data()+16,identity_.uuid.data(),16))return fail("driver cache record header differs");
  if(reason)*reason=nullptr;
  return true;
 }
 bool admit(const std::string& dir,const Identity& identity,std::string& why,const std::string& memo_dir={}){
  const auto fail=[&](const char* reason){why=std::string("Prepared driver cache: ")+reason+". Rebuild the prepared package on PC.";return false;};
  std::string text;if(!prepared_hashes::read_manifest(dir+"/driver.manifest",text))return fail("driver.manifest is missing or invalid");
  unsigned long long stamp=0,le=0,lc=0,ce=0,cc=0,failed=0,skipped=0,capped=0;
  char archive[65]{},recipe[65]{},programs[65]{},packhash[65]{},idxhash[65]{};int used=0;
  const int got=std::sscanf(text.c_str(),"HYRULE_DRIVER_CACHE_1\nprogram_stamp %16llx\narchive_sha256 %64[0123456789abcdef]\nrecipe_sha256 %64[0123456789abcdef]\nprogram_manifest_sha256 %64[0123456789abcdef]\npack_sha256 %64[0123456789abcdef]\nindex_sha256 %64[0123456789abcdef]\nlibraries_expected %llu\nlibraries_completed %llu\ncompute_expected %llu\ncompute_completed %llu\nfailed %llu\nskipped %llu\ncapped %llu\ncomplete 1\n%n",&stamp,archive,recipe,programs,packhash,idxhash,&le,&lc,&ce,&cc,&failed,&skipped,&capped,&used);
  if(got!=13||used!=int(text.size())||std::strlen(archive)!=64||std::strlen(recipe)!=64||std::strlen(programs)!=64||std::strlen(packhash)!=64||std::strlen(idxhash)!=64||!le||!ce||le!=lc||ce!=cc||failed||skipped||capped)return fail("coverage is incomplete");
  if(stamp!=identity.stamp||std::strcmp(archive,archive_sha256)||identity.recipe!=recipe)return fail("compiler identity differs");
  prepared_hashes::Manifest hashes;
  if(!prepared_hashes::load_manifest(dir,identity.stamp,prepared_hashes::Source::Driver,text,hashes))return fail("record digest manifest is missing, invalid or names a different package");
  if(hashes.program_manifest_hash!=programs)return fail("program inventory differs");
  if(!verified_file_hash(dir+"/hyrule_driver.pack.idx",idxhash,memo_dir))return fail("index is missing or corrupt");
  std::error_code ec;const uint64_t bytes=std::filesystem::file_size(dir+"/hyrule_driver.pack",ec);if(ec||bytes<40)return fail("pack is truncated");
  const uint64_t idxbytes=std::filesystem::file_size(dir+"/hyrule_driver.pack.idx",ec);if(ec||idxbytes<24)return fail("index is truncated");
  std::ifstream pack(dir+"/hyrule_driver.pack",std::ios::binary),index(dir+"/hyrule_driver.pack.idx",std::ios::binary);
  std::array<uint8_t,40> head{};pack.read((char*)head.data(),head.size());
  uint64_t kept=0;uint32_t vendor=0,device=0;std::memcpy(&kept,head.data()+8,8);std::memcpy(&vendor,head.data()+16,4);std::memcpy(&device,head.data()+20,4);
  if(!pack||std::memcmp(head.data(),"OBDRV001",8)||kept!=identity.stamp||vendor!=identity.vendor||device!=identity.device||std::memcmp(head.data()+24,identity.uuid.data(),16))return fail("device or driver UUID differs");
  std::array<uint8_t,24> ih{};index.read((char*)ih.data(),ih.size());uint64_t count=0;std::memcpy(&kept,ih.data()+8,8);std::memcpy(&count,ih.data()+16,8);
  if(!index||std::memcmp(ih.data(),"OBDIX001",8)||kept!=identity.stamp||!count||count>1000000||idxbytes!=24+count*40)return fail("index identity or count differs");
  std::map<std::pair<uint64_t,uint64_t>,Entry> next;std::map<uint64_t,uint64_t> intervals;
  for(uint64_t n=0;n<count;++n){
   uint64_t row[5]{};index.read((char*)row,sizeof row);const auto [key,variant,offset,size,pipelines]=std::array<uint64_t,5>{row[0],row[1],row[2],row[3],row[4]};
   if(!index||offset<40||size<32||size>(64u<<20)||!pipelines||offset>bytes||size>bytes-offset||!next.emplace(std::make_pair(key,variant),Entry{offset,size,pipelines}).second)return fail("record bounds or uniqueness differs");
   auto [interval,inserted]=intervals.emplace(offset,size);
   if(!inserted && interval->second!=size)return fail("aliased record bounds differ");
  }
  uint64_t at=40;for(const auto& [offset,size]:intervals){if(offset!=at)return fail("records overlap or leave a gap");at+=size;}
  if(at!=bytes)return fail("index does not cover the whole pack");
  prepared_hashes::Table next_hashes;
  if(!next_hashes.load(dir+"/hyrule_driver.records.sha256",identity.stamp,bytes,packhash,hashes.driver_table_hash,intervals.size()))
   return fail("driver record digest table is missing, corrupt or names a different pack");
  auto row=next_hashes.entries().begin();
  for(const auto& [offset,size]:intervals){
   if(row->offset!=offset || row->size!=size)return fail("driver record digest table does not match the index");
   ++row;
  }
  FILE* opened=std::fopen((dir+"/hyrule_driver.pack").c_str(),"rb");if(!opened)return fail("pack cannot be opened");
  if(pack_)std::fclose(pack_);pack_=opened;entries_=std::move(next);hashes_=std::move(next_hashes);identity_=identity;return true;
 }
};
} // namespace mkwvk::prepared_driver
