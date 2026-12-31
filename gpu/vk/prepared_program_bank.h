// Integrity and complete-index admission for the immutable PC-produced program layer.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <limits>
#include <span>
#include <string>
#include <vector>
#include <unordered_set>
#include "prepared_record_hashes.h"
#include "verified_file_hash.h"
#if defined(__PROSPERO__) && !defined(HYRULE_OFFLINE_TRANSLATOR)
#include "prepared_selection_policy.h"
#endif
namespace mkwvk::prepared_bank {
struct Record { uint64_t key,at,size; uint32_t kind; };
struct MetaBlock { uint64_t key,offset,stored,plain; };
struct Inventory {
 std::string bank,metadata;
 std::vector<MetaBlock> metadata_blocks;
 uint64_t seed_programs=0,seed_stages=0;
 std::vector<Record> records;
 prepared_hashes::Table hashes;
};
inline const char* record_error(const Record& record,const prepared_hashes::Table& hashes,std::span<const uint8_t> bytes) {
 constexpr size_t header_size=20;
 if(bytes.size()<header_size || bytes.size()-header_size!=record.size)return "record read is short";
 uint64_t key=0,size=0;uint32_t kind=0;
 std::memcpy(&key,bytes.data(),8);std::memcpy(&size,bytes.data()+8,8);std::memcpy(&kind,bytes.data()+16,4);
 if(key!=record.key || size!=record.size || kind!=record.kind)return "record header differs from the index";
 const auto payload=bytes.subspan(header_size);
 if(!hashes.verify(record.at,payload.data(),payload.size()))return "payload SHA-256 differs";
 return nullptr;
}
inline bool validate(const std::string& dir,const std::string& seed,uint64_t stamp,Inventory& result,std::string& why,const std::string& memo_dir={}) {
 const auto fail=[&](const char* text){why=std::string("Prepared shader package: ")+text+". Rebuild the prepared package on the PC.";return false;};
 std::string text;if(!prepared_hashes::read_manifest(dir+"/programs.manifest",text))return fail("programs.manifest is missing or invalid");
 unsigned long long kept=0,programs=0,stages=0,records=0,failed=0,skipped=0,capped=0;
 char seed_hash[65]{},bank_hash[65]{},idx_hash[65]{},meta_hash[65]{},meta_index_hash[65]{};int used=0;
 int got=std::sscanf(text.c_str(),"HYRULE_PROGRAM_BANK_2\ncache_stamp %16llx\nseed_programs %llu\nseed_stages %llu\nseed_sha256 %64[0123456789abcdef]\nrecords %llu\nfailed %llu\nskipped %llu\ncapped %llu\nbank_sha256 %64[0123456789abcdef]\nindex_sha256 %64[0123456789abcdef]\nmetadata_sha256 %64[0123456789abcdef]\nmetadata_index_sha256 %64[0123456789abcdef]\ncomplete 1\n%n",&kept,&programs,&stages,seed_hash,&records,&failed,&skipped,&capped,bank_hash,idx_hash,meta_hash,meta_index_hash,&used);
 if(got!=12 || used!=int(text.size()) || std::strlen(seed_hash)!=64 || std::strlen(bank_hash)!=64 || std::strlen(idx_hash)!=64 || std::strlen(meta_hash)!=64 || std::strlen(meta_index_hash)!=64 || !programs || !stages || !records || failed || skipped || capped)return fail("program manifest is incomplete or malformed");
 if(kept!=stamp)return fail("shader compilation identity differs");
 const std::string bank=dir+"/hyrule_programs.zst.bin",idx=dir+"/hyrule_programs.zst.idx";
 std::error_code ec;
#ifdef HYRULE_OFFLINE_TRANSLATOR
 // Driver preparation precedes sealing the paired record manifests and tables.
 if(!verified_file_hash(seed,seed_hash,memo_dir))return fail("owner shader seed does not match");
 if(!verified_file_hash(bank,bank_hash,memo_dir))return fail("program bank is missing or corrupt");
#else
 prepared_hashes::Manifest hashes;
 if(!prepared_hashes::load_manifest(dir,stamp,prepared_hashes::Source::Program,text,hashes))return fail("record digest manifest is missing, invalid or names a different package");
#if defined(__PROSPERO__) && !defined(HYRULE_OFFLINE_TRANSLATOR)
 if(const char* reason=prepared_selection::coverage_error(dir,stamp,programs,stages,records,text,hashes.driver_manifest_hash))return fail(reason);
#endif
 const auto seed_bytes=std::filesystem::file_size(seed,ec);
 if(ec || seed_bytes!=hashes.seed_bytes)return fail("owner shader seed size differs");
#endif
 FILE* f=std::fopen(seed.c_str(),"rb");char seed_magic[8]{};uint32_t counts[2]{};
 bool seed_ok=f && std::fread(seed_magic,1,8,f)==8 && std::fread(counts,4,2,f)==2;
 if(f)std::fclose(f);
 if(!seed_ok || std::memcmp(seed_magic,"HKSEED01",8) || counts[0]!=programs || counts[1]!=stages)return fail("owner seed inventory differs");
 if(!verified_file_hash(idx,idx_hash,memo_dir))return fail("program index is missing or corrupt");
 const std::string metadata=dir+"/hyrule_programs.meta.bin",metadata_index=dir+"/hyrule_programs.meta.idx";
 if(!verified_file_hash(metadata,meta_hash,memo_dir)||!verified_file_hash(metadata_index,meta_index_hash,memo_dir))return fail("compute metadata is missing or corrupt");
 const uint64_t bank_bytes=std::filesystem::file_size(bank,ec);if(ec || bank_bytes<16)return fail("program bank size is invalid");
 const uint64_t idx_bytes=std::filesystem::file_size(idx,ec);if(ec || records>(std::numeric_limits<uint64_t>::max()-16)/20 || idx_bytes!=16+records*20)return fail("program index count is invalid");
 const auto header=[&](const std::string& path,uint32_t magic,uint32_t version){
  FILE* in=std::fopen(path.c_str(),"rb");if(!in)return false;uint32_t h[2]{};uint64_t s=0;
  bool ok=std::fread(h,4,2,in)==2 && std::fread(&s,8,1,in)==1 && h[0]==magic && h[1]==version && s==stamp;std::fclose(in);return ok;
 };
 if(!header(bank,0x32505348,0)||!header(idx,0x58495048,1))return fail("program bank or index header differs");
 Inventory next;next.bank=bank;next.seed_programs=programs;next.seed_stages=stages;
 if(records>1000000)return fail("program index exceeds the supported inventory");
 next.records.reserve(size_t(records));f=std::fopen(idx.c_str(),"rb");if(!f)return fail("program index cannot be opened");
 std::fseek(f,16,SEEK_SET);uint64_t at=16;bool ok=true;
 for(uint64_t n=0;n<records && ok;++n) {
  Record r{};ok=std::fread(&r.key,8,1,f)==1 && std::fread(&r.size,8,1,f)==1 && std::fread(&r.kind,4,1,f)==1;
  ok=ok && r.size && r.size<=(256u<<20) && !(r.kind&~127u) && at<=bank_bytes && bank_bytes-at>=20 && r.size<=bank_bytes-at-20;
  if(ok){r.at=at+20;next.records.push_back(r);at+=20+r.size;}
 }
 std::fclose(f);if(!ok || at!=bank_bytes)return fail("program index does not cover the whole bank");
#ifndef HYRULE_OFFLINE_TRANSLATOR
 if(!next.hashes.load(dir+"/hyrule_programs.records.sha256",stamp,bank_bytes,bank_hash,hashes.program_table_hash,next.records.size()))
  return fail("program record digest table is missing, corrupt or names a different bank");
 for(size_t n=0;n<next.records.size();++n){
  const auto& r=next.records[n];const auto& entry=next.hashes.entries()[n];
  if(entry.offset!=r.at || entry.size!=r.size)return fail("program record digest table does not match the index");
 }
#endif

 std::unordered_set<uint64_t> expected_metadata;
 for(const auto& r:next.records)if((r.kind&1) && !(r.kind&64))expected_metadata.insert(r.key);
 const uint64_t meta_bytes=std::filesystem::file_size(metadata,ec);if(ec||meta_bytes<16)return fail("compute metadata size is invalid");
 const uint64_t meta_index_bytes=std::filesystem::file_size(metadata_index,ec);if(ec||meta_index_bytes<24)return fail("compute metadata index size is invalid");
 f=std::fopen(metadata.c_str(),"rb");char mm[8]{};uint64_t ms=0;
 bool meta_ok=f && std::fread(mm,1,8,f)==8 && std::fread(&ms,8,1,f)==1 && !std::memcmp(mm,"OBMETA02",8) && ms==stamp;if(f)std::fclose(f);
 if(!meta_ok)return fail("compute metadata header differs");
 f=std::fopen(metadata_index.c_str(),"rb");uint64_t keys=0;
 meta_ok=f && std::fread(mm,1,8,f)==8 && std::fread(&ms,8,1,f)==1 && std::fread(&keys,8,1,f)==1 && !std::memcmp(mm,"OBMIDX02",8) && ms==stamp && keys==expected_metadata.size() && meta_index_bytes==24+32*keys;
 uint64_t meta_at=16;
 for(uint64_t n=0;meta_ok && n<keys;++n){
  MetaBlock block{};meta_ok=std::fread(&block,sizeof block,1,f)==1 && block.offset==meta_at && block.stored && block.plain && block.plain<=(256u<<20) && block.offset<=meta_bytes && block.stored<=meta_bytes-block.offset && expected_metadata.erase(block.key)==1;
  if(meta_ok){meta_at+=block.stored;next.metadata_blocks.push_back(block);}
 }
 if(f)std::fclose(f);
 if(!meta_ok || meta_at!=meta_bytes || !expected_metadata.empty())return fail("compute metadata index does not cover its programs");
 next.metadata=metadata;
 result=std::move(next);return true;
}
} // namespace mkwvk::prepared_bank
