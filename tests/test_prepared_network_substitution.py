"""Exercise the real create-load branch and real dispatch decision for classified network replacements."""
import pathlib,subprocess,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Substitution(unittest.TestCase):
 def test_loaded_zero_stage_network_reaches_existing_replacement(self):
  source=(ROOT/'gpu/vk/vk_programs.cpp').read_text();start=source.index('        for (auto& p : made) {');end=source.index('            program_layout(*p);',start)
  branch=source[start:end]
  draw=(ROOT/'gpu/vk/vk_draw.cpp').read_text();start=draw.index('    if ((!cp || cp->failed || slow_network) && upscale_stub(');end=draw.index('    if (slow_network)',start);decision=draw[start:end]
  cpp=r'''
#include <cassert>
#include <cstdint>
#include <memory>
#include <vector>
struct Program { bool substituted_network=false,failed=false;std::vector<int> stages; };
struct {int load_programs=0;} census;
struct Job {std::vector<std::pair<uint64_t,std::unique_ptr<Program>>> made;};
void program_layout(Program& p){assert(!p.stages.empty());}
void load(std::vector<std::unique_ptr<Program>>& made,Job& job){uint64_t key=123;
'''+branch+r'''
 program_layout(*p);
 }
}
int st_dispatches=0,stub_calls=0;bool output_available=false;uint64_t last_key=0;
uint64_t compute_code_key(int){return 123;}
bool upscale_stub(int,int,uint64_t key){++stub_calls;last_key=key;return output_available;}
void dispatch(Program* cp){int cmd=0,s=0;bool slow_network=false;
'''+decision+r'''
 assert(!cp || cp->failed);
}
int main(){
 auto p=std::make_unique<Program>();p->substituted_network=true;p->failed=true;
 std::vector<std::unique_ptr<Program>> made;made.push_back(std::move(p));Job job;load(made,job);
 assert(job.made.size()==1 && job.made[0].second->failed && census.load_programs==1);
 output_available=false;dispatch(job.made[0].second.get());assert(stub_calls==1 && st_dispatches==0);
 output_available=true;dispatch(job.made[0].second.get());assert(stub_calls==2 && st_dispatches==1 && last_key==123);
}
'''
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'test.cpp';path.write_text(cpp);exe=pathlib.Path(td)/'test'
   subprocess.run(['clang++','-std=c++20',str(path),'-o',str(exe)],check=True);subprocess.run([str(exe)],check=True)
if __name__=='__main__':unittest.main()
