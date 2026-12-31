"""Read translated handle offsets from the same aligned origin as the GPU's SSBO binding."""
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from srccut import block
ROOT=Path(__file__).resolve().parents[1]
s=(ROOT/'gpu/vk/vk_shader.cpp').read_text()
prelude=r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
struct NvnState {};
struct Descriptor { uint32_t cbuf_index=0,cbuf_offset=0; };
struct Stage { struct { std::vector<Descriptor> storage_buffers_descriptors{{}}; } info; };
uint64_t raw_address=0x54ae6e040ull, alignment=256, read_address=0;
uint64_t storage_binding_align() { return alignment; }
uint32_t stage_cbuf_word(const NvnState&,const Stage&,uint32_t,uint32_t offset) {
    return offset==0 ? (uint32_t)raw_address : (uint32_t)(raw_address>>32);
}
bool env_on(const char*) { return false; }
bool ub_read(uint64_t at,void* out,uint64_t) { read_address=at; *(uint32_t*)out=0x1234; return true; }
struct Host { bool (*gpu_read)(uint64_t,void*,uint64_t); } host_value{ub_read};
Host* host=&host_value;
#define CHECK(x) do { if(!(x)) { std::fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x); return 1; } } while(0)
'''
checks=r'''
int main() {
    const NvnState s; const Stage st;
    CHECK(stage_storage_word(stage_storage_base(s,st,0),0xa0)==0x1234);
    CHECK(read_address==raw_address+0x60);  // translation includes low 0x40 in its offset already
    raw_address=0x54ae56000ull;
    stage_storage_word(stage_storage_base(s,st,0),0x60);
    CHECK(read_address==raw_address+0x60);
    for (uint64_t align : {16,64}) {
        raw_address=0x54ae6e040ull; alignment=align;
        CHECK(stage_storage_base(s,st,0)==raw_address);
    }
    CHECK(stage_storage_base(s,st,1)==0);
    raw_address=0; alignment=256; read_address=0xdead;
    CHECK(stage_storage_base(s,st,0)==0 && stage_storage_word(0,0x60)==0 && read_address==0xdead);
    std::puts("PASS: live handle reads share the GPU binding origin on 256/64/16-byte alignments");
}
'''
header=ROOT/'gpu/vk/storage_binding.h'
include=('#include "'+str(header)+'"\nusing mkwvk::storage_binding_start;\n') if header.exists() else ''
with tempfile.TemporaryDirectory() as d:
    cpp,exe=Path(d)/'binding.cpp',Path(d)/'binding'
    cpp.write_text(prelude+include+block(s,'uint64_t stage_storage_base(')+block(s,'uint32_t stage_storage_word(')+checks)
    subprocess.run(['g++','-std=c++20','-O1',str(cpp),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
