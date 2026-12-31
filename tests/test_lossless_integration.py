"""Exercise the actual frame-set adapter's history/copy order with a stand-in backend."""
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from srccut import block
ROOT=Path(__file__).resolve().parents[1]


def main():
    source=(ROOT/'gpu/vk/vk_framegen.cpp').read_text()
    assert 'int lossless_frame(' in source, 'Lossless is not connected to frame sets'
    helper=block(source,'int lossless_frame(')
    idle=block(source,'void framegen_idle(bool recorded)')
    assert 'std::exchange(lossless_given, false)' in idle, 'Lossless needs independent use accounting'
    assert 'lossless_due' in idle and 'lossless_drop();' in idle, 'Lossless must retire independently of shared sets'
    fixture=r'''
#include <cstdint>
#include <cstdio>
#include <vector>
using VkCommandBuffer=int;using VkImage=int;
struct Sub { int aspect,level,layer,count; };struct Offset { int x,y,z; };struct Extent { uint32_t w,h,d; };
struct VkImageCopy { Sub from;Offset a;Sub to;Offset b;Extent extent; };
constexpr int VK_IMAGE_ASPECT_COLOR_BIT=1,VK_IMAGE_LAYOUT_GENERAL=1;
struct Img { int image; };struct OutSet { Img frame[2]{{20},{21}}; };
struct { Img frames[2]{{10},{11}}; OutSet sets[3]; } fg;
std::vector<int> events;bool ready=true,made=false,lossless_given=false;
bool lossless_ready(uint32_t,uint32_t) { return ready; }
void note_work() {events.push_back(6);}void full_barrier(int) {events.push_back(1);}
namespace lossless {
void prepare(int) {events.push_back(2);}int frame_image() {return 30;}int output_image() {return 40;}
bool last_reset=false;
bool record(int,bool reset,uint32_t) {last_reset=reset;events.push_back(4);return made;}
void advance() {events.push_back(5);}
}
void vkCmdCopyImage(int,int from,int,int to,int,int,const VkImageCopy*) {events.push_back(from==10&&to==30?3:from==40&&to==20?7:99);}
''' + helper + r'''
#define CHECK(x) do {if(!(x)){fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x);return 1;}}while(0)
int main() {
    OutSet& set=fg.sets[0];ready=false;
    CHECK(lossless_frame(1,set,0,160,96,true)==0 && events.empty());
    ready=true;made=false;
    CHECK(lossless_frame(1,set,0,160,96,true)==0 && lossless::last_reset);
    CHECK((events==std::vector<int>{1,2,3,4,5,6})); // history advanced exactly once even without midpoint
    events.clear();made=true;
    CHECK(lossless_frame(1,set,0,160,96,false)==1 && !lossless::last_reset);
    CHECK((events==std::vector<int>{1,2,3,4,5,6,7}));
    puts("PASS: Lossless frame adapter: reset/warmup, exactly-once history, input/output copy order and failure");
}
'''
    assert 'lossless_drop();' in block(source,'void drop_size()'), 'Lossless resources survive resize/idle release'
    record=block(source,'bool framegen_record(')
    assert 'm == 2 && !native_pq && !opts.hdr && !dev.hdr' in record and 'lossless_frame(' in record, 'Lossless needs fixed2x SDR admission'
    assert 'opts.framegen_by == 0' in record and 'lossless_sequence + 1 != sequence' in record, 'Lossless selection/history gaps are not handled'
    with tempfile.TemporaryDirectory() as d:
        c,exe=Path(d)/'adapter.cpp',Path(d)/'adapter';c.write_text(fixture)
        subprocess.run(['c++','-std=c++20','-Wall','-Wextra','-Werror',str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)


if __name__=='__main__':main()
