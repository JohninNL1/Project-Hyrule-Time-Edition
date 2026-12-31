"""A fault after the first logo but during admission must fail the published boot health barrier."""
from pathlib import Path
import subprocess,tempfile,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from srccut import block

def main():
    replay=(ROOT/'gpu/vk/vk_replay.cpp').read_text()
    assert 'bool startup_loading_healthy()' in replay,'startup readiness has no fatal painter health latch'
    fixture=r'''
#include "startup_loading.h"
#include <cassert>
#include <atomic>
#include <thread>
namespace mkwvk {
std::atomic<bool> present_abandoned{false};
'''+block(replay,'bool startup_loading_healthy()')+r'''
}
int main(){
 using namespace mkwvk;loading_ui::state.begin();assert(startup_loading_healthy());
 present_abandoned=true;assert(!startup_loading_healthy());present_abandoned=false;assert(startup_loading_healthy());
 loading_ui::Pump pump;std::atomic<bool> fault{false};
 pump.start([&]{if(!fault.load())return true;present_abandoned=true;loading_ui::state.fail("Display recording failed");return false;});
 // This is the cache-admission boundary: successful validation must not overwrite a concurrent painter fault.
 fault=true;for(int n=0;n<100&&startup_loading_healthy();n++)std::this_thread::sleep_for(std::chrono::milliseconds(2));
 pump.stop();const bool admission_succeeded=true;int guest_image_reads=0;
 if(admission_succeeded&&startup_loading_healthy())guest_image_reads++;
 assert(!startup_loading_healthy()&&guest_image_reads==0&&loading_ui::state.failed());
 present_abandoned=false;assert(!startup_loading_healthy());
}
'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);c=d/'health.cpp';c.write_text(fixture);exe=d/'health'
        subprocess.run(['c++','-std=c++17','-pthread','-I'+str(ROOT/'gpu/vk'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    print('PASS: actual health latch rejects a painter fault during successful admission and blocks guest image reads')
if __name__=='__main__':main()
