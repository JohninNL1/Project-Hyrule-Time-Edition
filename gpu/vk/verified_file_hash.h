// A successful whole-file hash can be reused only while reliable filesystem identity is unchanged.
#pragma once
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <string>
#include <vector>
#ifndef _WIN32
#include <sys/stat.h>
#include <unistd.h>
#endif
#include "sha256.h"
namespace mkwvk {
namespace verified_hash_detail {
struct Identity {
 uint64_t device=0,inode=0,size=0,generation=0;
 int64_t modified_sec=0,modified_nsec=0,changed_sec=0,changed_nsec=0,birth_sec=0,birth_nsec=0;
 bool operator==(const Identity&) const = default;
};
inline bool identity(FILE* f,Identity& id) {
#ifndef _WIN32
 struct stat s{};if(fstat(fileno(f),&s)!=0 || s.st_size<0)return false;
 id.device=s.st_dev;id.inode=s.st_ino;id.size=uint64_t(s.st_size);
 id.modified_sec=s.st_mtim.tv_sec;id.modified_nsec=s.st_mtim.tv_nsec;
 id.changed_sec=s.st_ctim.tv_sec;id.changed_nsec=s.st_ctim.tv_nsec;
#if defined(__PROSPERO__) || defined(__FreeBSD__)
 id.generation=s.st_gen;id.birth_sec=s.st_birthtim.tv_sec;id.birth_nsec=s.st_birthtim.tv_nsec;
 // A console filesystem that supplies no generation/birth/change identity cannot support this optimization.
 if(!id.generation || !id.birth_sec)return false;
#endif
 return id.device && id.inode && id.modified_sec>0 && id.changed_sec>0 &&
        id.modified_nsec>=0 && id.modified_nsec<1000000000 && id.changed_nsec>0 && id.changed_nsec<1000000000;
#else
 (void)f;(void)id;return false;
#endif
}
struct Memo { char magic[8];Identity id;char hash[64]; };
}
inline bool verified_file_hash(const std::string& path,const std::string& expected,const std::string& memo_dir,bool* reused=nullptr) {
 if(reused)*reused=false;
 if(expected.size()!=64 || expected.find_first_not_of("0123456789abcdef")!=std::string::npos)return false;
 FILE* f=std::fopen(path.c_str(),"rb");if(!f)return false;
 using namespace verified_hash_detail;
 Identity before;const bool reliable=identity(f,before);
 asset_hash::Sha256 name;name.update(path.data(),path.size());name.update(expected.data(),expected.size());
 const std::string memo_path=memo_dir.empty()?std::string():memo_dir+"/verified-"+name.finish()+".bin";
 if(reliable && !memo_path.empty()) {
  Memo memo{};FILE* m=std::fopen(memo_path.c_str(),"rb");bool valid=false;
  if(m){valid=std::fread(&memo,sizeof memo,1,m)==1 && std::fgetc(m)==EOF;std::fclose(m);}
  Identity after;
  if(valid && !std::memcmp(memo.magic,"OBHASH01",8) && memo.id==before && !std::memcmp(memo.hash,expected.data(),64) && identity(f,after) && after==before) {
   std::fclose(f);if(reused)*reused=true;return true;
  }
 }
 asset_hash::Sha256 h;std::vector<uint8_t> bytes(4u<<20);size_t n;
 while((n=std::fread(bytes.data(),1,bytes.size(),f)))h.update(bytes.data(),n);
 bool ok=!std::ferror(f);Identity after;const bool reliable_after=identity(f,after);std::fclose(f);
 if(reliable && (!reliable_after || !(after==before)))ok=false;
 if(!ok || h.finish()!=expected)return false;
 if(reliable && !memo_path.empty()) {
  std::error_code ec;std::filesystem::create_directories(memo_dir,ec);
  Memo memo{};std::memcpy(memo.magic,"OBHASH01",8);memo.id=after;std::memcpy(memo.hash,expected.data(),64);
  // Atomic replace; interruption leaves no accepted partial marker. Failure only disables the optimization.
  const std::string temp=memo_path+".tmp";
  if(FILE* m=std::fopen(temp.c_str(),"wb")) {
   const bool wrote=std::fwrite(&memo,sizeof memo,1,m)==1 && std::fflush(m)==0;const bool closed=std::fclose(m)==0;
   if(wrote && closed)std::rename(temp.c_str(),memo_path.c_str());else std::remove(temp.c_str());
  }
 }
 return true;
}
} // namespace mkwvk
