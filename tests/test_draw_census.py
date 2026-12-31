"""RX_VK_DRAW_CENSUS: the recording thread's own time by program and kind of draw (gpu/vk/draw_census.h), and where vk_draw.cpp asks it."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / 'gpu/vk'

PROGRAM = r'''
#include "draw_census.h"
#include <cassert>
#include <cstring>
#include <string>
#include <thread>
#include <vector>
namespace dc = mkwvk::draw_census;
static thread_local int64_t now = 0;
static int64_t reads = 0;
static int64_t clock_ns() { reads++; return now; }
static std::vector<std::string> lines;
static void take(const char* l) { lines.push_back(l); }
static bool has(const char* s) { for (auto& l : lines) if (l.find(s) != std::string::npos) return true; return false; }
int main() {
    {   // off: no clock read, nothing kept, nothing said
        dc::Scope a(false, dc::kPlain, clock_ns);
        a.program(1, 1600, 900, true);
    }
    dc::report(1.0, take);
    assert(reads == 0 && lines.empty());
    {   // a draw that ends a batch: the batch and the draws in it keep their own time, the outer draw only the rest
        dc::Scope outer(true, dc::kPlain, clock_ns);
        outer.program(0xaa, 1600, 900, true);
        now += 1000000;
        {
            dc::Scope batch(true, dc::kBatch, clock_ns);
            now += 2000000;
            dc::Scope in(true, dc::kMesh, clock_ns);
            in.program(0xbb, 1600, 900, false), in.kind(dc::kBatched);
            now += 4000000;
        }
        now += 500000;
    }
    {   // the same program again: one row, and its slowest draw
        dc::Scope again(true, dc::kPlain, clock_ns);
        again.program(0xaa, 1600, 900, true);
        now += 100000;
    }
    std::thread([] {   // another recording thread: its own nesting, the same table
        dc::Scope other(true, dc::kPlain, clock_ns);
        other.program(0xaa, 1600, 900, true);
        now += 400000;
    }).join();
    dc::report(2.0, take);
    for (auto& l : lines) puts(l.c_str());
    // 8.0 ms in all over 2 frames: plain 1.5 + 0.1 + 0.4, batch 2.0, batched 4.0
    assert(lines[0].find("4.00 ms a frame") != std::string::npos);
    assert(has("plain 1.5 draws 1.00 ms") && has("batches' compute 0.5 draws 1.00 ms") && has("mesh in a batch 0.5 draws 2.00 ms"));
    assert(lines[1].find("00000000000000bb") != std::string::npos && lines[1].find("no colour") != std::string::npos);   // (the dearest first)
    assert(has("00000000000000aa plain 1600x900: 1.5 a frame, 1.00 ms (666.7 us each, the slowest 1500 us)"));
    lines.clear();
    dc::report(2.0, take);   // (a report starts the next one)
    assert(lines.empty());
    for (uint64_t k = 1; k <= 5000; k++) {   // more programs than rows: none lost, the rest in one row
        dc::Scope s(true, dc::kPlain, clock_ns);
        s.program(k, 1, 1, true);
        now += 1000000;
    }
    dc::report(1.0, take);
    assert(lines[0].find("5000.00 ms a frame") != std::string::npos && has("other programs"));
    assert(lines.size() <= 1 + dc::kShown);
    lines.clear();
    for (int i = 0; i < 4; i++) {   // what follows one like it, by whether a short way could bind it
        dc::Scope s(true, dc::kPlain, clock_ns);
        s.run(i < 3 ? dc::kFree : dc::kPageTable, i < 1 ? dc::kOther : i < 3 ? dc::kSame : dc::kTextures);
        now += 1000000 * (i + 1);
    }
    dc::report(2.0, take);
    for (auto& l : lines) puts(l.c_str());
    assert(has("draws in a row, of programs with buffers and textures alone: another program or pass 0.5 (0.50 ms), another state 0.0 (0.00 ms), other textures 0.0 (0.00 ms), all the same 1.0 (2.50 ms)"));
    assert(has("of programs that use the page table: another program or pass 0.0 (0.00 ms), another state 0.0 (0.00 ms), other textures 0.5 (2.00 ms), all the same 0.0 (0.00 ms)"));
    assert(!has("of programs that follow pointers"));
    puts("ok");
}
'''


class DrawCensus(unittest.TestCase):
    def test_own_time_by_program_and_kind(self):
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / 't.cpp', Path(d) / 't'
            src.write_text(PROGRAM)
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-O1', '-pthread', '-I', str(VK), str(src), '-o', str(exe)], check=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout
            self.assertTrue(out.endswith('ok\n'), out)

    def test_the_renderer_asks_it(self):
        src = (VK / 'vk_draw.cpp').read_text()
        draw = src[src.index('\nvoid draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {'):]
        draw = draw[:draw.index('\n}\n')]
        self.assertIn('draw_census::Scope census(g_census, d.mesh ? draw_census::kMesh : draw_census::kPlain, prof_now);', draw)
        self.assertIn('census.program(cp->key, at.width, at.height, (s.chmask.mask & ((1ull << (4 * at.n)) - 1)) != 0);', draw)
        self.assertIn('census.run(census_class(*cp), census_like(s));', draw)
        for kind in ('kWaits', 'kBatched', 'kAlone'):
            self.assertIn(f'census.kind(draw_census::{kind})', draw)
        flush = src[src.index('\nvoid fallback_batch_flush(VkCommandBuffer cmd) {'):]
        self.assertIn('draw_census::Scope census(g_census, draw_census::kBatch, prof_now);', flush[:flush.index('\n}\n')])
        dispatch = src[src.index('\nvoid dispatch(VkCommandBuffer cmd, NvnState& s, uint32_t x'):]
        self.assertIn('draw_census::Scope census(g_census, draw_census::kDispatch, prof_now);', dispatch[:dispatch.index('\n}\n')])
        # off unless asked for, and read where RX_VK_PROF_FINE is: after the console's settings file
        self.assertIn('bool g_census = false;', src)
        self.assertIn('g_census = env_on("RX_VK_DRAW_CENSUS")', src)
        self.assertIn('fine_report(frames), draw_census::report(frames, [](const char* line) { logf("%s", line); });', src)
        self.assertIn("'test_draw_census.py'", (ROOT / 'tests/run_regressions.py').read_text())


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])
