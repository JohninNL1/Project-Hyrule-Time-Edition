import pathlib,subprocess,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class VerifiedHash(unittest.TestCase):
 def test_reuse_and_same_size_mtime_mutation(self):
  source=r'''
#include "verified_file_hash.h"
#include <cassert>
#include <fstream>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
int main(int argc,char** argv) {
 std::string path=std::string(argv[1])+"/asset",cache=std::string(argv[1])+"/cache";
 std::filesystem::create_directory(cache);
 {std::ofstream f(path);f<<"abcd";}
 mkwvk::asset_hash::Sha256 h;h.update("abcd",4);auto expected=h.finish();bool reused=true;
 assert(mkwvk::verified_file_hash(path,expected,cache,&reused) && !reused);
 assert(mkwvk::verified_file_hash(path,expected,cache,&reused) && reused);
 struct stat before{};assert(stat(path.c_str(),&before)==0);
 {std::ofstream f(path);f<<"efgh";}
 timespec times[2]={before.st_atim,before.st_mtim};assert(utimensat(AT_FDCWD,path.c_str(),times,0)==0);
 assert(!mkwvk::verified_file_hash(path,expected,cache,&reused) && !reused);
 {std::ofstream f(path+".replace");f<<"efgh";}
 assert(utimensat(AT_FDCWD,(path+".replace").c_str(),times,0)==0);assert(rename((path+".replace").c_str(),path.c_str())==0);
 assert(!mkwvk::verified_file_hash(path,expected,cache,&reused) && !reused);
 {std::ofstream f(path);f<<"abcd";}
 assert(mkwvk::verified_file_hash(path,expected,cache,&reused) && !reused);
 assert(mkwvk::verified_file_hash(path,expected,cache,&reused) && reused);
}
'''
  with tempfile.TemporaryDirectory() as td:
   cpp=pathlib.Path(td)/'test.cpp';cpp.write_text(source);exe=pathlib.Path(td)/'test'
   subprocess.run(['clang++','-std=c++20','-O1','-I'+str(ROOT/'gpu/vk'),str(cpp),'-o',str(exe)],check=True);subprocess.run([str(exe),td],check=True)
if __name__=='__main__':unittest.main()
