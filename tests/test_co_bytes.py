"""RX_VK_CO_BYTES: which bytes of the learned pages the game changes at a frame's end (gpu/vk/co_bytes.h), and where it is asked."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / 'gpu/vk'

PROGRAM = r'''
#include "co_bytes.h"
#include <cassert>
#include <cstring>
#include <string>
#include <vector>
static std::vector<uint8_t> mem(4 * 4096, 7);
static const uint8_t* at(uint32_t page) { return page < 4 ? mem.data() + page * 4096 : nullptr; }
int main() {
    console_order::ChangedBytes b;
    b.pages({1, 2, 9});              // (9: gone from the game's memory)
    b.end(at);                       // (no beginning: nothing)
    assert(!b.touches(0, 4 * 4096));
    mem[4096 + 5] = 1;               // (before the look: not the game's change at a frame's end)
    b.begin(at);
    mem[4096 + 130] = 1, mem[3 * 4096] = 1;   // (block 2 of page 1; a page nobody learned)
    b.end(at);
    assert(b.touches(4096 + 128, 64) && b.touches(4096, 4096) && b.touches(0, 4 * 4096));
    assert(!b.touches(4096, 128) && !b.touches(4096 + 192, 64) && !b.touches(2 * 4096, 2 * 4096) && !b.touches(4096 + 130, 0));
    b.begin(at);
    mem[2 * 4096 + 4095] = 1;
    b.end(at);
    b.begin(at), b.end(at);          // (nothing changed: what is known stays)
    assert(b.touches(2 * 4096 + 4095, 1) && b.touches(4096 + 191, 2) && !b.touches(2 * 4096, 4032));
    b.pages({1, 2, 3});              // (another page learned: the ones before keep theirs)
    assert(b.touches(4096 + 128, 1));
    for (int i = 0; i < 6; i++) b.left(4096 + 128, 16);
    for (int i = 0; i < 4; i++) b.left(4096 + 256, 64);
    std::vector<std::string> said;
    static std::vector<std::string>* out; out = &said;
    b.report(2.0, [](const char* l) { out->push_back(l); });
    for (auto& l : said) puts(l.c_str());
    assert(said.size() == 3);
    assert(said[0].find("3 looks") != std::string::npos && said[0].find("2 blocks") != std::string::npos);
    assert(said[0].find("3.0 a frame on bytes the game changes, 2.0 beside them") != std::string::npos);
    assert(said[1].find("0x1080 +0x10: 3.0 a frame, on them") != std::string::npos);
    assert(said[2].find("0x1100 +0x40: 2.0 a frame, beside them") != std::string::npos);
    said.clear(), b.report(2.0, [](const char* l) { out->push_back(l); });
    assert(said.empty());
    puts("ok");
}
'''


class CoBytes(unittest.TestCase):
    def test_what_the_game_changes(self):
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / 't.cpp', Path(d) / 't'
            src.write_text(PROGRAM)
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-O1', '-I', str(VK), str(src), '-o', str(exe)], check=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout
            self.assertTrue(out.endswith('ok\n'), out)

    def test_where_it_is_asked(self):
        replay, memory = (VK / 'vk_replay.cpp').read_text(), (VK / 'vk_memory.cpp').read_text()
        wait = replay[replay.index('\nint wait(uint64_t f, uint64_t timeout_ns) {'):]
        # only after a wait that owes nothing: the GPU is idle then, and what changes until the signal is the game's
        self.assertIn('if (r && memory_co_bytes_on() && timeout_ns >= decltype(co_loop)::kFrameWait && !co_loop.owed() && co_env.main_thread() && co_env.frame_fence(f)) memory_co_bytes_begin();',
                      wait[:wait.index('\n}\n')])
        signal = replay[replay.index('\nvoid event_signal_queued(uint64_t gpu, uint32_t value) {'):]
        self.assertIn('if (memory_co_bytes_on()) memory_co_bytes_end();', signal[:signal.index('\n}\n')][:400])
        self.assertIn('if (memory_co_bytes_on() && memory_gpu_written(guest, size)) co_bytes.left(guest, size);', memory)
        self.assertIn('env_on("RX_VK_CO_BYTES")', memory)   # off unless asked for
        self.assertIn("'test_co_bytes.py'", (ROOT / 'tests/run_regressions.py').read_text())


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])
