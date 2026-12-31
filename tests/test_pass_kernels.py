"""Four single compute passes from the PC's kernel pack (gpu/vk/vk_pass_kernels.h): three of them are neither made nor asked of the pack before the
game's first picture is on the screen, and are made once after it; the movies' upscale is made at its first use, as before. And the late pages'
fix, off on the PS5 without mirrors. The real functions, with the real loading state and a counter in the place of the pipelines."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import between, block

VK = Path(__file__).resolve().parents[1] / 'gpu/vk'
draw, memory, passes = ((VK / n).read_text() for n in ('vk_draw.cpp', 'vk_memory.cpp', 'vk_pass_kernels.cpp'))

# (without a record in the pack each is compiled here, as before there was one: host_kernel's third argument stays away)
assert 'host_kernel(&ci, &pipe)' in block(passes, 'bool make(Program which')
movie = block(draw, 'bool movie_upscale(VkCommandBuffer cmd')
assert 'pass_kernels::make(pass_kernels::Program::movie_upscale' in movie and 'allowed()' not in movie

mask = between(block(draw, 'void mask_stabilize('), '    static VkPipeline pipe', '    const uint32_t w = ')
FIXTURE = r'''
#include "startup_loading.h"
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
typedef struct Pipe_* VkPipeline;
typedef struct Layout_* VkPipelineLayout;
#define VK_NULL_HANDLE nullptr
#define logf(...) ((void)0)
enum { VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES, VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2 };
enum { VK_SUBGROUP_FEATURE_VOTE_BIT = 1, VK_SHADER_STAGE_COMPUTE_BIT = 1 };
struct VkPhysicalDeviceSubgroupProperties { int type; void* pNext = nullptr; int supportedOperations = 1, supportedStages = 1; };
struct VkPhysicalDeviceProperties2 { int type; void* pNext = nullptr; };
struct { void* physical; } dev;
void vkGetPhysicalDeviceProperties2(void*, void*) {}
bool env_value_off(const char* e) { return !*e || !strcmp(e, "0"); }
bool mirrors = false;
bool mirror_on() { return mirrors; }
int made = 0;
namespace mkwvk {
namespace pass_kernels {
enum class Program { late_fix, wb_diff, shadow_stab };
@@ALLOWED@@
bool make(Program, VkPipelineLayout& l, VkPipeline& p) { made++, l = (VkPipelineLayout)8, p = (VkPipeline)8; return true; }
}
struct { bool tried = false; VkPipelineLayout layout = VK_NULL_HANDLE; VkPipeline pipe = VK_NULL_HANDLE; } late_fix_pipe, wbd_pipe;
@@READY@@
@@LATE_FIX_ON@@
int blended = 0;
void mask_start() {
@@MASK@@
    blended++;
}
}
using namespace mkwvk;
/// How many of the three can run now
int running() {
    const int had = blended;
    mask_start();
    return late_fix_pipe_ready() + wbd_pipe_ready() + (blended - had);
}
int main(int argc, char** argv) {
    if (argc > 1) {   // (the late pages' fix: with mirrors or not, asked once a process)
        mirrors = argv[1][0] == '1';
        return late_fix_on();
    }
    loading_ui::state.begin();
    for (int i = 0; i < 3; i++) assert(running() == 0 && made == 0);
    loading_ui::state.presented(false, true);   // (a picture that is not the game's)
    loading_ui::state.presented(true, false);   // (the game's, refused by the display)
    assert(running() == 0 && made == 0);
    assert(loading_ui::state.presented(true, true));
    assert(running() == 3 && made == 3);
    assert(running() == 3 && made == 3);
}
'''
source = (FIXTURE.replace('@@ALLOWED@@', block(passes, 'bool allowed() {'))
          .replace('@@READY@@', block(memory, 'bool late_fix_pipe_ready() {') + '\n' + block(memory, 'bool wbd_pipe_ready() {'))
          .replace('@@LATE_FIX_ON@@', block(memory, 'bool late_fix_on() {')).replace('@@MASK@@', mask))
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'passes.cpp'
    path.write_text(source)
    env = {k: v for k, v in os.environ.items() if k not in ('RX_VK_LATE_FIX', 'RX_VK_PARALLEL')}
    for ps5 in (False, True):
        exe = Path(tmp) / f'passes{ps5:d}'
        subprocess.run(['c++', '-std=c++20', '-w', '-UNDEBUG', *(['-D__PROSPERO__'] if ps5 else []), '-I' + str(VK), path, '-o', exe], check=True)
        subprocess.run([exe], env=env, check=True)
        fix = lambda mirrors, **more: subprocess.run([exe, mirrors], env=env | more).returncode
        assert (fix('0'), fix('1')) == (0 if ps5 else 1, 1), 'the late pages\' fix: on the PS5 only with mirrors, elsewhere as before'
        assert fix('1', RX_VK_LATE_FIX='0') == 0 and fix('1', RX_VK_PARALLEL='2') == 0
print("PASS: three passes wait for the first picture, the movies' upscale does not, the late pages' fix only with mirrors on the PS5")
