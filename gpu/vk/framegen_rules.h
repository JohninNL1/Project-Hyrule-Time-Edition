// SPDX-License-Identifier: GPL-3.0-or-later
// (hyrule) Frame generation's decisions that are plain arithmetic (vk_framegen.cpp): whether the screen has room for made frames at
// all, and what a set shows when AMD FSR 3.1 did not make its frame. Nothing of Vulkan here: tests/test_framegen_rules.py runs it.
#pragma once

#include <cstdint>

namespace framegen_rules {

/// Whether made frames have a place on the screen: cap, the frame rate the game is held to now (host/nn_vi.c hos_vi_fps_now: 30, 60, a
/// movie's 240, 1000 uncapped; 0 before the first present), refresh_hz the display's (0: not known, taken as 60), framegen the menu's row
/// (1: Auto, a frame for each refresh; 2 to 8: that many times the game's frames).
/// A 60 Hz screen under V-Sync shows 60 frames a second whatever is queued: at 2x a game held to 60 would wait for its own made frames and
/// run at 30, and its made frames cost it 4-5 ms of the GPU each (after Longshot Oberon's FG120). So 2x and up need a refresh twice the cap,
/// Auto one past it. A movie has no room at 60 Hz either; nor is there any before the first present
inline bool room_for_made_frames(int cap, int refresh_hz, int framegen) {
    if (framegen < 1 || cap <= 0) return false;
    const int hz = refresh_hz > 0 ? refresh_hz : 60;
    return framegen == 1 ? cap < hz : 2 * cap <= hz + 1;   // (+ 1: a 59.94 Hz display told as 59)
}

/// What FSR 3.1's frame interpolation did for a set
enum class Fsr {
    None,     // not asked, or without its inputs or its images this present: the renderer's own interpolation may make the frame
    Held,     // it took the frame as its new start (a camera cut, a menu, its first frame): nothing to show between the two
    Made,
};

/// Whether the renderer's own interpolation makes a set's frames: nobody else did, there is a frame before to blend from, and FSR 3.1 did
/// not hold the set back. A cut FSR sees and the colour alone does not must not be blended over either: the game's frame is shown alone
inline bool own_makes(int made, bool blend, int mult, Fsr fsr) { return made == 0 && blend && mult > 1 && fsr != Fsr::Held; }

/// Whether FSR 3.1 is asked for its frame: 2x only (it makes the midpoint), and the set not made yet. Also on a set with nothing before it
/// (cut): it then takes the frame as its start, so the next one is made
inline bool ask_fsr(int made, int mult, bool wanted) { return made == 0 && mult == 2 && wanted; }

/// Images that were refused (Project Hyrule's rule for FSR 3.1's; here for the shared frames' and the HUD's too): not the end of them for the
/// run, as the memory may be short for a moment only. Asked for again after 120 presents, twice as many after each refusal in a
/// row, at most 3600: each try can be a stall. last: the wait before, 0 for none
inline uint32_t next_wait(uint32_t last) { return last ? (last < 1800 ? last * 2 : 3600) : 120; }

/// One such wait, counted by the presents
struct Retry {
    uint32_t in = 0, length = 0;   // (the presents still to wait, and the last wait's length; both 0 once they are made)
    void refused() { in = length = next_wait(length); }
    /// One present. wanted: still asked for; when not, the wait is forgotten, so they are asked for at once when it is on again
    void present(bool wanted) {
        if (!wanted) *this = {};
        else if (in) in--;
    }
};

/// What a present shows between two of the game's frames where they are made from the scene's depth and motion (vk_framegen.cpp
/// motion_frame): Yes the made frames, anything else the game's own picture, and why. Never a guess from the colour alone
enum class Made { Yes, NoField, Twice, Cut, Gap, Size, Faded, Resting, Refused, Count };
constexpr const char* kMadeNames[(int)Made::Count] = {"made", "no depth and motion (a menu, a movie)", "two of them for one present", "a cut", "not two frames in a row",
                                                      "another size", "Link faded before the camera", "resting after late frames", "no images or passes"};

/// A frame's depth and motion as they were kept, just after the upscaler read them
struct Field {
    uint64_t frame = 0;                // (texture_frame_no() then; 0: none that may be used)
    uint32_t width = 0, height = 0;
    bool reset = false;                // (the upscaler began again: its motion means nothing, its depth does)
    bool faded = false;                // (Link faded out before the camera: his depth is there, his picture is not)
};

/// The last two frames' (after VIVR's tagged ring): the one kept now never goes over the one of the frame shown before, and a present is given
/// the two only when they are of its own frame and of the one just before
struct Fields {
    Field at[2];
    int now = 0;                       // (the newer one's place)
    uint32_t fresh = 0;                // (kept since the last present)
    /// Where to put this frame's
    int keep(const Field& f) {
        if (!fresh++) now ^= 1;        // (a second one before a present: over the first, and neither is used)
        at[now] = f;
        return now;
    }
    /// One present. blend: it follows the one before without a cut or a pause
    Made present(bool blend) {
        Field& b = at[now];
        const Field& a = at[now ^ 1];
        const uint32_t kept = fresh;
        fresh = 0;
        if (!kept) return Made::NoField;
        if (kept > 1) return b.frame = 0, Made::Twice;
        if (!blend) b.reset = true;
        if (b.reset) return Made::Cut;
        if (!a.frame || a.frame + 1 != b.frame) return Made::Gap;
        if (a.width != b.width || a.height != b.height) return Made::Size;
        return b.faded ? Made::Faded : Made::Yes;
    }
    /// Whether the older one's motion may be compared with the newer one's
    bool before_motion_ok() const { return !at[now ^ 1].reset; }
};

/// The graphics chip's work for made frames follows the ones that came after their refresh: more than 6 late in 60, and only the game's own
/// pictures are shown for 80 presents (2 seconds of a game held to 40), twice as long each time it happens again, at most 1200; 1200 made
/// frames without that, and it starts from 80 again
struct Load {
    uint32_t seen = 0, late = 0, well = 0, rest = 0, length = 0;
    void shown(bool was_late) {
        seen++, late += was_late;
        if (seen < 60) return;
        if (late > 6) {
            length = length ? (length < 600 ? length * 2 : 1200) : 80;
            rest = length, well = 0;
        } else if ((well += seen) >= 1200) {
            length = 0;
        }
        seen = late = 0;
    }
    bool resting() const { return rest != 0; }
    /// One present: whether its frames are made
    bool make() { return rest ? (rest--, false) : true; }
};

}  // namespace framegen_rules
