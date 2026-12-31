"""RX_VK_MOTION_THREAD: what the upscaler's motion needs of each object, noted on a thread of its own, and scenery that stands still left out of it
(gpu/vk/motion_notes.h, vk_draw.cpp). At the user's save the renderer asked 2,807 objects a frame whether they move, and none did: 1.6 ms."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / 'gpu/vk'

PROGRAM = r'''
#include "motion_notes.h"
#include "dlss_actor.h"
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <thread>
#include <vector>
using namespace mkwvk;
using motion_notes::Queue;
using motion_notes::Still;

static std::vector<int> done_in_order;
static void work(const int& i, bool) { done_in_order.push_back(i); }

struct Object { int id; uint64_t model; float pose[15]; bool seen = true; };
static void at(Object& o, float x) { std::memset(o.pose, 0, sizeof o.pose); o.pose[0] = o.pose[5] = o.pose[10] = 1, o.pose[12] = x; }
static std::vector<int> noted(Still& s, uint64_t frame, const std::vector<Object>& all) {
    std::vector<int> ids;
    for (const Object& o : all) if (o.seen && s.note(frame, o.model, o.pose)) ids.push_back(o.id);
    return ids;
}

/// vk_temporal.cpp's actor_motion, its part for rigid objects: which of this frame's are drawn with a motion of their own, and from which of the last one's
struct Upscaler {
    struct Rigid { int id; uint64_t model; float pose[15]; bool moving = false; };
    std::vector<Rigid> prev;
    std::map<int, int> frame(std::vector<Rigid> now) {
        std::map<int, int> drawn;
        std::vector<char> now_done(now.size()), used(prev.size());
        for (size_t i = 0; i < now.size(); i++)
            for (size_t j = 0; j < prev.size(); j++)
                if (!used[j] && prev[j].model == now[i].model && !std::memcmp(prev[j].pose, now[i].pose, sizeof now[i].pose)) { now_done[i] = used[j] = 1; break; }
        std::map<uint64_t, std::vector<size_t>> of_now, of_prev;
        for (size_t i = 0; i < now.size(); i++) if (!now_done[i]) of_now[now[i].model].push_back(i);
        for (size_t j = 0; j < prev.size(); j++) if (!used[j]) of_prev[prev[j].model].push_back(j);
        for (auto& [model, a] : of_now) {
            const auto& b = of_prev[model];
            if (b.empty()) continue;
            size_t copies = 0;
            for (const Rigid& r : now) copies += r.model == model;
            std::vector<dlss_actor::Placed> pa, pb;
            for (size_t i : a) pa.push_back({{now[i].pose[12], 0, 0}, (int)pa.size()});
            for (size_t j : b) pb.push_back({{prev[j].pose[12], 0, 0}, (int)pb.size()});
            const std::vector<int> pairs = dlss_actor::pair_by_place(pa, pb, 0.85f);
            for (size_t k = 0; k < pairs.size(); k++) {
                if (pairs[k] < 0) continue;
                Rigid& n = now[a[k]];
                const Rigid& p = prev[b[(size_t)pairs[k]]];
                n.moving = true;
                if (copies > 1 && !p.moving) continue;
                drawn[n.id] = p.id;
            }
        }
        prev = std::move(now);
        return drawn;
    }
};

int main() {
    {   // what one thread leaves is done in order, once each, whoever does it; finish() comes back when all of it is
        Queue<int, 64> q(work);
        std::atomic<bool> stop{false};
        std::thread helper([&] { while (!stop) if (!q.look()) std::this_thread::sleep_for(std::chrono::microseconds(50)); });
        int n = 0;
        for (int round = 0; round < 400; round++) {
            for (int i = 0; i < 1 + round % 200; i++) q.put(n++);
            q.finish();
            assert((int)done_in_order.size() == n);
        }
        stop = true, helper.join();
        for (int i = 0; i < n; i++) assert(done_in_order[(size_t)i] == i);
        const auto c = q.counts();
        assert(c.put == (uint64_t)n && c.taken_back <= c.put);
    }
    {   // with no helper at all nothing is lost: a full ring is emptied by the one that fills it
        done_in_order.clear();
        Queue<int, 8> q(work);
        for (int i = 0; i < 100; i++) q.put(i);
        q.finish();
        assert(done_in_order.size() == 100 && done_in_order[99] == 99 && q.counts().taken_back == 100 && q.counts().full > 0);
    }
    std::vector<Object> all;
    for (int i = 0; i < 8; i++) { all.push_back({i, (uint64_t)(i < 5 ? 100 + i : 200), {}}); at(all.back(), 10.0f * i); }   // (0 to 4 lone, 5 to 7 copies of one model)
    {   // the first frame says nothing of who stands still: all are noted. From the second on the first object alone (it empties a list left from before)
        Still s;
        assert(noted(s, 1, all).size() == 8);
        assert(noted(s, 2, all) == std::vector<int>({0}));
        assert(noted(s, 3, all) == std::vector<int>({0}));
        // one moves: noted in that very frame, for 16 more, and then no longer
        at(all[2], 20.5f);
        for (uint64_t f = 4; f <= 20; f++) assert(noted(s, f, all) == std::vector<int>({0, 2}));
        assert(noted(s, 21, all) == std::vector<int>({0}));
        // a copy among others: all copies of a frame or none, so from the next one on when some were passed by already
        at(all[6], 60.5f);
        assert(noted(s, 22, all) == std::vector<int>({0}));
        assert(noted(s, 23, all) == std::vector<int>({0, 5, 6, 7}));
        // the first copy: at once
        for (uint64_t f = 24; f < 60; f++) noted(s, f, all);
        at(all[5], 50.5f);
        assert(noted(s, 60, all) == std::vector<int>({0, 5, 6, 7}));
        // a frame not seen (a menu, the trial's turn without it): all again, once
        for (uint64_t f = 61; f < 100; f++) noted(s, f, all);
        assert(noted(s, 102, all).size() == 8);
        assert(noted(s, 103, all) == std::vector<int>({0}));
        // the first object's copies all go with it
        std::vector<Object> turned(all.rbegin(), all.rend());
        assert(noted(s, 104, turned) == std::vector<int>({7, 6, 5}));
        assert(s.counts.asked == s.counts.still + s.counts.noted && s.counts.still > 0);
    }
    {   // more objects than the tables hold: they are noted, not left out
        Still s;
        std::vector<Object> many;
        for (int i = 0; i < (int)Still::kTab; i++) { many.push_back({i, 1000 + (uint64_t)i, {}}); at(many.back(), (float)i); }
        for (uint64_t f = 1; f < 4; f++) assert(noted(s, f, many).size() == many.size());
        many.resize(3000);
        noted(s, 4, many);
        assert(noted(s, 5, many) == std::vector<int>({0}));
    }
    {   // a world that moves, stops and goes in and out of view, through the upscaler's own pairing: what is drawn with a motion of its own is the same as when
        // every object is noted, but for the start of a movement. Never a pair that is not there without it
        uint32_t r = 4711;
        const auto pick = [&](uint32_t n) { r ^= r << 13, r ^= r >> 17, r ^= r << 5; return r % n; };
        std::vector<Object> world;
        std::vector<int> still_for(160, 99), speed(160, 0);
        for (int i = 0; i < 160; i++) { world.push_back({i, (uint64_t)(i < 60 ? 1000 + i : 2000 + (i - 60) / 5), {}}); at(world.back(), 3.0f * i); }
        Still s;
        Upscaler every, some;
        std::map<uint64_t, uint64_t> moved_at;   // (model: when one of its copies last began to move or came into view)
        size_t drawn = 0, late = 0, asked = 0, passed = 0;
        for (uint64_t f = 1; f < 6000; f++) {
            for (Object& o : world) {
                if (!pick(speed[(size_t)o.id] ? 200 : 2000)) speed[(size_t)o.id] = speed[(size_t)o.id] ? 0 : 1 + (int)pick(3);
                const bool go = speed[(size_t)o.id] && (o.id % 3 || f % 2);   // (every third moves every other frame only)
                if (go) o.pose[12] += 0.1f * (float)speed[(size_t)o.id];
                if (!pick(300)) { o.seen = !o.seen; moved_at[o.model] = f; }
                if (go && still_for[(size_t)o.id] > 14) moved_at[o.model] = f;
                still_for[(size_t)o.id] = go ? 0 : still_for[(size_t)o.id] + 1;
            }
            std::vector<Upscaler::Rigid> a, b;
            for (const Object& o : world) {
                if (!o.seen) continue;
                Upscaler::Rigid g{o.id, o.model, {}};
                std::memcpy(g.pose, o.pose, sizeof g.pose);
                a.push_back(g), asked++;
                if (s.note(f, o.model, o.pose)) b.push_back(g), passed++;
            }
            const auto da = every.frame(a), db = some.frame(b);
            drawn += da.size();
            for (const auto& [id, from] : db) assert(da.count(id) && da.at(id) == from);
            for (const auto& [id, from] : da)
                if (!db.count(id)) late++, assert(moved_at.count(world[(size_t)id].model) && f - moved_at[world[(size_t)id].model] <= 3);
        }
        printf("%zu asked, %zu noted, %zu drawn with a motion of their own, %zu of them later than before\n", asked, passed, drawn, late);
        assert(passed < asked / 2 && drawn > 1000 && late * 10 < drawn);
    }
    puts("ok");
}
'''


def cut(text, start, end='\n}\n'):
    at = text.index(start)
    return text[at:text.index(end, at) + len(end)]


class MotionNotes(unittest.TestCase):
    def test_queue_and_still(self):
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / 't.cpp', Path(d) / 't'
            src.write_text(PROGRAM)
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-O1', '-pthread', '-I', str(VK), str(src), '-o', str(exe)], check=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertTrue(out.stdout.rstrip().endswith('ok'))

    def test_the_rules_it_goes_by(self):
        """What test_queue_and_still plays is what vk_temporal.cpp does: a change there has to be looked at here."""
        motion = (VK / 'vk_temporal.cpp').read_text()
        for rule in ('if (rp.model == rn.model && std::memcmp(rp.pose, rn.pose, 64) == 0) {', 'const bool multi = total_copies > 1;',
                     'if (multi && !rp.moving) continue;', 'dlss_actor::pair_by_place(c.now, c.then, rigid_reach)', 's.prev_rigids.swap(v);'):
            self.assertIn(rule, motion)

    def test_where_it_is_left_and_taken_back(self):
        draw = (VK / 'vk_draw.cpp').read_text()
        later = cut(draw, 'static bool motion_later(')
        # only while the replay reads the game's memory where it lies, and no update of the stream lies over what is to be read
        self.assertIn('memory_live_reads()', later)
        self.assertEqual(later.count('ub_none_over('), 2)
        # one that is noted in place comes after those left before it
        self.assertLess(later.index('->put('), later.rindex('->finish()'))
        # both notes go by it, and nothing else notes
        self.assertRegex(draw, r'if \(!motion_later\(k, true\)\) temporal_note_rigid_draw\(k\);')
        self.assertRegex(draw, r'if \(!motion_later\(k, false\)\) temporal_note_skinned_draw\(k\);')
        # all of it is done before the upscale reads it, before the game may write that memory again, and before the frame's number changes
        for at in [m.start() for m in re.finditer(r'temporal_upscale\(cmd, ', draw)]:
            self.assertIn('motion_notes_finish();', draw[at - 700:at])
        replay = (VK / 'vk_replay.cpp').read_text()
        submit = cut(replay, 'void submit_recording(Recording& r, bool signal_value = true, uint64_t signal_at = 0) {')
        self.assertLess(submit.index('motion_notes_finish();'), submit.index('draw_flush_recording('))
        frame = replay.index('texture_frame(completed());')
        self.assertIn('motion_notes_finish();', replay[frame - 300:frame])
        # taken back by the renderer: read as it was for the draw, not with what the stream has written since
        self.assertIn('UbNone', cut(draw, 'static void motion_note_work('))
        self.assertIn('ub_thread_off()', cut(draw, 'static void motion_thread_main('))

    def test_in_the_suite(self):
        self.assertIn("'test_motion_notes.py'", (ROOT / 'tests/run_regressions.py').read_text())


if __name__ == '__main__':
    unittest.main()
