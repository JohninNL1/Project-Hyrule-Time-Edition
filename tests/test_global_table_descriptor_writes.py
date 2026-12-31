"""A skipped/failed table candidate must not claim image or SSBO writes."""
from pathlib import Path
import tempfile,subprocess,sys
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tests'))
from srccut import block
vk=root/'gpu/vk'
assert (vk/'descriptor_writes.h').exists(), 'preflight publishes image ownership and SSBO writeback before pipeline selection'
draw=(vk/'vk_draw.cpp').read_text();mem=(vk/'vk_memory.cpp').read_text();tex=(vk/'vk_texture.cpp').read_text()
assert 'writes.capture' in block(draw,'const Program* global_table_program(')
assert 'writes.discard()' in block(draw,'const Program* global_table_program(')
assert 'publish_descriptor_write' in block(draw,'void build_descriptors(')
assert 'defer_descriptor_write' in block(tex,'void texture_gpu_wrote(')
assert 'publish_pool_write' in block(mem,'BufferRef gpu_buffer_bind(')
assert draw.index('if (!pl) SKIP_HERE();',draw.index('void draw(VkCommandBuffer')) < draw.index('descriptor_writes.commit()',draw.index('void draw(VkCommandBuffer'))
assert draw.index('if (p.failed || !cpipe()) SKIP_HERE();') < draw.index('descriptor_writes.commit()',draw.index('if (p.failed || !cpipe()) SKIP_HERE();'))
# Compile the production translation unit on the desktop include path. PS5 defines
# __PROSPERO__ and would accept an accidentally platform-guarded shared declaration.
desktop_includes = [root, root/'host/posix', root/'host', root/'gpu', vk, vk/'eden',
                    vk/'sirit/include', vk/'sirit/src', vk/'compat', root/'gpu/compat',
                    next((root/'deps/cpm/vulkanheaders').glob('*/include')),
                    next((root/'deps/cpm/spirv-headers').glob('*/include'))]
subprocess.run(['c++', '-std=c++23', '-U__PROSPERO__', '-DVK_NO_PROTOTYPES',
                '-D_Static_assert=static_assert', '-w', '-fsyntax-only',
                *['-I'+str(d) for d in desktop_includes], vk/'vk_draw.cpp'], check=True)
pre=r"""
#include "descriptor_writes.h"
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <vector>
using namespace mkwvk;
std::mutex pools_mu,gpu_wrote_mu;
struct Pool {uint64_t lo,hi;bool gpu_written=false;};
struct WB {Pool* p; uint64_t lo,hi;};
std::vector<WB> writebacks;
bool wb_leave_out(uint64_t,uint64_t,std::vector<std::pair<uint64_t,uint64_t>>&){return false;}
bool wb_skips_log(){return false;}
void wb_skip_note(uint64_t,uint64_t){}
void rb_hazard_locked(uint64_t,uint64_t){}
struct Texture {
    uint64_t gpu=0x400000000ull,guest_size=4096,upload_value=0,upload_seg=0,first_seen=0,first_written=0,last_written=0,gpu_gen=0;
    int id=1,width=64,height=64,layers=1,nvn_format=0;
    bool released=false,sparse=false,gpu_written=false,only_cleared=false,uploaded=false;
    std::vector<uint64_t> page_map;
    std::vector<std::pair<uint64_t, uint64_t>> retry_dirty; uint64_t retry_frame=0; uint8_t upload_fails=0;   // (vk_texture.h: an upload that failed, tried again)
};
struct ParLock{};
uint64_t tl_seg=1,rec_value=3,frame_no=7,tl_watch_prog=0;
using Ranges=std::vector<uint64_t>;
namespace wrote_regions{void mark(uint64_t,uint64_t) {}}
int history=0;
struct {void record(uint64_t,uint64_t,uint64_t,uint64_t){++history;}} gpu_wrote;
void vw_note(Texture&){}
void note_drawn_storage(Texture*){}
void drawn_writeback_note(Texture*){}
void watch_tex(Texture*,const char*){}
void texture_dirty(Texture&,int,Ranges&){}
uint64_t memory_generation(){return 9;}
uint64_t texture_destroy_generation(){return 1;}
bool texture_kept_since(Texture*,uint64_t,uint64_t){return true;}
bool env_on(const char*){return false;}
void logf(const char*,...){}
const int log_debug=1;
void logf_at(int,const char*,...){}
"""
image_start=draw.index('                    const auto generation = texture_destroy_generation();',draw.index('void build_descriptors('))
image_effect=draw[image_start:draw.index('                    });',image_start)+len('                    });')]
mirror_start=mem.index('if (written) publish_pool_write([=] {\n        p->gpu_written')
mirror_effect=mem[mirror_start:mem.index('    });',mirror_start)+len('    });')]
case=r"""
int main() {
    Texture image; Pool buffer{0,4096};Texture* tex=&image;Pool* p=&buffer;bool written=true;uint64_t off=32,size=64;
    auto build=[&]{
        IMAGE_EFFECT
        texture_gpu_wrote(0x400000020ull,64);
        std::lock_guard lock(pools_mu);
        MIRROR_EFFECT
    };
    {DescriptorWrites writes;writes.capture(build);} // pending compute compile
    assert(!image.gpu_written && !image.uploaded && !history && !buffer.gpu_written && writebacks.empty());
    {DescriptorWrites writes;writes.capture(build);writes.discard();} // failed search twin
    assert(!image.gpu_written && !image.uploaded && !history && !buffer.gpu_written && writebacks.empty());
    DescriptorWrites writes;writes.capture(build);writes.commit();writes.commit();
    assert(image.gpu_written && image.uploaded && history==1 && buffer.gpu_written && writebacks.size()==1);
    assert(writebacks[0].p==&buffer && writebacks[0].lo==32 && writebacks[0].hi==96);
    build();assert(history==2 && writebacks.size()==2);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/'publish.cpp';exe=f.with_suffix('')
    f.write_text(pre+'template<class Write> '+block(mem,'void publish_pool_write(')+
                 block(tex,'void texture_written(')+block(tex,'void texture_gpu_wrote(')+
                 case.replace('IMAGE_EFFECT',image_effect).replace('MIRROR_EFFECT',mirror_effect))
    subprocess.run(['c++','-std=c++20','-I'+str(vk),f,'-o',exe],check=True)
    subprocess.run([exe],check=True)
print('PASS: pending pipeline and failed twin leave actual image ownership, writer history and SSBO writebacks untouched')
