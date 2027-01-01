"""RX_VK_RUNS: draws in a row the short way (gpu/vk/draw_run_rules.h, gpu/vk/vk_draw_runs.h), its check against the whole way, and RX_VK_RUNS_TRIAL,
which measures it on the console: on and off in turns, in one place."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / 'gpu/vk'

PROGRAM = r'''
#include "draw_run_rules.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>
using namespace mkwvk::draw_runs;
static std::vector<std::string> said;
static void say(const char* l) { said.push_back(l); puts(l); }
static double noise(uint32_t& r) { r ^= r << 13, r ^= r >> 17, r ^= r << 5; return (double)(r % 2001) / 1000.0 - 1.0; }   // (-1 to 1)

/// Frames of `whole` ms the whole way and `gain` less the short way, slower by `drift` ms a frame, each off by up to `rough`
static Trial play(int frames, double whole, double gain, double drift, double rough, int moves_at = -1) {
    Trial t;
    uint32_t r = 12345;
    bool on = t.on(), was = on;
    int since = 99;
    for (int i = 0; i < frames; i++) {
        double ms = whole - (on ? gain : 0) + drift * i + rough * noise(r);
        if (since < 3) ms += 9;                       // (the first frames after a turn are not to count)
        const int64_t draws = moves_at >= 0 && i >= moves_at ? 3700 : 4000;
        t.frame((int64_t)(ms * 1e6), (int64_t)((ms + 2) * 1e6), draws, on ? draws / 2 : 0);
        was = on, on = t.on(), since = on == was ? since + 1 : 0;
    }
    return t;
}
int main() {
    {   // the turns: on, off, off, on: a slow drift falls out of the difference
        Trial t;
        std::string turns;
        for (int g = 0; g < 8; g++) {
            turns += t.on() ? '1' : '0';
            for (uint32_t i = 0; i < Trial::kTurn; i++) t.frame(1, 1, 100, 0);
        }
        puts(turns.c_str());
        assert(turns == "10011001");
    }
    {   // RX_VK_RUNS_TIME: one draw in 16 is timed, by section; one that goes the whole way after all is left out
        Laps<3> l;
        l.wanted = true;
        int timed = 0;
        for (int i = 0; i < 64; i++) {
            const uint64_t t = 1000 * (uint64_t)i;
            if (!l.begin(t)) continue;
            timed++;
            l.lap(0, t + 10), l.lap(2, t + 40);       // (section 1 not come by)
            if (timed != 2) l.end();
        }
        assert(timed == 4 && l.n == 3 && l.ticks[0] == 30 && l.ticks[1] == 0 && l.ticks[2] == 90);
        l.wanted = false;
        for (int i = 0; i < 64; i++) assert(!l.begin(1));
        l.lap(0, 99), l.end();                        // (not timed: nothing added)
        assert(l.n == 3 && l.ticks[0] == 30);
        Laps<3> other;                                // (a draw of another kind than its beginning told: counted there)
        l.wanted = true;
        while (!l.begin(0)) {}
        l.lap(1, 7), l.end(&other);
        assert(l.n == 3 && l.ticks[1] == 0 && other.n == 1 && other.ticks[1] == 7 && !l.on);
    }
    {   // a gain of 6 ms is found through a drift ten times the noise of one turn
        Trial t = play(4 * (int)Trial::kTurn * 6, 24, 6, 0.004, 1.5);
        const Trial::Result r = t.result();
        assert(r.groups == 6 && std::fabs(r.less_ms - 6) < 0.3 && r.sure);
        t.report(say);
        assert(said.size() == 1 && said[0].find("sure") != std::string::npos && said[0].find("not sure") == std::string::npos);
        assert(said[0].find("2000 of 4000 draws") != std::string::npos);
        said.clear(), t.report(say);
        assert(said.empty());                         // (nothing new: nothing said)
    }
    {   // none is not called one
        Trial t = play(4 * (int)Trial::kTurn * 6, 24, 0, 0.004, 1.5);
        assert(!t.result().sure && std::fabs(t.result().less_ms) < 0.3);
        t.report(say);
        assert(said.size() == 1 && said[0].find("not sure") != std::string::npos);
        said.clear();
    }
    {   // two groups are too few to be sure of anything
        assert(!play(4 * (int)Trial::kTurn * 2, 24, 6, 0, 0.1).result().sure);
    }
    {   // the player takes a step: that group says nothing
        Trial t = play(4 * (int)Trial::kTurn * 5, 24, 6, 0, 0.5, 4 * (int)Trial::kTurn * 2 + (int)Trial::kTurn + 20);
        assert(t.result().groups == 4 && t.result().left_out == 1 && std::fabs(t.result().less_ms - 6) < 0.3);
    }
    {   // another place (a load, the title screen left): it starts over there, and says so only of the place it is in
        Trial t = play(4 * (int)Trial::kTurn * 5, 9, 1, 0, 0.1);
        for (int i = 0; i < 4 * (int)Trial::kTurn * 5; i++) t.frame((int64_t)((t.on() ? 18 : 24) * 1e6), 30000000, 9000, t.on() ? 5000 : 0);
        assert(t.result().groups == 5 && std::fabs(t.result().less_ms - 6) < 0.01 && std::fabs(t.result().draws - 9000) < 1);
    }
    {   // RX_VK_RUNS_TRIAL=2: two parts and both together, each four groups long, around and around; each measured by itself
        Trials<3> t;
        const double gain[3] = {2, 0, 2.5};
        std::string turns;
        uint32_t r = 99;
        for (int i = 0; i < (int)Trial::kTurn * 4 * 4 * 3 * 2; i++) {
            if (i % Trial::kTurn == 0) turns += (char)((t.on() ? 'A' : 'a') + t.part());
            const double ms = 20 - (t.on() ? gain[t.part()] : 0) + 0.3 * noise(r);
            t.frame((int64_t)(ms * 1e6), (int64_t)((ms + 2) * 1e6), 4000, 100);
        }
        puts(turns.c_str());
        const std::string a = "AaaA", b = "BbbB", c = "CccC";
        assert(turns == a + a + a + a + b + b + b + b + c + c + c + c + a + a + a + a + b + b + b + b + c + c + c + c);
        for (int k = 0; k < 3; k++) assert(t.result(k).groups == 8 && std::fabs(t.result(k).less_ms - gain[k]) < 0.1);
        assert(t.result(0).sure && !t.result(1).sure && t.result(2).sure);
        static const char* const names[3] = {"first", "second", "both"};
        said.clear(), t.report(names, say);
        assert(said.size() == 3 && said[1].find("second on and off in turns") != std::string::npos && said[1].find("not sure") != std::string::npos);
    }
    {   // scenery that stands in place: the matrix that turns, scales and moves nothing, by value (-0 is 0, not a number is nothing)
        float m[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
        assert(in_place(m));
        m[3] = -0.0f;
        assert(in_place(m));
        for (int i = 0; i < 12; i++) {
            float was = m[i];
            m[i] += 1e-6f; assert(!in_place(m));
            m[i] = std::nanf(""); assert(!in_place(m));
            m[i] = was;
        }
        assert(in_place(m));
    }
    {   // a program whose draws begin runs by themselves: looked at always while it pays, one time in 16 when it does not, and back again
        Starts s;
        for (int i = 0; i < 5000; i++) { assert(s.look()); s.made++; }
        Starts never;
        int looks = 0;
        for (int i = 0; i < 1616; i++) looks += never.look();
        assert(looks == 16 + 100);
        for (int i = 0; i < 16 * 200; i++) if (never.look()) never.made++;
        looks = 0;
        for (int i = 0; i < 100; i++) if (never.look()) never.made++, looks++;
        assert(looks == 100);
        Starts half;                                  // (every other one comes to something: worth it)
        looks = 0;
        for (int i = 0; i < 1000; i++) if (half.look()) looks++, half.made += i & 1;
        assert(looks == 1000);
    }
    {   // the check: the first draws of a kind and of a program all, then one in 64, in 256, in 1,024; the third difference ends it
        Proof p;
        for (int i = 0; i < 2000; i++) assert(p.ask(1000)), assert(!p.checked(true));
        assert(p.ask(15));
        int asked = 0;
        for (int i = 0; i < 6400; i++) asked += p.ask(16);
        assert(asked == 100);
        for (int i = 0; i < 18000; i++) p.checked(true);
        asked = 0;
        for (int i = 0; i < 25600; i++) asked += p.ask(16);
        assert(asked == 100);
        assert(!p.broken && !p.checked(false) && !p.checked(false) && !p.broken);
        assert(p.checked(false) && p.broken && p.equal == 20000 && p.compared == 20003);
    }
    {   // whether a run is begun: from the second in a row; from the first for a program whose runs are long; seldom where they are short
        Kept k;
        assert(!k.begin(false) && k.begin(true));
        k = {}, k.begun = 8, k.drawn = 16;
        assert(k.begin(false));
        k = {}, k.begun = 64, k.drawn = 31;
        int n = 0;
        for (int i = 0; i < 160; i++) n += k.begin(true);
        assert(n == 10);
        k = {}, k.never = true;
        assert(!k.begin(true));
    }
    {   // which buffers are read from a copy: the whole way takes the variant that searches the bound buffers only while one of them is
        Copied c;
        assert(!c.any());
        c.begun();                                    // (the whole way has just taken it: it stands until a draw looks for itself)
        assert(c.any());
        c.look(), assert(!c.any());
        c.set(3, true), c.set(59, true), assert(c.any());
        c.set(3, false), assert(c.any());
        c.look(), assert(c.any());                    // (a buffer that is as it was is not looked at again: its answer stands)
        c.set(59, false), assert(!c.any());
    }
    {   // a draw the whole way: its time is known when it was one of those timed, and nothing otherwise
        Laps<2> l;
        assert(l.took() == 0);
        l.wanted = true;
        while (!l.begin(100)) assert(l.took() == 0);
        l.lap(0, 130), l.lap(1, 137);
        assert(l.took() == 37);
        l.end();
        assert(l.took() == 0);
    }
    puts("ok");
}
'''


def cut(text, start, end='\n}\n'):
    at = text.index(start)
    return text[at:text.index(end, at) + len(end)]


class DrawRuns(unittest.TestCase):
    def test_rules_and_trial(self):
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / 't.cpp', Path(d) / 't'
            src.write_text(PROGRAM)
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-O1', '-I', str(VK), str(src), '-o', str(exe)], check=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertTrue(out.stdout.rstrip().endswith('ok'))

    def test_where_it_is_asked(self):
        draw = (VK / 'vk_draw.cpp').read_text()
        runs = (VK / 'vk_draw_runs.h').read_text()
        body = cut(draw, 'void draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {')
        # before anything of the whole way is done, and inside the census, so that both ways are timed alike
        self.assertLess(body.index('census(g_census'), body.index('draw_run_next(cmd, s, d, draw_run, run_check)'))
        self.assertLess(body.index('draw_run_next('), body.index('stats_tick();'))
        self.assertIn('census.kind(draw_census::kShort)', body)
        # begun only by a draw that went the whole way with its own program, not a stand-in, and read none of its targets
        self.assertRegex(body, r'if \(!own\.ours && !d\.mesh && !d\.indirect && \(!search_twin \|\| run_search_on\(\)\) && !samples && !p\.fallback\) \{\s+if \(prepared\) run_search_note\(original, p\);\s+draw_run_begin\(')
        # and not by one of Link's arms at the player's hands, whose matrices and triangles are its own; nor does such a draw follow in a row
        self.assertRegex(body, r'!own\.ours && \(draw_run\.on \|\| runs_mode\(\) >= 5\)')
        self.assertLess(body.index('if (own.ours || own.gone) run_of_thread().on = false;'), body.index('draw_run_next('))
        # the scene's camera is noted by one function, for both ways
        self.assertEqual(draw.count('temporal_note_scene_draw(at.color[0]'), 1)
        self.assertIn('note_scene_camera(s, at);', body)
        self.assertIn('note_scene_camera(s, r.at)', runs)
        # off unless asked for; the page table is asked, never changed, from the short way
        self.assertIn('getenv("RX_VK_RUNS")', runs)
        self.assertIn('memory_table_stands(', runs)
        self.assertNotIn('memory_table_apply(', runs)
        self.assertIn('Shader::Backend::SPIRV::graphics_table_loads == 2', runs)
        # another vertex format or another texture may ask for another program: the picker itself is asked
        self.assertIn('program_for(s, ProgramKind::Graphics, r.types) != r.base', runs)
        replay = (VK / 'vk_replay.cpp').read_text()
        self.assertIn('draw_runs_frame(', cut(replay, 'void log_frame_stats() {'))

    def test_a_program_of_more_than_the_driver_pushes(self):
        """RADV pushes 32 descriptors at most. At the user's save 340 of 3,990 draws a frame are of programs of 33 to 87: they went the whole way, uncounted."""
        draw = (VK / 'vk_draw.cpp').read_text()
        runs = (VK / 'vk_draw_runs.h').read_text()
        begin = cut(runs, 'void draw_run_begin(')
        self.assertNotIn('!p.push ||', begin)
        self.assertRegex(begin, r'if \(!at\.depth \|\| d\.prim == NVN_DRAW_PRIMITIVE_QUADS\) return void\(run_no\(')   # (none goes uncounted)
        # what a set was written with is noted as what was pushed is, so that both ways compare and go on from it
        bind = cut(draw, 'bool bind_descriptors(')
        self.assertIn('descriptor_set_take(p)', bind)
        self.assertIn('ps.cmd = cmd, ps.layout = p.layout, ps.n = SIZE_MAX, ps.packed_n = t->bytes;', bind)
        # a set is taken from the recording's pools in one place
        self.assertEqual(len(re.findall(r'vkAllocateDescriptorSets\(', cut(draw, 'VkDescriptorSet descriptor_set_take('))), 3)
        self.assertNotIn('vkAllocateDescriptorSets', bind)
        self.assertIn('descriptor_set_take(', runs)
        most = int(re.search(r'kPackedMost = (\d+)', draw).group(1))
        self.assertGreaterEqual(most, 24 * (4 + 7 + 2 + 10 + 64))

    def test_targets_and_textures_that_name_nothing(self):
        """At the user's save, a frame, 80 draws began no run because their targets were not looked up yet, and 83 because of a texture: a handle that names
        none, for which the whole way binds a stand-in it does not keep."""
        runs = (VK / 'vk_draw_runs.h').read_text()
        start = cut(runs, 'bool draw_run_start(')
        self.assertIn('targets(s)', start)   # (the whole way's own: kept for it if the draw goes that way after all)
        self.assertLess(start.index('return no(kStartKind)'), start.index('targets(s)'))
        # only a stand-in for no texture at all is taken from what the whole way bound, and only while no texture came, went or changed its sampler
        nothing = cut(runs, 'bool run_names_nothing(')
        self.assertIn('dummies.depth_view', nothing)
        self.assertIn('dummies.view', nothing)
        everything = cut(runs, 'bool run_textures_all(')
        self.assertIn('was->registered == r.registered && was->destroyed == r.destroyed && was->samplers == r.samplers', everything)
        self.assertEqual(everything.count('run_names_nothing('), 1)
        # such a draw begins a run too, which another handle ends
        begin = cut(runs, 'void draw_run_begin(')
        self.assertIn('run_names_nothing(', begin)
        self.assertRegex(runs, r"if \(!handle \|\| b\.stands != RunBuf::kAny\) return -1;")

    def test_why_a_program_has_no_short_way(self):
        runs = (VK / 'vk_draw_runs.h').read_text()
        make = cut(runs, 'const RunShape* run_shape_make(')
        self.assertNotRegex(make, r'\) return nullptr;')   # (each says why)
        self.assertIn('no short way for program', runs)
        self.assertEqual(runs.count('= run_shape_make(p, why)'), 1)

    def test_the_time_of_the_whole_way(self):
        """RX_VK_RUNS_TIME=1: 580 draws a frame that still go the whole way take 13 us each, seven times a short one: where that goes."""
        draw = (VK / 'vk_draw.cpp').read_text()
        body = cut(draw, 'void draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {')
        laps = re.findall(r'whole_lap\((kWhole\w+)\)', body)
        names = re.search(r'enum WholeLap \{ ([^}]*), kWholeLaps \};', (VK / 'vk_draw_runs.h').read_text()).group(1).split(', ')
        self.assertEqual(laps, names)   # (each once, in the order a draw goes)
        self.assertLess(body.index('whole_laps_begin('), body.index('draw_run_next('))
        self.assertIn('whole_laps.end(', body)

    def test_a_run_begun_by_its_first_draw(self):
        """RX_VK_RUNS=5: 330 of 3,990 draws a frame are a program's first in a pass, 56 come back to one: each went the whole way, for 8 us."""
        draw = (VK / 'vk_draw.cpp').read_text()
        runs = (VK / 'vk_draw_runs.h').read_text()
        body = cut(draw, 'void draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {')
        # after a run that does not go on, unless that one is being compared
        self.assertRegex(body, r'\(!run_check\.armed && draw_run_start\(cmd, s, d, draw_run, run_check\)\)')
        self.assertLess(body.index('draw_run_start('), body.index('stats_tick();'))
        start = cut(runs, 'bool draw_run_start(')
        # what the whole way asks of every draw before it is drawn, in its order
        order = ['targets(s)', 'cubemap_face_skipped(at)', 'program_for(s, ProgramKind::Graphics, types)', 'target_write_mask(p, s, i)', 'graphics_pipeline(p, s, at, topo, types)',
                 'run_textures_all(', 'run_buffers(', 'memory_table_stands(', 'run_index(d)', 'run_check_arm(', 'note_scene_camera(s, at)', 'begin_pass(cmd, at)', 'ps.written |= writes',
                 'cb.stores = writes_memory(p)', 'ps.stores |= cb.stores', 'push_constants(cmd, p, &at)', 'dynamic_state(cmd, s, at, topo, false, p)', 'run_vertices(s, r, cb.vb, lo, hi)', 'skin_check(s, p, d, at)',
                 'OccGuard occ(cmd, d)', 'st_draws++, ps.draws++']
        places = [start.index(o) for o in order]
        self.assertEqual(places, sorted(places))
        # a draw that reads one of its targets, or draws to one an earlier draw of the pass read, may need a pass of its own
        self.assertIn('ps.sampled_targets', start)
        everything = cut(runs, 'bool run_textures_all(')
        self.assertIn('gpu_written', everything)
        self.assertIn('at.depth == t', everything)
        # nothing of the command buffer is touched before the last question that can send it the whole way
        for touched in ('vkCmd', 'begin_pass(', 'pd.cmd = cmd', 'cb.pipeline = '):
            self.assertLess(start.index('run_check_arm('), start.index(touched))
        # compared as the others are, and with what only a first draw changes
        self.assertIn('kRunStart', runs)
        self.assertIn('what = "what it writes"', cut(runs, 'void RunCheck::compare('))

    def test_the_variant_that_searches_the_bound_buffers(self):
        """RX_VK_RUNS=6: a program that reads the page table has a variant that searches what is bound, taken while the game writes one of its buffers, which is
        then read from a copy. Its descriptors were built twice, and no run was ever begun with it."""
        draw = (VK / 'vk_draw.cpp').read_text()
        runs = (VK / 'vk_draw_runs.h').read_text()
        # the whole way's own choice: a buffer to be read from a copy
        self.assertIn("if (dw().co_table", cut(draw, 'const Program* global_table_program(VkCommandBuffer cmd'))
        storage = cut(runs, 'bool run_storage(')
        self.assertRegex(storage, r'if \(b\.table && !copied\) return false;')
        self.assertIn('copied->set(', storage)
        # with none of them from a copy the whole way takes the program itself, and so does the short one
        for where in ('int run_bindings(', 'bool draw_run_start('):
            self.assertRegex(cut(runs, where), r'shape->search && !r\.copied\.any\(\)|shape\.search && !r\.copied\.any\(\)')
        # the table must still be as it is: such a program follows it where the search finds nothing. What is bound is not asked of it
        self.assertRegex(cut(runs, 'int run_buffers('), r'if \(b\.table && b\.addr && !r\.shape->search\) table\[table_n\+\+\]')
        # which variant is not the picker's to say
        self.assertIn('r.base->answers', runs)
        self.assertNotIn('r.p->answers', runs)
        # proven by itself
        self.assertIn('kRunSearch', cut(runs, 'bool draw_run_start('))

    def test_which_programs_go_the_whole_way(self):
        """RX_VK_RUNS_TIME=1: which programs still do, how often, for how long and why."""
        draw = (VK / 'vk_draw.cpp').read_text()
        runs = (VK / 'vk_draw_runs.h').read_text()
        body = cut(draw, 'void draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {')
        self.assertLess(body.index('run_whole_note(p)'), body.index('whole_laps.end('))
        self.assertIn('run_whole_report(', runs)

    def test_the_table_is_only_asked(self):
        memory = (VK / 'vk_memory.cpp').read_text()
        stands = cut(memory, 'bool memory_table_stands(')
        for never in ('end_pass', 'vkCmd', '->flush('):
            self.assertNotIn(never, stands)
        self.assertIn('!ordered_pages->has_updates()', stands)
        # one way of finding a binding in the table for both
        self.assertEqual(len(re.findall(r'ordered_pages->cover\(', memory)), 1)

    def test_in_the_suite(self):
        self.assertIn("'test_draw_runs.py'", (ROOT / 'tests/run_regressions.py').read_text())


if __name__ == '__main__':
    unittest.main()
