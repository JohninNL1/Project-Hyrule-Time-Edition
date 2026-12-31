"""AMD FSR 4 on the console without room for its images, game-free, from the code itself (cut out with tests/srccut.py): gpu/vk/vk_temporal.cpp's
choice of the upscaler and gpu/vk/vk_fsr4_ps5.cpp's answers. FSR 3.1 stands in while the prepared pipelines are read and in a package without
them. With too little memory nothing stands in (FSR 3.1's images take more, and are made unasked), the menu's row and the 3D's size stay FSR 4's,
and FSR 4 asks again after 600 frames and comes back by itself.

Controls: each piece broken on its own fails.

python -I -B tests/test_fsr4_room.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from srccut import block  # noqa: E402

PROGRAM = r"""
#define __PROSPERO__ 1
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include "upscaler_rows.h"
#define CHECK(x) ((x) ? void() : (std::printf("line %d: %s\n", __LINE__, #x), std::exit(1)))
namespace ur = mkwvk::upscaler_rows;
static uint64_t frame = 1000, room_mb = 4000;
static bool in_pack = true, chain_fsr3 = true;
static uint64_t hos_ps5_direct_room() { return room_mb << 20; }
static uint64_t texture_frame_no() { return frame; }
template <class... A> void logf(const char*, A...) {}
static std::function<void()> job;
static void jobs_push(std::function<void()> f, bool, void*, std::function<void()>) { job = f; }
struct { bool device = true; } dev;
struct { int dlss = ur::FSR4; } opts;
enum FsrWhy { FSR_OK, FSR_NO_LIBRARY };
enum { DLSS_OK, XESS_OK };
static int dlss_why() { return 1; }
static int xess_why() { return 1; }
static int env_dlss() { return -1; }
static int env_fsr4() { return -1; }
static int env_xess() { return -1; }
static bool fsr3_on_chain() { return chain_fsr3; }
static bool fsr3_chosen() { return false; }
static bool fsr3_wanted() { return false; }
namespace fsr3 { static bool supported() { return true; } }
static bool qssr = false;
static bool qssr_draws() { return qssr; }   // (vk_qssr_ps5.cpp)
namespace fsr4lite {
static int set_for(uint32_t w, uint32_t h) { return !w || !h ? -1 : w <= 1920 && h <= 1080 ? 0 : w <= 2560 && h <= 1440 ? 1 : 2; }
static uint64_t bytes_for(uint32_t, uint32_t) { return 63ull << 20; }
}
constexpr uint64_t kRoomKept = 512ull << 20, kRoomFrames = 600, kSoonFrames = 30, kSoonStep = 3;
enum Made : int { NOT_ASKED, BEING_MADE, THERE, NOT_MADE };
struct State { std::atomic<int> made[3]{}; std::atomic<uint64_t> up_size{0}, wait_until{0}, soon_until{0}; };
static State& st() { static State s; return s; }
static void make_programs(int k) { st().made[k].store(in_pack ? THERE : NOT_MADE); }
static FsrWhy fsr4_why() { for (auto& m : st().made) if (m == NOT_MADE) return FSR_NO_LIBRARY; return FSR_OK; }
static std::atomic<uint64_t> out_size_seen{0};
@ROOM@
@READY@
@WAITS@
@SOON@
@PICK@
static int mode() { int row = ur::GAME; return pick_mode(row); }
static bool by() { int row = ur::GAME; bool q = false; (void)pick_mode(row, &q); return q; }
static int row() { int r = ur::GAME; (void)pick_mode(r); return r; }
int main() {
    const uint64_t full = 1920ull << 32 | 1080;
    CHECK(mode() == ur::FSR3 && row() == ur::FSR3 && !job);   // (no gameplay upscale seen yet: its size is what FSR 3.1 brings)
    out_size_seen = full;
    CHECK(mode() == ur::FSR3 && job);                         // (being read)
    room_mb = 300;
    CHECK(mode() == ur::FSR3);                                // (short of memory too, but it is not the reason yet)
    job();
    CHECK(mode() == ur::GAME && row() == ur::FSR4);           // no room: nothing stands in, the row and the size stay
    CHECK(ur::snap_render(row(), 8) == 8 && ur::snap_render(ur::GAME, 8) != 8);   // (83 %)
    room_mb = 4000;
    frame += 599;
    CHECK(mode() == ur::GAME && row() == ur::FSR4);           // (not asked every frame)
    frame += 1;
    CHECK(mode() == ur::FSR4 && row() == ur::FSR4);           // room again: by itself
    st().up_size = full, room_mb = 100;                       // (its images are there: the room is not asked for)
    CHECK(mode() == ur::FSR4);
    st().up_size = 0;
    CHECK(mode() == ur::GAME && row() == ur::FSR4);
    frame += 600;
    CHECK(mode() == ur::GAME && row() == ur::FSR4);           // (still none: waits once more)
    opts.dlss = ur::FSR4_AA;
    CHECK(mode() == ur::GAME && ur::full_scale(row()));       // (its native AA keeps the whole size)
    opts.dlss = ur::GAME;
    CHECK(mode() == ur::GAME && row() == ur::GAME);           // (another choice: nothing of FSR 4 is left in the row)
    opts.dlss = ur::FSR4;
    st().made[0] = NOT_MADE;
    CHECK(mode() == ur::FSR3 && row() == ur::FSR3);           // (a package without it)
    chain_fsr3 = false;
    CHECK(mode() == ur::GAME && row() == ur::GAME);

    // (QSSR in FSR 4's place: at once, in any package, and FSR 4 is not asked for its pipelines or memory. When it steps aside, FSR 4 as ever)
    for (auto& m : st().made) m.store(NOT_ASKED);
    in_pack = true, chain_fsr3 = true, job = nullptr, qssr = true;
    st().up_size = 0, st().wait_until = 0, room_mb = 100;
    CHECK(mode() == ur::FSR4 && row() == ur::FSR4 && by() && !job && !st().wait_until);
    opts.dlss = ur::DLSS;                                     // (no other row's)
    CHECK(mode() == ur::GAME && row() == ur::GAME);
    opts.dlss = ur::OFF;
    CHECK(mode() == ur::GAME && row() == ur::GAME);
    opts.dlss = ur::FSR4, qssr = false, room_mb = 4000;
    CHECK(mode() == ur::FSR3 && job);
    job();
    CHECK(mode() == ur::FSR4 && !by());

    // (the row stepped from QSSR to FSR 4: QSSR's memory comes free a few frames later, and FSR 4 is there then, not 600 frames on)
    room_mb = 100, fsr4_room_soon();
    CHECK(mode() == ur::GAME && row() == ur::FSR4);
    frame += 3; CHECK(mode() == ur::GAME);
    room_mb = 4000, frame += 3;
    CHECK(mode() == ur::FSR4);
    room_mb = 100, frame += 60;                               // (and after that moment as ever)
    CHECK(mode() == ur::GAME);
    room_mb = 4000, frame += 599;
    CHECK(mode() == ur::GAME);
    frame += 1; CHECK(mode() == ur::FSR4);
    std::puts("ok");
}
"""
CONTROLS = {   # name: (piece, old, new)
    "fsr3_in_its_place": ("PICK", "if (fsr4_waits_for_room(ow, oh)) return row = v, ur::GAME;", ""),
    "row_not_kept": ("PICK", "return row = v, ur::GAME;", "return ur::GAME;"),
    "never_asked_again": ("READY", "texture_frame_no() >= s.wait_until.load(std::memory_order_relaxed)", "!s.wait_until.load()"),
    "want_of_memory_not_told": ("WAITS", "texture_frame_no() < s.wait_until.load(std::memory_order_relaxed)", "false"),
    "asked_every_frame": ("ROOM", "st().wait_until.store(now + (soon ? kSoonStep : kRoomFrames), std::memory_order_relaxed);", ""),
    "qssr_s_memory_not_awaited": ("ROOM", "now < st().soon_until.load(std::memory_order_relaxed)", "false"),
    "qssr_not_asked": ("PICK", "if (ur::is_fsr4(v) && qssr_draws()) {", "if (false) {"),
    "qssr_for_every_row": ("PICK", "if (ur::is_fsr4(v) && qssr_draws()) {", "if (qssr_draws()) {"),
    "asked_with_its_images_there": ("READY", "s.up_size.load(std::memory_order_relaxed) == ((uint64_t)out_w << 32 | out_h) ||", ""),
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    args = p.parse_args()
    fsr4 = (ROOT / "gpu/vk/vk_fsr4_ps5.cpp").read_text(encoding="utf-8")
    temporal = (ROOT / "gpu/vk/vk_temporal.cpp").read_text(encoding="utf-8")
    code = {"ROOM": block(fsr4, "bool room_for(uint32_t ow, uint32_t oh) {"), "READY": block(fsr4, "bool fsr4_ready(uint32_t out_w, uint32_t out_h) {"),
            "WAITS": block(fsr4, "bool fsr4_waits_for_room(uint32_t out_w, uint32_t out_h) {"), "PICK": block(temporal, "int pick_mode(int& row, bool* by_qssr = nullptr) {"),
            "SOON": block(fsr4, "void fsr4_room_soon() {")}
    assert "ur::full_scale(temporal_row())" in temporal and "(int)ur::OFF : temporal_row(); }" in (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")

    def run(out, name, pieces):
        text = PROGRAM
        for k, v in pieces.items():
            text = text.replace("@%s@" % k, v)
        (out / (name + ".cpp")).write_text(text, encoding="utf-8")
        r = subprocess.run([args.cxx, "-std=c++20", "-O1", "-w", "-I" + str(ROOT / "gpu/vk"), str(out / (name + ".cpp")), "-o", str(out / name)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode:
            raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
        return subprocess.run([str(out / name)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)

    with tempfile.TemporaryDirectory() as t:
        r = run(Path(t), "as_is", code)
        assert r.returncode == 0, r.stdout
        for name, (piece, old, new) in CONTROLS.items():
            assert code[piece].count(old) == 1, "anchor must appear once: %r" % old
            assert run(Path(t), name, dict(code, **{piece: code[piece].replace(old, new)})).returncode, "the control %s passed" % name
    print("test_fsr4_room: ok (%d controls fail as they should)" % len(CONTROLS))


if __name__ == "__main__":
    main()
