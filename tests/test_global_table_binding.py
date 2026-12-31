"""Record actual coverage/admission and barrier commands against a deferred Vulkan command sink."""
from pathlib import Path
import tempfile
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from srccut import block
vk=ROOT/'gpu/vk'
m=(vk/'vk_memory.cpp').read_text()
d=(vk/'vk_draw.cpp').read_text()
e=(vk/'global_table_eligibility.h').read_text()
pre=r"""
#include <vulkan/vulkan.h>
#include "global_page_table.h"
#include "descriptor_writes.h"
#include <atomic>
#include <cassert>
#include <cstring>
#include <map>
#include <mutex>
#include <vector>
using namespace mkwvk;
VkBuffer guest_pages_buffer = (VkBuffer)1;
GlobalPageTable* ordered_pages = nullptr;
std::atomic<bool> table_retry{false}, table_ready{false};
std::mutex pools_mu;
uint64_t pages = 0, maps = 1, physical = kPageWindows[0].base;
uint64_t alias = physical, heap = 0x987650000ull;
bool allocate = true, host_tracking = true;
int nvn_table_tracking_available(){return host_tracking;}
void* allocate_table(size_t n) { return allocate ? std::malloc(n) : nullptr; }
uint64_t memory_guest_pages() {return pages;}
uint64_t nvn_table_mapping(uint64_t a) { return !a ? maps : a==kPageWindows[2].base ? alias : 0; }
void nvn_table_aliases(void (*visit)(uint64_t,void*),void* ctx) {
    if (alias) visit(kPageWindows[2].base,ctx);
}
struct BufferRef { VkBuffer buffer; uint64_t offset,size,address; explicit operator bool() const { return buffer; } };
struct GlobalBufferBinding { uint64_t gpu; BufferRef ref; };
struct Pool {
    uint64_t lo,hi,address; VkBuffer buffer, mirror;
    enum {MIRROR_NONE,MIRROR_ON} mstate=MIRROR_NONE;
    bool sparse=false; std::vector<uint8_t> has;
};
uint64_t buffer_address(VkBuffer){return heap+0x200000;}
void sparse_table(const Pool&,uint64_t,size_t,size_t){std::abort();}
std::map<uint64_t,Pool> imported;
struct {VkDevice device;} dev;
VkDeviceAddress vkGetBufferDeviceAddress(VkDevice,const VkBufferDeviceAddressInfo*) { return heap+0x200000; }
struct Command { char which; uint64_t first; std::vector<uint64_t> data; };
std::vector<Command> cmds;
void end_pass(VkCommandBuffer) {cmds.push_back({'E',0,{}});}
void vkCmdPipelineBarrier2(VkCommandBuffer,const VkDependencyInfo* d) {
    auto& b=d->pBufferMemoryBarriers[0];
    assert(d->bufferMemoryBarrierCount==1 && b.buffer==guest_pages_buffer && b.size==VK_WHOLE_SIZE);
    bool before=b.dstStageMask==VK_PIPELINE_STAGE_2_TRANSFER_BIT;
    assert(before ? (b.srcAccessMask & VK_ACCESS_2_MEMORY_READ_BIT) : b.dstAccessMask==VK_ACCESS_2_SHADER_READ_BIT);
    cmds.push_back({before?'B':'A',0,{}});
}
void vkCmdUpdateBuffer(VkCommandBuffer,VkBuffer b,VkDeviceSize offset,VkDeviceSize n,const void* bytes) {
    assert(b==guest_pages_buffer && n<=65536 && n && n%8==0);
    auto* a=(const uint64_t*)bytes;
    cmds.push_back({'U',offset/8,{a,a+n/8}});
}
// (mesh draws that wait in a batch were built on the table as it is: it does not change under them)
bool batch_waits=false, batch_table_moves=false;
bool fallback_batch_holds_table() {return batch_waits && (batch_table_moves=true);}
bool fallback_batch_table_moves() {return batch_table_moves;}
struct Stage {int nvn_stage; struct {bool uses_global_memory,uses_render_area;} info;};
struct Program {std::vector<Stage> stages; bool fallback;};
struct NvnState{};
namespace Shader::Backend::SPIRV {int graphics_table_loads=1;}
struct {bool diagnostic_bound=true; std::vector<GlobalBufferBinding> global_buffers; bool co_table=false;} writer;
auto& dw(){return writer;}
std::atomic<uint64_t> global_table_checks{0}, global_table_refusals{0}, global_table_searches{0};
int builds=0, searches=0;
Program twin{};
// (RX_VK_OVERLAP2=4: a buffer to be read from a copy, and whether the prepared package has the program's search variant)
enum CoHold {kCoTwin};
bool co_ready=true;
int co_asked=0, co_held=0;
bool co_twin_ready(const Program&){return ++co_asked,co_ready;}
void memory_co_hold(CoHold){++co_held;}
bool change_on_twin=false;
void build_descriptors(const NvnState&,const Program& p){
    ++builds;
    if (&p==&twin && change_on_twin) ordered_pages->set(physical+0x10000,physical+0x11000,heap+0x330000);
}
void build_descriptors(const NvnState&,const Program& p);
const Program* program_search_twin(const Program&,const NvnState&,const uint8_t*){++searches;return &twin;}
"""
cases=r"""
int main() {
    auto virt=kPageWindows[2].base;
    assert(!memory_table_start());
    pages=1;
    allocate=false;
    assert(!memory_table_start() && !ordered_pages);
    allocate=true;
    host_tracking=false;
    assert(!memory_table_start() && !ordered_pages);
    host_tracking=true;
    VkBuffer direct=(VkBuffer)2, mirror=(VkBuffer)3, stream=(VkBuffer)4;
    imported[physical]={physical,physical+0x20000,heap,direct,mirror};
    assert(memory_table_start());
    Program program{{{0,{true,false}}},false};
    bool prepared=false; uint8_t types[8]{};
    auto bind=[&](uint64_t g,VkBuffer b,uint64_t off,unsigned n){
        writer.global_buffers={{g,{b,off,n,0}}};
        DescriptorWrites writes;
        const auto* selected=global_table_program({},program,{},types,prepared,writes);
        if(selected)writes.commit();
        return selected;
    };
    // A pointer reached from a physical descriptor can target a virtual block which has
    // never appeared as an SSBO. Publishing it must not depend on descriptor history.
    assert(bind(physical,direct,0,8)==&program);
    bool pointer_visible=false;
    for(const auto& update:cmds) if(update.which=='U' && kPageWindows[2].first>=update.first &&
       kPageWindows[2].first-update.first<update.data.size())
        pointer_visible=update.data[kPageWindows[2].first-update.first]==heap;
    assert(pointer_visible);
    auto first=cmds;
    cmds.clear();
    auto mapped_target=[&] {
        uint64_t value=UINT64_MAX;
        for(const auto& update:cmds) if(update.which=='U' && kPageWindows[2].first>=update.first &&
           kPageWindows[2].first-update.first<update.data.size())
            value=update.data[kPageWindows[2].first-update.first];
        return value;
    };
    ++maps;alias=physical+0x10000;
    assert(bind(physical,direct,0,8)==&program && mapped_target()==heap+0x10000);
    ++maps;alias=0;cmds.clear();
    assert(bind(physical,direct,0,8)==&program && mapped_target()==0);
    ++maps;alias=physical;cmds.clear();
    assert(bind(physical,direct,0,8)==&program && mapped_target()==heap);
    cmds.clear();
    assert(bind(virt+32,direct,32,8)==&program && prepared && !searches && builds==5);
    assert(first.size()>=4 && first.front().which=='E' && first[1].which=='B' && first.back().which=='A');
    cmds.clear();
    assert(bind(virt+32,direct,32,8)==&program && cmds.empty());
    // The short way's question (vk_draw_runs.h): the same answer for a binding, nothing recorded, and "no" where the table is to change or did.
    {
        assert(bind(physical,direct,0,16)==&program);
        const size_t recorded=cmds.size();
        uint64_t seen=~0ull;
        const GlobalBufferBinding good{physical,{direct,0,16,0}}, copy{physical,{stream,0,16,0}};
        assert(memory_table_stands(nullptr,0,seen) && seen==ordered_pages->generation());
        assert(memory_table_stands(&good,1,seen) && !memory_table_stands(&copy,1,seen));
        ordered_pages->set(physical,physical+0x20000,heap+0x600000);
        assert(ordered_pages->has_updates() && !memory_table_stands(nullptr,0,seen) && ordered_pages->has_updates());
        ordered_pages->set(physical,physical+0x20000,heap);
        VkCommandBuffer c{};
        memory_table_apply(c,{});
        assert(!ordered_pages->has_updates() && !memory_table_stands(nullptr,0,seen));   // (as it was, but by way of another: asked anew)
        seen=~0ull;
        assert(memory_table_stands(&good,1,seen));
        cmds.resize(recorded);
    }
    // Change the descriptor's actual buffer. A stale page cannot pass the proof, and a valid
    // stream descriptor must execute the original search regardless of its prior positive memo.
    change_on_twin=true;
    assert(bind(virt+32,stream,32,8)==&twin && searches==1);
    assert(!ordered_pages->has_updates()); // search fallback follows newly changed physical pages on its own miss path
    change_on_twin=false;
    assert(bind(virt+32,mirror,32,8)==&twin && searches==2);
    ordered_pages->set(physical,physical+0x20000,heap+0x200000);
    // With mesh draws waiting: no program yet, nothing recorded, no pass ended, and the update still to come once they are drawn.
    auto before=cmds;
    cmds.clear();
    batch_waits=true;
    assert(!bind(virt+32,mirror,32,8) && cmds.empty() && batch_table_moves && ordered_pages->has_updates() && searches==2);
    batch_waits=batch_table_moves=false;
    cmds=before;
    assert(bind(virt+32,mirror,32,8)==&program);
    // The table covers the draw, but one of its buffers is to be read from a copy: the search variant, only where it is prepared. Else the program itself, and the
    // game told to wait for the frame. Nothing is asked for the draws without such a buffer.
    assert(!co_asked);
    writer.co_table=true;
    const int before_twin=searches;
    assert(bind(virt+32,mirror,32,8)==&twin && searches==before_twin+1 && co_asked==1 && !co_held);
    co_ready=false;
    assert(bind(virt+32,mirror,32,8)==&program && searches==before_twin+1 && co_held==1);
    writer.co_table=false;
    assert(bind(virt+32,mirror,32,8)==&program && co_asked==2 && co_held==1);
    auto entry=[&](const std::vector<Command>& commands) {
        uint64_t val=0;
        for(auto& c:commands) if(c.which=='U' && kPageWindows[2].first>=c.first &&
          kPageWindows[2].first-c.first<c.data.size()) val=c.data[kPageWindows[2].first-c.first];
        return val;
    };
    assert(entry(first)==heap && entry(cmds)==heap+0x200000);
    ++maps;alias=physical+0x10000;cmds.clear();
    assert(bind(virt+32,mirror,32,8)==&twin);
    assert(bind(virt+32,mirror,0x10020,8)==&program);
    assert(entry(cmds)==heap+0x210000);
    ++maps;alias=0;cmds.clear();
    assert(bind(virt,direct,0,8)==&twin && !cmds.empty() && entry(cmds)==0);
    Shader::Backend::SPIRV::graphics_table_loads=2;
    assert(bind(virt,stream,0,16)==&program); // comparison returns search data
    writer.diagnostic_bound=false;
    assert(bind(physical,mirror,0,16)==&twin);
    Shader::Backend::SPIRV::graphics_table_loads=0;
    assert(bind(virt,stream,0,8)==&program && !prepared);
    std::puts("PASS: real allocation fallback, pipeline admission, idle/generation changes, copied command data and ordered barriers");
}
"""
parts=[block(m,'bool memory_table_start()').replace('std::malloc(sizeof(GlobalPageTable))','allocate_table(sizeof(GlobalPageTable))'),
       block(m,'uint32_t table_refresh('),block(m,'bool table_covers('),block(m,'bool memory_table_stands('),
       block(m,'bool memory_table_apply('),block(e,'inline bool uses_global_table('),
       block(d,'const Program* global_table_program(')]
with tempfile.TemporaryDirectory() as tmp:
    src=Path(tmp)/'binding.cpp'
    src.write_text(pre+'\n'.join(parts)+cases)
    exe=Path(tmp)/'binding'
    subprocess.run(['g++','-std=c++20','-O1','-D__PROSPERO__','-I'+str(vk),'-I'+str(next((ROOT/'deps/cpm/vulkanheaders').glob('*/include'))),src,'-o',exe],check=True)
    subprocess.run([exe],check=True)
