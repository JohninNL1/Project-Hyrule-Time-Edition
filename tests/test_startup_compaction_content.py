"""Run the production compaction copy/rebind boundary with pending/rejected/accepted producers."""
from pathlib import Path
import subprocess,tempfile,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from srccut import between

def main():
    text=(ROOT/'gpu/vk/vk_texture.cpp').read_text()
    compact=between(text,'        vkCmdCopyImage(cmd, t->image,','        t->last_value = std::max(t->last_value, rec_value);')
    if '--baseline' in sys.argv:
        compact='\n'.join(line for line in compact.splitlines() if 'rebind_copy' not in line)+'\n'
    fixture=r'''
#include "startup_content.h"
#include <cassert>
#include <cstdint>
#include <unordered_map>
#include <vector>
using namespace mkwvk::loading_ui;
using VkImage=uint64_t;using VkCommandBuffer=uint64_t;
constexpr int VK_IMAGE_LAYOUT_GENERAL=0;
struct Texture { VkImage image=1;GuestContent guest_content;std::unordered_map<int,int> views; };
struct {std::vector<VkImage> old_images;std::vector<int> old_views;} compact;
static int copies=0;
static void vkCmdCopyImage(VkCommandBuffer,VkImage from,int,VkImage to,int,uint32_t count,const int*){assert(from&&to&&from!=to&&count);copies++;}
static bool compact_names_moved(){return true;}static void destroy_bump(Texture*){}
static void replace_image(Texture* t,VkImage image){VkCommandBuffer cmd=1;std::vector<int> regions{1};
'''+compact+r'''
}
static void seed(Texture& texture,uint64_t order,VkImage image){texture.image=image;auto original=begin_content_recording(order);use_content_recording(original);texture.guest_content.write(true);original->complete(true);assert(texture.guest_content.valid());}
int main(){
 start_content_tracking();Texture texture;
 seed(texture,1,1);auto pending=begin_content_recording(2);use_content_recording(pending);replace_image(&texture,2);
 assert(texture.image==2&&copies==1&&!texture.guest_content.valid());pending->complete(false);assert(!texture.guest_content.valid());
 seed(texture,3,3);auto accepted=begin_content_recording(4);use_content_recording(accepted);replace_image(&texture,4);assert(!texture.guest_content.valid());accepted->complete(true);assert(texture.guest_content.valid());
 seed(texture,5,5);use_content_recording({});replace_image(&texture,6);assert(!texture.guest_content.valid()); // an unknown recording cannot inherit old-image proof
 seed(texture,7,7);stop_content_tracking();use_content_recording({});replace_image(&texture,8);assert(texture.image==8&&texture.guest_content.valid()); // gameplay compaction remains unchanged after handoff
}
'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);c=d/'compaction.cpp';c.write_text(fixture);exe=d/'compaction'
        subprocess.run(['c++','-std=c++17','-pthread','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    print('PASS: actual compaction image rebind requires pending/accepted copy provenance; failed/unknown copies cannot qualify')
if __name__=='__main__':main()
