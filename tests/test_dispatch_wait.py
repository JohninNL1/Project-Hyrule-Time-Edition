"""RX_VK_DISPATCH_WAIT (Longshot #4224): which of the game's dispatches go without the renderer's barrier before them. The real functions of
vk_texture.cpp, with a counter in the place of the command buffer."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r'''
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
using VkCommandBuffer = int*;
#define VK_NULL_HANDLE nullptr
std::atomic<uint64_t> work_epoch{1};
std::atomic<bool> par_active{false};
thread_local VkCommandBuffer last_barrier_cmd = nullptr;
thread_local uint64_t last_barrier_epoch = 0;
bool env_value_off(const char* e) { return !*e || !strcmp(e, "0"); }
bool env_on(const char* n) { const char* e = getenv(n); return e && !env_value_off(e); }
void logf(const char*, ...) {}
void work() { work_epoch++; }   // (vk_work.h note_work: any command but a full barrier's own)
int barriers = 0;
void full_barrier(VkCommandBuffer cmd, const char*) {
    if (cmd == last_barrier_cmd && work_epoch == last_barrier_epoch) return;
    work(), barriers++, last_barrier_cmd = cmd, last_barrier_epoch = work_epoch;
}
struct GameDispatch { const bool run; explicit GameDispatch(VkCommandBuffer cmd); ~GameDispatch(); };
@@CUT@@
int a, b;
/// One of the game's dispatches: whether a barrier came before it. between: a command of the renderer's own after that was decided
bool waits(VkCommandBuffer cmd, bool plain = true, bool between = false) {
    const int had = barriers;
    dispatch_start_barrier(cmd, plain);
    const bool waited = barriers != had;
    if (between) work();
    { const GameDispatch game(cmd); work(); }
    return waited;
}
int main(int argc, char** argv) {
    const bool on = argc > 1;   // (the switch at 0)
    work();
    assert(waits(&a));
    assert(waits(&a) == !on && waits(&a) == !on);
    work();                       // (a draw, a copy, an image's transition)
    assert(waits(&a) && waits(&a) == !on);
    full_barrier(&a, "the game's");
    assert(!waits(&a));           // (nothing since it, whatever the switch says)
    assert(waits(&a) == !on);
    assert(waits(&a, false));     // (an upscaler's place, a dump)
    assert(waits(&a) == !on);
    assert(waits(&b) && waits(&b) == !on && waits(&a));   // (another command buffer)
    assert(waits(&a, true, true) == !on);
    assert(waits(&a));            // (the renderer's own command before the last one: that one is no part of the run)
    par_active = true;
    assert(waits(&a) && waits(&a));
    puts(on ? "ok on" : "ok off");
}
'''


def main():
    cxx = shutil.which('clang++') or shutil.which('g++')
    if not cxx:
        print('SKIP: no C++ compiler'); return
    source = (ROOT / 'gpu/vk/vk_texture.cpp').read_text()
    start, end = 'thread_local uint64_t game_dispatch_epoch', 'thread_local VkCommandBuffer last_pass_end_cmd'
    assert source.count(start) == 1 and source.count(end) == 1
    cut = source[source.index(start):source.index(end)]
    cut = 'namespace {\n' + cut[:cut.rindex('namespace {')]
    draw = (ROOT / 'gpu/vk/vk_draw.cpp').read_text()
    for call in ('vkCmdDispatchIndirect(cmd, args.buffer, args.offset);', 'vkCmdDispatch(cmd, x, y, z);'):
        assert draw.count('const GameDispatch game(cmd);\n            ' + call) == 1, call
    env = {k: v for k, v in os.environ.items() if not k.startswith('RX_VK_')}
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / 'wait.cpp', Path(tmp) / 'wait'
        src.write_text(FIXTURE.replace('@@CUT@@', cut))
        subprocess.run([cxx, '-std=c++20', '-O1', '-w', str(src), '-o', str(exe)], check=True)
        for value, args in ((None, []), ('1', []), ('0', ['on'])):
            subprocess.run([str(exe), *args], env=env | ({} if value is None else {'RX_VK_DISPATCH_WAIT': value}), check=True)
    print('PASS: dispatch barriers')


if __name__ == '__main__':
    sys.exit(main())
