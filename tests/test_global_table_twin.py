"""Translate and cache a fallback using the original variant's recorded texture questions."""
from pathlib import Path
import subprocess,tempfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from srccut import block
root=Path(__file__).resolve().parents[1]
src=(root/'gpu/vk/vk_shader.cpp').read_text()
parts=[block(src,'uint8_t question_answer('), block(src,'const Program* program_search_twin(')]
pre=r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <mutex>
#include <unordered_map>
#include <vector>
struct Code{bool header_only=false;int stage=0;};
struct NvnState{uint8_t live_type=2,live_int=0;};
struct Program {
    struct Answer {int type;};
    bool failed=false,compute=false,scene_tonemap=false,mesh=false,fallback=false,search_twin=false;
    uint64_t key=9,codes[3]{},variant{};
    std::vector<uint8_t> questions;std::vector<Answer> answers;
    uint8_t view_type=0, integer=0;
};
auto answers_portable(const Program& p){return p.answers;}
std::vector<Code> codes_of(const NvnState&){return {Code{}};}
namespace Shader::Backend::SPIRV {thread_local bool force_search_loads=false;}
thread_local const std::vector<uint8_t>* questions_in=nullptr;
thread_local std::vector<uint8_t>* questions_out=nullptr;
thread_local size_t questions_at=0;
thread_local const std::vector<Program::Answer>* answers_in=nullptr;
uint8_t question_answer(uint8_t);
int translations=0;
void translate_into(Program& p,const NvnState& s,const Code*,const Code*,const Code*,const uint8_t*){
    assert(Shader::Backend::SPIRV::force_search_loads);
    ++translations;p.view_type=question_answer(s.live_type);p.integer=question_answer(s.live_int);
    if(answers_in)p.answers=*answers_in;
}
void translate_mesh_into(Program&,const NvnState&,const Code*,const Code&,const Code*,const Code*,const uint8_t*){assert(false);}
void logf(const char*,...){}
std::mutex shader_mu;
"""
case=r"""
int main(){
    Program original; original.questions={6,1};original.answers={{134}};
    const auto* first=program_search_twin(original,{2,0},nullptr);
    assert(first && first->view_type==6 && first->integer==1 && first->answers.size()==1 && first->answers[0].type==134);
    auto* rebound=program_search_twin(original,{6,1},nullptr);
    assert(rebound==first && translations==1 && !questions_in && !answers_in);
    puts("PASS: cached twin retains recorded integer/array view across unbound to bound transition");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/'twin.cpp';x=f.with_suffix('');f.write_text(pre+'\n'.join(parts)+case)
    subprocess.run(['c++','-std=c++20',f,'-o',x],check=True)
    subprocess.run([x],check=True)
