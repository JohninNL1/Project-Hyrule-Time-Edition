"""Run actual guest-submit policy: recorded/pending/rejected writes never qualify a present."""
from pathlib import Path
import subprocess,tempfile,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from srccut import block

def main():
    replay=(ROOT/'gpu/vk/vk_replay.cpp').read_text()
    assert 'loading_ui::submitted(' in replay,'guest-content proofs are published without actual submit acceptance'
    fixture=r'''
#include <vulkan/vulkan.h>
#include "startup_submission.h"
#include "startup_loading.h"
namespace loading_ui=mkwvk::loading_ui;
#include <cassert>
#include <stdexcept>
struct { VkQueue queue{}; } dev;
static bool table=false;static VkResult result=VK_SUCCESS;
int mkwvk_table_active(){return table;}
void logf(const char*,...){}
[[noreturn]] void replay_fatal(const char*){throw std::runtime_error("failed");}
void device_lost(){replay_fatal("lost");}
VkResult vkQueueSubmit2(VkQueue,uint32_t,const VkSubmitInfo2*,VkFence){return result;}
'''+block(replay,'VkResult ordered_recording_submit(')+r'''
int main(){
 using namespace mkwvk::loading_ui;
 start_content_tracking();GuestContent image,copied;
 auto a=begin_content_recording(1);bind_content_command(11,a);use_content_recording(a);image.write(true);
 auto b=begin_content_recording(2);bind_content_command(12,b);use_content_recording(b);copied.copy(image,true);
 assert(!image.valid() && !copied.valid()); // recorder part has not reached a real queue submission
 VkCommandBufferSubmitInfo command{VK_STRUCTURE_TYPE_COMMAND_BUFFER_SUBMIT_INFO};
 VkSubmitInfo2 submit{VK_STRUCTURE_TYPE_SUBMIT_INFO_2};submit.commandBufferInfoCount=1;submit.pCommandBufferInfos=&command;
 command.commandBuffer=(VkCommandBuffer)11;result=VK_ERROR_OUT_OF_HOST_MEMORY;
 assert(ordered_recording_submit(submit,{})==result);assert(!image.valid());
 command.commandBuffer=(VkCommandBuffer)12;result=VK_SUCCESS;
 assert(ordered_recording_submit(submit,{})==VK_SUCCESS);assert(!copied.valid());
 Loading loader;loader.begin();assert(!loader.presented(copied.valid(),true));assert(loader.active()); // successful present cannot bless rejected producer
 auto c=begin_content_recording(3);bind_content_command(13,c);use_content_recording(c);image.write(true);
 auto d=begin_content_recording(4);bind_content_command(14,d);use_content_recording(d);copied.copy(image,true);
 command.commandBuffer=(VkCommandBuffer)14;ordered_recording_submit(submit,{});assert(!copied.valid()); // held recorder predecessor still pending
 command.commandBuffer=(VkCommandBuffer)13;ordered_recording_submit(submit,{});assert(!copied.valid());assert(image.valid());assert(loader.presented(image.valid(),true));
 // A real held batch publishes command-buffer producers in queue order.
 auto e=begin_content_recording(5);bind_content_command(15,e);use_content_recording(e);image.write(true);
 auto f=begin_content_recording(6);bind_content_command(16,f);use_content_recording(f);copied.copy(image,true);
 VkCommandBufferSubmitInfo batch[2]{command,command};batch[0].commandBuffer=(VkCommandBuffer)15;batch[1].commandBuffer=(VkCommandBuffer)16;
 submit.commandBufferInfoCount=2;submit.pCommandBufferInfos=batch;ordered_recording_submit(submit,{});assert(copied.valid());
 // A copy must not depend on a worker that records a later command buffer first.
 auto future=begin_content_recording(10);use_content_recording(future);image.write(true);
 auto earlier=begin_content_recording(9);use_content_recording(earlier);copied.copy(image,true);
 future->complete(true);earlier->complete(true);assert(!copied.valid());
 stop_content_tracking();
}
'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);c=d/'submit.cpp';c.write_text(fixture);exe=d/'submit'
        subprocess.run(['c++','-std=c++17','-pthread','-I'+str(ROOT/'gpu/vk'),'-I'+str(ROOT/'deps/cpm/vulkanheaders/v1.4.345/include'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    print('PASS: actual guest-submit policy rejects failed/pending/future producer proofs; successful present alone never hands off')
if __name__=='__main__':main()
