"""Frame generation's decisions, run from the real source: whether the screen has room for made frames (gpu/vk/framegen_rules.h: none for a
game held to 60 on a 60 Hz screen), and that a reset of FSR 3.1's frame interpolation shows no made frame, by FSR or by the renderer's own
(fsr3fi_frame of gpu/vk/vk_framegen.cpp with a stand-in for the passes)."""
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]

FIELDS = r'''
#include <cstdio>
#include "framegen_rules.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
using namespace framegen_rules;
// Whether a present's in-between frames may be made from the depth and motion that were kept, or the game's own picture is shown
int main() {
    Fields f;
    const auto keep = [&](uint64_t frame, bool reset = false, uint32_t w = 1600, bool faded = false) { return f.keep({frame, w, 900, reset, faded}); };
    CHECK(f.present(true) == Made::NoField);               // (nothing kept yet)
    const int a = keep(10);
    CHECK(f.present(true) == Made::Gap);                   // (its first frame: nothing before it)
    const int b = keep(11);
    CHECK(a != b && f.present(true) == Made::Yes);         // (two frames in a row: the older one's was not written over)
    CHECK(f.now == b && f.before_motion_ok());
    CHECK(keep(12) == a && f.present(true) == Made::Yes);
    // A present without a scene (a menu, a movie), and the first after it
    CHECK(f.present(true) == Made::NoField);
    keep(14);
    CHECK(f.present(true) == Made::Gap);
    keep(15);
    CHECK(f.present(true) == Made::Yes);
    // The upscale twice before one present, or the next frame's already there: whose motion it is cannot be said
    const int c = keep(16);
    CHECK(keep(16) == c && f.present(true) == Made::Twice);
    keep(17);
    CHECK(f.present(true) == Made::Gap);                   // (and what was kept then is not taken for a frame before either)
    keep(18);
    CHECK(f.present(true) == Made::Yes);
    // A cut: seen by the present, or by the upscaler
    keep(19);
    CHECK(f.present(false) == Made::Cut);
    keep(20);
    CHECK(f.present(true) == Made::Yes && !f.before_motion_ok());
    keep(21, true);
    CHECK(f.present(true) == Made::Cut);
    keep(22);
    CHECK(f.present(true) == Made::Yes && !f.before_motion_ok());   // (the frame before is the cut's: its depth counts, its motion does not)
    // Another size, and Link faded out before the camera
    keep(23, false, 1280);
    CHECK(f.present(true) == Made::Size);
    keep(24, false, 1280);
    CHECK(f.present(true) == Made::Yes);
    keep(25, false, 1280, true);
    CHECK(f.present(true) == Made::Faded);
    keep(26, false, 1280);
    CHECK(f.present(true) == Made::Yes);

    // The work the graphics chip is given follows the frames that came too late for their refresh
    Load l;
    for (int i = 0; i < 6000; i++) l.shown(i % 60 == 0);   // (one in 60: a hiccup)
    CHECK(l.make() && !l.resting());
    int made = 0;
    for (int i = 0; i < 60; i++) l.shown(i % 4 == 0);      // (one in four late: the real pictures for a while)
    CHECK(l.resting());
    int rest = 0;
    while (!l.make()) rest++;
    CHECK(rest == 80);                                     // (2 seconds of a game at 40)
    for (int i = 0; i < 60; i++) l.shown(true);
    rest = 0;
    while (!l.make()) rest++;
    CHECK(rest == 160);                                    // (again at once: twice as long)
    for (int k = 0; k < 12; k++) { for (int i = 0; i < 60; i++) l.shown(true); rest = 0; while (!l.make()) rest++; }
    CHECK(rest == 1200);                                   // (30 seconds at most)
    for (int i = 0; i < 60 * 20; i++) l.shown(false), made += l.make();
    CHECK(made == 60 * 20);
    for (int i = 0; i < 60; i++) l.shown(true);
    rest = 0;
    while (!l.make()) rest++;
    CHECK(rest == 80);                                     // (well for 20 seconds: from the start again)
    puts("made frames' depth and motion, and their load: PASS");
}
'''

FIXTURE = r'''
#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <vector>
#include "framegen_rules.h"
#define __PROSPERO__ 1
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
using VkCommandBuffer = int; using VkImage = int; using VkImageView = int; using VkFormat = int;
struct Sub { int aspect, level, layer, count; }; struct Offset { int x, y, z; }; struct Extent { uint32_t w, h, d; };
struct VkImageCopy { Sub from; Offset a; Sub to; Offset b; Extent extent; };
constexpr int VK_IMAGE_ASPECT_COLOR_BIT = 1, VK_IMAGE_LAYOUT_GENERAL = 1, VK_FORMAT_R8G8B8A8_UNORM = 37;
struct Img { int image, view; };
struct OutSet { Img frame[2]{{20, 120}, {21, 121}}; };
struct { Img frames[2]{{10, 110}, {11, 111}}; } fg;
struct { Img scenes[2]{{50, 150}, {51, 151}}; } hud;
struct { int hdr_peak = 1000; } opts;
enum { COPY = 1, BARRIER, HUD, GENERATE, RESET };
std::vector<int> events;
bool fsr_given = false, room = true, menu = false;
void logf(const char*, ...) {}
bool made_frames_room() { return room; }
int hos_oot_menu_open() { return menu; }
void full_barrier(int) { events.push_back(BARRIER); }
void vkCmdCopyImage(int, int, int, int, int, int, const VkImageCopy*) { events.push_back(COPY); }
void hud_over(int, OutSet&, int, int, uint32_t, uint32_t) { events.push_back(HUD); }
namespace fsr3_inputs {
struct Frame { int depth = 1, motion = 2; uint32_t width = 960, height = 540; float jitter[2]{}; int camera = 0; bool reset = false, faded_near_actor = false; float frame_ms = 33; };
bool there = true, input_reset = false;
bool take(Frame& f) { f.reset = input_reset; return there; }
}
namespace fsr3fi {
struct Inputs {
    int color = 0, color_image = 0, prev_color = 0, out_view = 0, color_format = 0, depth = 0, motion = 0, camera = 0;
    bool native_pq = false, allow_alloc = true, faded_near_actor = false, reset = false;
    float max_luminance = 0, jitter[2]{}, frame_time_ms = 0;
    uint32_t width = 0, height = 0, render_width = 0, render_height = 0;
    uint64_t sequence = 0;
} last;
bool zero_copy = true, was_held = false;
// (as the real one: no images while there is no room, and a reset takes the frame but makes none)
bool generate(int, const Inputs& in) {
    last = in, was_held = false;
    if (!in.allow_alloc) return false;
    events.push_back(GENERATE);
    was_held = in.reset;
    return !in.reset;
}
bool held() { return was_held; }
int made_image() { return zero_copy ? 0 : 60; }
void reset() { events.push_back(RESET); }
}
'''

MAIN = r'''
using namespace framegen_rules;
/// What the set shows for fsr3fi_frame's answer: 0 the game's frame alone, 1 FSR's frame, 2 the renderer's own
int shows(int r, bool blend) {
    const Fsr f = r > 0 ? Fsr::Made : r < 0 ? Fsr::Held : Fsr::None;
    return r > 0 ? 1 : own_makes(0, blend, 2, f) ? 2 : 0;
}
int main() {
    // The game's cap, the screen, the row
    CHECK(!room_for_made_frames(60, 60, 2) && !room_for_made_frames(60, 60, 1) && !room_for_made_frames(60, 0, 2));
    CHECK(room_for_made_frames(30, 60, 2) && room_for_made_frames(30, 60, 1) && room_for_made_frames(30, 0, 2) && room_for_made_frames(30, 59, 2));
    CHECK(room_for_made_frames(60, 120, 2) && room_for_made_frames(60, 120, 1) && !room_for_made_frames(120, 120, 2));
    CHECK(!room_for_made_frames(40, 60, 2) && room_for_made_frames(40, 60, 1));
    CHECK(!room_for_made_frames(0, 60, 2));                                     // before the first present
    CHECK(!room_for_made_frames(240, 60, 2) && !room_for_made_frames(1000, 60, 1));   // a movie; uncapped
    CHECK(!room_for_made_frames(30, 60, 0));                                    // the row at Off

    // Who makes a set's frame
    CHECK(own_makes(0, true, 2, Fsr::None) && !own_makes(0, true, 2, Fsr::Held) && !own_makes(1, true, 2, Fsr::Made));
    CHECK(!own_makes(0, false, 2, Fsr::None) && !own_makes(0, true, 1, Fsr::None));
    CHECK(ask_fsr(0, 2, true) && !ask_fsr(1, 2, true) && !ask_fsr(0, 3, true) && !ask_fsr(0, 2, false));

    // Images refused: asked for again after 120 presents, then twice as many each time, at most 3600; forgotten when not wanted
    Retry r;
    for (uint32_t wait : {120u, 240u, 480u, 960u, 1920u, 3600u, 3600u}) {
        r.refused();
        CHECK(r.in == wait);
        for (uint32_t i = 1; i < wait; i++) { r.present(true); CHECK(r.in); }
        r.present(true);
        CHECK(!r.in && r.length == wait);
    }
    r.refused(), r.present(false);
    CHECK(!r.in && !r.length);

    OutSet set;
    const auto frame = [&](bool cut, bool hudless) { events.clear(); return fsr3fi_frame(1, set, 0, 1, 1920, 1080, 7, false, cut, hudless); };
    // A pair: written into the set's own image, no copy; the HUD laid over it after
    CHECK(frame(false, false) == 1 && events == std::vector<int>{GENERATE} && fsr_given);
    CHECK(fsr3fi::last.color == 111 && fsr3fi::last.prev_color == 110 && fsr3fi::last.out_view == 120 && !fsr3fi::last.reset);
    CHECK(frame(false, true) == 1 && (events == std::vector<int>{GENERATE, HUD}));
    CHECK(fsr3fi::last.color == 151 && fsr3fi::last.color_image == 51 && fsr3fi::last.prev_color == 150);
    fsr3fi::zero_copy = false;
    CHECK(frame(false, true) == 1 && (events == std::vector<int>{GENERATE, COPY, BARRIER, HUD}));
    fsr3fi::zero_copy = true;
    // A reset, the caller's (a camera cut, a load) or the inputs' own: FSR takes the frame, and the set shows the game's alone
    CHECK(shows(frame(true, true), false) == 0 && events == std::vector<int>{GENERATE} && fsr3fi::last.reset);
    fsr3_inputs::input_reset = true;
    CHECK(shows(frame(false, true), true) == 0 && events == std::vector<int>{GENERATE});
    fsr3_inputs::input_reset = false;
    // A menu: held, its next frame a start again; nothing made of the world behind it
    menu = true;
    CHECK(shows(frame(false, true), true) == 0 && events == std::vector<int>{RESET});
    menu = false;
    // No depth and motion this present, or no memory yet: the renderer's own makes it
    fsr3_inputs::there = false;
    CHECK(shows(frame(false, false), true) == 2 && events.empty());
    fsr3_inputs::there = true, room = false;
    CHECK(shows(frame(false, false), true) == 2 && events.empty() && !fsr3fi::last.allow_alloc);
    // 40 on a 59.94 Hz screen: three refreshes for each two of the game's frames, at 2/3, then 1/3 and the game's own, for a minute, and with the game's
    // frames up to 1.5 ms early or late. No refresh is left without a frame, and none is given two
    for (const int64_t jitter : {0, 1500000}) {
        const int64_t period = 16683350, frame = 25025025;
        int64_t next = 0, last = 0, shown = 0;
        int made = 0, own = 0, odd = 0;
        for (int i = 1; i <= 2400; i++) {
            const int64_t now = i * frame + (jitter ? (i * 7919 % 3001 - 1500) * 1000 : 0);
            float t[4];
            int64_t at[4];
            const int n = auto_slots(last, now, period, next, t, at, 2);
            CHECK(n == 1 || n == 2);
            for (int k = 0; k < n; k++) {
                if (shown) CHECK(at[k] - shown > period / 2 && at[k] - shown < period * 3 / 2);
                shown = at[k];
                if (t[k] > 0.999f) own++;
                else made++, odd += i > 40 && std::min(std::abs(t[k] - 1.0f / 3), std::abs(t[k] - 2.0f / 3)) > (jitter ? 0.13f : 0.02f);
            }
            last = now;
        }
        CHECK(made + own >= 3598 && made + own <= 3602 && own >= 1190 && own <= 1210 && !odd);
    }
    puts("PASS: frame generation's rules: room on the screen, who makes a frame, a reset shows none");
}
'''


def check_sources(framegen, fsr):
    record = block(framegen, "bool framegen_record(")
    for part in ("framegen_rules::ask_fsr(set->made, m, by_fsr)", "if (framegen_rules::own_makes(set->made, blend, m, fsr))",
                 "r < 0 ? framegen_rules::Fsr::Held", "const bool by_fsr = m == 2 && fsr3fi::frames_wanted();",
                 "const bool cut = !blend || "):
        assert part in record, "framegen_record: " + part
    # (FSR asked for by name comes before the networks built in: each of their conditions leaves the set to it)
    for backend in ("lossless_frame(cmd, *set", "if (neural_frames(cmd, (int)(set - fg.sets), prev, cur, m - 1"):
        condition = record[:record.index(backend)].rsplit("if (set->made == 0", 1)[1].split("{", 1)[0]
        assert "opts.framegen_by == 0" in condition and "!by_fsr" in condition, "framegen_record: FSR 3.1 by name comes before " + backend
    on = block(framegen, "bool framegen_on()")
    assert "framegen_room()" in on, "framegen_on: the screen's room"
    # (an image refused: neither the shared frames nor the HUD's are given up for the run by it)
    assert "!fg.resting.load(" in on and "fg.retry.refused();" in block(framegen, "bool ensure_size(")
    assert "failed = true" not in block(framegen, "bool ensure_size(") + block(framegen, "bool hud_give_up("), "a refused image is final"
    assert "hud.retry.refused();" in block(framegen, "bool hud_give_up(") and "hud.retry.present(wanted);" in block(framegen, "void hud_tick()")
    room = block(framegen, "bool framegen_room()")
    assert "room_for_made_frames(hos_vi_fps_now()" in room and 'getenv("RX_VK_FG_IDLE")' in room, "framegen_room: the cap the pacing runs at"
    assert "opts.framegen != 1 && opts.framegen != 2) return false;" in block(framegen, "bool framegen_hud_wanted()").split("static", 1)[0], \
        "framegen_hud_wanted: with frame generation off it asks nothing else"
    assert "return fsr3fi::frames_wanted() && !fsr3fi::waiting();" in block(framegen, "bool framegen_hud_wanted()"), \
        "framegen_hud_wanted: the picture is not copied for FSR 3.1 while it has no images"
    scale = block(framegen, "VkImage framegen_scale(")
    assert "const bool one_to_one = source.w == dw && source.h == dh && !wide.side;" in scale and "one_to_one ? 3 : filter" in scale, \
        "framegen_scale: the picture's own pixel only at its own size and without an ultrawide menu's sides"
    auto = record[record.index("if (auto_rate) {"):record.index("dlss_fg_frames(")]
    held, made, blended = (auto.index(x) for x in ("why != framegen_rules::Made::Yes)) {", "motion_frame(cmd, *set", "pass(cmd, fg.flow"))
    assert held < made < blended and "continue;" in auto[held:made] and "continue;" in auto[made:blended], \
        "framegen_record: with depth and motion wanted, the game's own picture or a frame made of them, never one of the colour alone"
    generate = block(fsr, "bool generate(VkCommandBuffer cmd, const Inputs& in)")
    assert "g.held = reset;" in generate and "return !reset;" in generate, "fsr3fi::generate: a reset makes no frame and says so"
    assert "const bool write_frame = !reset || !zc_out;" in generate, "fsr3fi::generate: nothing written into the caller's image on a reset"


def fields():
    with tempfile.TemporaryDirectory(prefix="fg-fields-") as tmp:
        source, exe = Path(tmp) / "fields.cpp", Path(tmp) / "fields"
        source.write_text(FIELDS, encoding="utf-8")
        subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), str(source), "-o", str(exe)], check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=20)


def main():
    fields()
    framegen = (ROOT / "gpu/vk/vk_framegen.cpp").read_text(encoding="utf-8")
    check_sources(framegen, (ROOT / "gpu/vk/vk_fsr3fi.cpp").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="framegen-rules-") as d:
        source, exe = Path(d) / "rules.cpp", Path(d) / "rules"
        source.write_text(FIXTURE + block(framegen, "int auto_slots(") + "\n" + block(framegen, "int fsr3fi_frame(") + MAIN, encoding="utf-8")
        subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "gpu/vk"), str(source), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
