"""Production scaled/zero upload paths cannot create content through clear or skip success."""
from pathlib import Path
import subprocess,tempfile,sys,re
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from srccut import block

def main():
    baseline='--baseline' in sys.argv
    text=subprocess.run(['git','show','HEAD:gpu/vk/vk_texture.cpp'],cwd=ROOT,text=True,capture_output=True,check=True).stdout if baseline else (ROOT/'gpu/vk/vk_texture.cpp').read_text()
    signature='bool upload_inner(' if baseline else 'UploadResult upload_inner('
    start=text.index(signature+'Texture& tex, const Ranges* dirty) {')
    prefix=text[start:text.index('    const uint64_t total = tex.guest_size;',start)]
    prefix+='    return '+('false' if baseline else 'UploadResult::Failed')+';\n}\n'
    zero=block(text,'bool upload_all_zero(')
    zero_line=next(line for line in text.splitlines() if 'if (upload_all_zero(tex, total, dirty,' in line)
    native=r'''
#include "startup_upload.h"
#include "startup_loading.h"
#include <vulkan/vulkan.h>
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstring>
#include <cstdio>
#include <thread>
#include <vector>
using namespace mkwvk::loading_ui;
using Ranges=std::vector<std::pair<uint64_t,uint64_t>>;
#define PROF(x)
static bool ahead_running=false;static int st_uploads=0,clears=0;static uint64_t upload_content_commands=0;
struct Texture { unsigned rt_pct=50,width=64,height=64;bool uploaded=false,gpu_written=false,astc=false,bc=false,sparse=false;uint64_t gpu=1,guest_size=32ull<<20;VkImage image=(VkImage)1;VkImageType type=VK_IMAGE_TYPE_2D;VkFormat format=VK_FORMAT_R8G8B8A8_UNORM;unsigned nvn_format=0; };
static void logf(const char*,...){}
static bool upload_never(const Texture&){return false;}
static void clear_to_zero(Texture&){clears++;}
static bool is_bc(VkFormat){return false;}static bool is_astc(VkFormat){return false;}
static bool memory_has_shadow(uint64_t,uint64_t){return false;}
static void helper_thread_start(){}
static std::vector<uint8_t> zeros(32u<<20);
struct Host { const uint8_t* (*gpu_ptr)(uint64_t,uint64_t*); };
static const uint8_t* ptr(uint64_t,uint64_t* n){*n=zeros.size();return zeros.data();}
static Host h{ptr};static Host* host=&h;
namespace guest_holes {using Extents=Ranges;static Extents share(const Extents& e,uint32_t t,uint32_t n){Extents out;for(auto [a,b]:e){uint64_t size=b-a;out.push_back({a+size*t/n,a+size*(t+1)/n});}return out;}}
'''+zero+'\n'+prefix
    if baseline:
        native+='UploadResult scaled(Texture& t){return upload_inner(t,nullptr)?UploadResult::GuestTransfer:UploadResult::Failed;}\n'
        native+='UploadResult zero_result(Texture& tex){uint64_t total=tex.guest_size;const Ranges* dirty=nullptr;int widen_from=0;bool large_zero_checked=false;'+zero_line.replace('return true;','return UploadResult::GuestTransfer;')+'return UploadResult::Failed;}\n'
    else:
        native+='UploadResult scaled(Texture& t){return upload_inner(t,nullptr);}\n'
        native+='UploadResult zero_result(Texture& tex){uint64_t total=tex.guest_size;const Ranges* dirty=nullptr;int widen_from=0;bool large_zero_checked=false;'+zero_line+'return UploadResult::Failed;}\n'
    native+=r'''
int main(){
 start_content_tracking();auto producer=begin_content_recording(1);use_content_recording(producer);GuestContent image,copied;Texture t;
 UploadResult first=scaled(t);assert(upload_succeeded(first));upload_content(image,first);producer->complete(true);assert(!image.valid()&&clears==1);
 auto skip=begin_content_recording(2);use_content_recording(skip);t.uploaded=true;auto skipped=scaled(t);assert(upload_succeeded(skipped));upload_content(image,skipped);skip->complete(true);assert(!image.valid()&&clears==1);
 auto zero=begin_content_recording(3);use_content_recording(zero);auto zeroed=zero_result(t);assert(upload_succeeded(zeroed));upload_content(image,zeroed);zero->complete(true);assert(!image.valid()&&clears==2);
 auto copy=begin_content_recording(4);use_content_recording(copy);copied.copy(image,true);copy->complete(true);Loading loader;loader.begin();assert(!loader.presented(copied.valid(),true)&&loader.active());
 auto actual=begin_content_recording(5);use_content_recording(actual);upload_content(image,UploadResult::GuestTransfer);assert(!image.valid());actual->complete(true);assert(image.valid());
}
'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);c=d/'upload.cpp';c.write_text(native);exe=d/'upload'
        subprocess.run(['c++','-std=c++17','-pthread','-I'+str(ROOT/'gpu/vk'),'-I'+str(ROOT/'deps/cpm/vulkanheaders/v1.4.345/include'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    print('PASS: production scaled clear, skipped and all-zero upload success never create copy-to-present provenance')
if __name__=='__main__':main()
