import pathlib,subprocess,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Stamp(unittest.TestCase):
 def test_canonical_real_options(self):
  source=r'''
#include "program_stamp_env.h"
#include <cassert>
#include <map>
#include <string>
uint64_t stamp(const std::map<std::string,std::string>& env) {
 uint64_t h=0xcbf29ce484222325ULL;
 mkwvk::program_stamp_options([&](const char* n)->const char* { auto it=env.find(n);return it==env.end()?nullptr:it->second.c_str(); },[&](const void* p,size_t n){auto b=(const unsigned char*)p;while(n--)h=(h^*b++)*1099511628211ULL;});return h;
}
int main() {
 auto base=stamp({});
 for(auto key:mkwvk::program_stamp_environment) assert(stamp({{key,"1"}})!=base);
 assert(stamp({{"HOS_OUTPUT_RES","1920x1080"},{"RX_VK_TEX_AHEAD","1"}})==base);
 assert(stamp({{"RX_VK_MESH_NOCULL","abc"},{"EDEN_NX2_GM_LEGACY","0"}})==stamp({{"EDEN_NX2_GM_LEGACY","0"},{"RX_VK_MESH_NOCULL","abc"}}));
}
'''
  with tempfile.TemporaryDirectory() as td:
   cpp=pathlib.Path(td)/'test.cpp';cpp.write_text(source);exe=pathlib.Path(td)/'test'
   subprocess.run(['clang++','-std=c++20','-I'+str(ROOT/'gpu/vk'),str(cpp),'-o',str(exe)],check=True);subprocess.run([str(exe)],check=True)
if __name__=='__main__':unittest.main()
