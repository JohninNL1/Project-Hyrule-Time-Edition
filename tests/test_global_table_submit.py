"""Both command buffers have been recorded before the first submit's result arrives."""
from pathlib import Path
import tempfile, subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from srccut import block
root = Path(__file__).resolve().parents[1]
src = (root/'gpu/vk/vk_replay.cpp').read_text()
assert 'ordered_recording_submit(' in src, 'a rejected update can be lost before an already-recorded observer submits'
# (the helper, its four callers, and the submit thread's (RX_VK_SUBMIT_THREAD): the submit, made again, and made without its commands)
make = block(src,'VkResult submits_make(')
assert src.count('ordered_recording_submit(')-make.count('ordered_recording_submit(')==5
assert make.count('ordered_recording_submit(')==3 and 'vkQueueSubmit2' not in make
# (a submission may be left out only after the helper gave its failure back, which it never does with the page table active: run below)
assert make.index('ordered_recording_submit(')<make.index('left_out = true')
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/'submit.cpp'
    path.write_text('''
#include <vulkan/vulkan.h>
#include "startup_submission.h"
namespace loading_ui=mkwvk::loading_ui;
#include <cassert>
#include <stdexcept>
struct {VkQueue queue{};} dev;
int table=0, budget=0, observed=0, calls=0;
bool active=true;
int mkwvk_table_active(){return active;}
void logf(const char*,...){}
[[noreturn]] void replay_fatal(const char*){throw std::runtime_error("lost recording");}
void device_lost(){replay_fatal("device lost");}
VkResult vkQueueSubmit2(VkQueue,uint32_t,const VkSubmitInfo2* s,VkFence){
    ++calls;
    if(budget){--budget;return VK_ERROR_OUT_OF_DEVICE_MEMORY;}
    if(s->flags==1)table=27;else observed=table;
    return VK_SUCCESS;
}
'''+block(src,'VkResult ordered_recording_submit(')+'''
int main(){
    VkSubmitInfo2 A{}, B{}; A.flags=1; // B assumes A and carries no table update.
    budget=1; ordered_recording_submit(A,{}); ordered_recording_submit(B,{});
    assert(observed==27 && calls==3);
    table=observed=calls=0;budget=2;
    try{ordered_recording_submit(A,{});ordered_recording_submit(B,{});assert(false);}catch(const std::runtime_error&){}
    assert(!observed && calls==2 && !table);
    // Without the table the failure is the caller's; with it no failure ever comes back.
    active=false;calls=0;budget=9;
    assert(ordered_recording_submit(A,{})==VK_ERROR_OUT_OF_DEVICE_MEMORY);
    active=true;
    for(int refused=1;refused<9;refused++){
        budget=refused;
        try{assert(ordered_recording_submit(A,{})==VK_SUCCESS);}catch(const std::runtime_error&){}
    }
}
''')
    exe=Path(tmp)/'submit'
    subprocess.run(['c++','-std=c++20','-I'+str(root/'gpu/vk'),'-I'+str(next((root/'deps/cpm/vulkanheaders').glob('*/include'))),path,'-o',exe],check=True)
    subprocess.run([exe],check=True)
print('PASS: recorded observer submits only after its predecessor was accepted')
