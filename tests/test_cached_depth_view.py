"""A cached image view restores its format, so comparison validation never uses another view's format."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from srccut import block
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--source',type=Path,default=ROOT)
p.add_argument('--headers',type=Path,required=True)
a=p.parse_args()
s=(a.source/'gpu/vk/vk_draw.cpp').read_text()
prelude=r'''
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <unordered_map>
struct Texture {};
struct nvn_tex { struct { int target=0,format=0,width=1,height=1,depth=1,levels=1; } d; uint64_t gpu=0; };
struct nvn_view { bool set_format=false,set_target=false; int format=0,target=0; };
enum class ViewUse { Sample, Storage };
struct ParLock {};
Texture images[4];
int made_views=0;
bool env_on(const char*) { return false; }
void logf(const char*,...) {}
uint32_t texture_slot_version(int) { return 1; }
uint64_t texture_destroy_generation() { return 1; }
uint32_t texture_epoch() { return 1; }
bool texture_kept_since(Texture*,uint64_t,uint64_t) { return true; }
bool texture_touch_quick(Texture*,bool) { return true; }
Texture* texture_touch(Texture* t,bool) { return t; }
bool texture_of(int slot,nvn_tex* t,nvn_view*,bool*) { t->gpu=slot; return slot<3; }
Texture* texture_get(const nvn_tex* t,bool) { return &images[t->gpu]; }
VkImageView texture_view(Texture*,const nvn_tex* t,const nvn_view*,VkImageViewType,ViewUse,VkFormat* format,VkFormat) {
    ++made_views;
    *format=t->gpu==1 ? VK_FORMAT_R32_SFLOAT : VK_FORMAT_D16_UNORM;
    return (VkImageView)(uintptr_t)(100+t->gpu);
}
uint32_t image_level(Texture*,uint32_t level) { return level; }
uint32_t view_level(const nvn_view*) { return 0; }
int64_t st_view_kept=0;
thread_local VkFormat last_view_format=VK_FORMAT_UNDEFINED;
'''
checks=r'''
#define CHECK(x) do { if(!(x)) { std::fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x); return 1; } } while(0)
int main() {
    const auto type=VK_IMAGE_VIEW_TYPE_2D;
    auto color=texture_view_of(1,type,ViewUse::Sample);
    CHECK(last_view_format==VK_FORMAT_R32_SFLOAT);
    auto depth=texture_view_of(2,type,ViewUse::Sample);
    CHECK(last_view_format==VK_FORMAT_D16_UNORM);
    CHECK(texture_view_of(1,type,ViewUse::Sample)==color);
    CHECK(last_view_format==VK_FORMAT_R32_SFLOAT);
    CHECK(texture_view_of(2,type,ViewUse::Sample)==depth);
    CHECK(last_view_format==VK_FORMAT_D16_UNORM);
    CHECK(made_views==2);
    CHECK(!texture_view_of(3,type,ViewUse::Sample));
    CHECK(last_view_format==VK_FORMAT_UNDEFINED);
    std::puts("PASS: cached/reinterpreted view formats survive interleaved depth and color lookups");
}
'''
cache=block(s,'struct HandleHit {')+';\nstd::unordered_map<uint64_t,HandleHit>& handle_hits() { static std::unordered_map<uint64_t,HandleHit> hits; return hits; }\n'
with tempfile.TemporaryDirectory() as d:
    cpp,exe=Path(d)/'cache.cpp',Path(d)/'cache'
    cpp.write_text(prelude+cache+block(s,'VkImageView texture_view_of(')+checks)
    subprocess.run(['g++','-std=c++20','-O1','-I'+str(a.headers),str(cpp),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
