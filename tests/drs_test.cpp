// RX_VK_DRS's rules (gpu/vk/drs.h) against a GPU whose time goes with the pixels. tests/test_drs.py builds it
#include "drs.h"

#include <cstdio>
#include <cstdlib>

using namespace mkwvk::drs;

#define CHECK(x) do { if (!(x)) { std::printf("%d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

struct Game {   // (a scene: the GPU's time at the full size, the CPU's a frame, a display of 60)
    float gpu_full, cpu;
    bool apart;
    float gpu_at(int k) const { return projected_ms(gpu_full, 12, k); }
    float fps_at(int k) const { return 1000.0f / std::max({apart ? std::max(gpu_at(k), cpu) : gpu_at(k) + cpu, 1000.0f / 60}); }
};
struct Run { int steps = 0, least = 99, last = 0; };
static Run play(Controller& c, const Game& g, int windows, int ceiling, int floor) {
    Run r;
    int at = c.now ? c.now : ceiling;
    for (int i = 0; i < windows; i++) {
        Sample s;
        s.gpu_ms = g.gpu_at(at), s.fps = g.fps_at(at), s.draws = 900, s.ceiling = ceiling, s.floor = floor, s.active = true, s.apart = g.apart;
        const int k = c.update(s);
        CHECK(k >= floor && k <= ceiling);
        r.steps += k != at, at = k, r.least = std::min(r.least, k);
    }
    r.last = at;
    return r;
}

int main() {
    CHECK(floor_of(12, 1080, 0) == 9 && floor_of(8, 1080, 0) == 6 && floor_of(12, 1440, 0) == 8 && floor_of(12, 2160, 0) == 6 && floor_of(4, 1080, 0) == 4);
    CHECK(floor_of(12, 1080, 50) == 6 && floor_of(12, 1080, 95) == 12 && floor_of(12, 1080, 33) == 4 && floor_of(8, 1080, 75) == 9);
    for (int k = 1; k <= 12; k++) for (int lines : {720, 1080, 1440, 2160}) CHECK(floor_of(k, lines, 0) >= 4 && (k < 4 || floor_of(k, lines, 0) <= k));

    {   // light: never touched
        Controller c;
        const Run r = play(c, {10, 5, true}, 400, 12, 9);
        CHECK(r.steps == 0 && r.last == 12);
    }
    {   // the GPU too slow: down in a few windows, no further than needed, and it stands there
        Controller c;
        const Game heavy{20, 8, true};
        const Run r = play(c, heavy, 12, 12, 9);
        CHECK(r.last < 12 && heavy.gpu_at(r.last) <= 16.8f);
        const Run on = play(c, heavy, 600, 12, 9);
        CHECK(on.steps <= 2);
        // the scene gets light again: back to the row, one step at a time
        const Run back = play(c, {9, 8, true}, 300, 12, 9);
        CHECK(back.last == 12);
    }
    {   // hopeless: the floor, and not below
        Controller c;
        const Run r = play(c, {60, 8, true}, 60, 12, 9);
        CHECK(r.last == 9 && r.least == 9);
    }
    {   // the CPU holds the frame rate: a GPU with time to spare keeps its size, however slow the frames
        Controller c;
        CHECK(play(c, {15.8f, 25, true}, 200, 12, 9).steps == 0);
        CHECK(play(c, {8, 25, false}, 200, 12, 9).steps == 0);
    }
    {   // a scene on the edge: the step up that goes wrong comes later each time, no seesaw
        Controller c;
        int steps = 0;
        for (int round = 0; round < 40; round++) {   // (heavy at the row's size, light just below: a GPU time that does not go with the pixels)
            for (int i = 0; i < 20; i++) {
                Sample s;
                const int at = c.now ? c.now : 12;
                s.gpu_ms = at == 12 ? 19.0f : 9.5f, s.fps = at == 12 ? 52.0f : 60.0f, s.draws = 900, s.ceiling = 12, s.floor = 9, s.active = true;
                steps += c.update(s) != at;
            }
        }
        CHECK(steps >= 2 && steps < 60);   // (800 windows; without the wait each round trip is 11)
    }
    {   // a menu or a movie in between: nothing decided from it. The row changed: from there again. Off: the row's own
        Controller c;
        play(c, {17, 8, true}, 12, 12, 9);
        const int was = c.now;
        CHECK(was == 11);
        Sample s;
        s.gpu_ms = 40, s.fps = 20, s.draws = 20, s.ceiling = 12, s.floor = 9, s.active = true;
        for (int i = 0; i < 50; i++) CHECK(c.update(s) == was);
        s.ceiling = 8, s.floor = 6;
        CHECK(c.update(s) == 8);
        s.ceiling = 0, s.floor = 4;
        CHECK(c.update(s) == 0 && c.now == 0);
        s.ceiling = 12, s.floor = 9, s.active = false;
        CHECK(c.update(s) == 0);
    }
    {   // Adaptive 4K starts at 1080p, even with frame generation targeting 40 drawn frames.
        Controller c;
        c.now = 6, c.last_ceiling = 8;
        Sample s;
        s.draws = 2000, s.active = s.apart = true, s.floor = 4, s.ceiling = 8, s.target_fps = 40;
        s.fps = 32, s.gpu_ms = 24;
        for (int i = 0; i < 12; ++i) CHECK(c.update(s) == 6);
        s.fps = 25, s.gpu_ms = 40;
        for (int i = 0; i < 12; ++i) CHECK(c.update(s) >= 4);
        CHECK(c.now == 4);
        s.fps = 40, s.gpu_ms = 8;
        for (int i = 0; i < 50; ++i) CHECK(c.update(s) <= 8);
        CHECK(c.now == 8);
    }
}
