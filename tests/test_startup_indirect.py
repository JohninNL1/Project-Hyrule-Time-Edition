"""Known nonempty submitted indirect arguments are required for image provenance."""
from pathlib import Path
import subprocess,tempfile,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
from srccut import block
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=ROOT/'gpu/vk/startup_indirect.h'
    assert p.exists(),'indirect max-record capacity is still treated as proof of nonempty work'
    producer=block((ROOT/"gpu/vk/vk_draw.cpp").read_text(),"    const auto note_guest_content = [&]")+";"
    if "--baseline" in sys.argv:
        first=producer.index("        const bool nonempty =")
        last=producer.index("        for (int i = 0;",first)
        producer=producer[:first]+"        (void)read_arguments;\n        const bool nonempty = d.indirect ? d.max > 0 : d.mesh ? d.groups[0] > 0 : d.count > 0;\n"+producer[last:]
    fixture=r'''
#include "startup_indirect.h"
#include "startup_content.h"
#include "startup_loading.h"
#include <functional>
#include <cassert>
#include <cstring>
#include <vector>
using namespace mkwvk::loading_ui;
namespace loading_ui=mkwvk::loading_ui;
static bool gpu_written=false;
static std::function<bool(uint64_t,void*,size_t)> reader;
static bool memory_writeback_ever(uint64_t,size_t){return gpu_written;}
static bool memory_gpu_written(uint64_t,size_t){return gpu_written;}
static bool memory_read_as_submitted(uint64_t a,void* p,size_t n){return reader(a,p,n);}
struct Host{uint64_t (*gpu_guest)(uint64_t);};
static uint64_t guest(uint64_t a){return a;}static Host h{guest};static Host* host=&h;
struct DrawArgs{uint64_t indirect=64,count_addr=0;int max=2,stride=0,count=0,instances=1;bool indexed=false,mesh=false;int groups[3]{1,1,1};};
struct Target{GuestContent guest_content;};
int main(){
 uint32_t count=0;std::vector<uint32_t> words(40,0);bool known=true;
 auto read=[&](uint64_t address,void* out,size_t n){if(!known)return false;if(address==8&&n==4){memcpy(out,&count,n);return true;}if(address<64||address+n>64+words.size()*4)return false;memcpy(out,(char*)words.data()+address-64,n);return true;};
 for(bool indexed:{false,true}){
  const int stride=indexed?20:16;
  auto draw=[&](uint64_t counts=0){return nonempty_indirect(64,2,stride,indexed,false,counts,read);};
  words.assign(40,0);assert(!draw());words[0]=3;assert(!draw());words[1]=1;assert(draw());
  count=0;assert(!draw(8));count=1;assert(draw(8));
  words[0]=0;assert(!draw());words[0]=3;words[1]=0;assert(!draw());
  words[1]=1;known=false;assert(!draw());known=true;
 }
 words.assign(40,0);words[0]=words[1]=1;assert(!nonempty_indirect(64,1,12,false,true,0,read));words[2]=1;assert(nonempty_indirect(64,1,12,false,true,0,read));
 assert(!nonempty_indirect(UINT64_MAX-8,2,20,true,false,0,read));
 reader=read;loading_ui::state.begin();start_content_tracking();auto ticket=begin_content_recording(1);use_content_recording(ticket);ticket->complete(true);
 DrawArgs d;Target target;struct{int n=1;Target* color[1];} at;at.color[0]=&target;
 auto production=[&]{
'''+producer+r'''
 note_guest_content();};
 for(bool indexed:{false,true}){d.indexed=indexed;words.assign(40,0);production();assert(!target.guest_content.valid());words[0]=3;production();assert(!target.guest_content.valid());words[1]=1;production();assert(target.guest_content.valid());target.guest_content.clear();
 d.count_addr=8;count=0;production();assert(!target.guest_content.valid());d.count_addr=0;
 gpu_written=true;production();assert(!target.guest_content.valid());gpu_written=false;known=false;production();assert(!target.guest_content.valid());known=true;}
}'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);c=d/'indirect.cpp';c.write_text(fixture);exe=d/'indirect'
        subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    print('PASS: indexed/nonindexed indirect zero-count/instance/vertex, unknown and nonempty submitted arguments')
if __name__=='__main__':main()
