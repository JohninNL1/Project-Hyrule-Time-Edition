// (Longshot #3699 and #4434) Two depth biases for what the temporal upscalers' camera jitter makes flicker (vk_draw.cpp dynamic_state). Depth
// bias is a dynamic state of every pipeline here: neither changes a program, a pipeline or a prepared cache. With no jitter on, neither does
// anything. Plain code with no Vulkan calls: tests/test_jitter_bias.cpp.
//
// 1. The tie bias (RX_VK_JITTER_TIE_BIAS=0: off). The game draws some see-through effects onto a surface with no depth bias of their own: the
// light wall in the Master Sword cutscene stands on the platform's rim, blended, testing the scene's depth LESS_OR_EQUAL without writing it.
// Where the two meet their depths are equal to the last bits, and which one wins depends on exactly where in the pixel the test is made.
// Without the jitter that place never moves and one of them always wins; with it the winner flips every frame and the wall's foot goes dark in
// flashes. The game says who wins such a tie: a draw that tests LESS_OR_EQUAL asks to be drawn where its depth equals what is there. Such a
// draw gets the bias the game gives its own decal-like effects (constant -5, slope -0.5). One with a bias of its own keeps it; one that writes
// depth, does not depend on what is under it, tests anything else, or draws on another depth than this frame's jittered scene is left alone.
//
// 2. The sun bias (RX_VK_SUN_JITTER_BIAS=0: off). The game's sun shadow pass (590952439f58fc96, in the Market d8180bd8c6ecc77b) rebuilds each
// pixel's position from the scene's depth and moves it along a rebuilt normal, which keeps a surface from shadowing itself: the game gives the
// sun's maps no bias of their own. It knows nothing of the jitter, so its positions are off by up to half a pixel, another way each frame, and
// where the rebuilt normal is far off (a low sun along a wall) the wall flickers between lit and shadowed. A slope of 2 covers it at 960 lines;
// with half the lines the jitter moves a position twice as far, and the slope follows. Casters that read a texture (leaves and other cut-outs,
// never the wall that shadows itself) are left as they are, so they lose no shadow; so is a map with a bias of the game's own.
#pragma once

#include <cmath>
#include <cstdint>

#include "dlss_math.h"   // (dlss_jitter_pixels: the host's own sequence)

namespace mkwvk::jitter_bias {

constexpr float kTieConstant = -5.0f;   // (units: the game's own constant for its decal-like effects)
constexpr float kTieSlope = -0.5f;      // (the game's own)

/// The jittered scene depth of a frame as one value: the frame's low 32 bits and the depth texture's creation number (Texture::id). The draw
/// that gives a frame its scene camera publishes it (0: that camera carries no jitter), and later draws compare it in one load. Never 0:
/// creation numbers count from 1
inline uint64_t scene_key(uint64_t frame, uint32_t depth_id) { return (frame & 0xffffffffull) << 32 | depth_id; }

/// Whether the host put its jitter on this camera's view: its projection p (row major) is one the host's hook jitters (dlss_jitter_clip, wide:
/// the wide ratio), and its offset (jitter: P[0][2], P[1][2] negated) is one phase of the host's sequence over a w x h scene, both axes the
/// same phase. A view the hook leaves alone, or a projection the game shifted on its own, is not one
inline bool engine_jitter(const float p[16], const float jitter[2], float wide, uint32_t w, uint32_t h, uint32_t phases) {
    if (!w || !h || !phases || phases > 1024) return false;
    float applied[2];
    if (!dlss_jitter_clip(p, wide, 0, (int)phases, (float)w, (float)h, applied)) return false;
    const float px = -jitter[0] * (float)w * 0.5f, py = -jitter[1] * (float)h * 0.5f;   // (back to pixels)
    for (uint32_t f = 0; f < phases; f++) {
        float q[2];
        dlss_jitter_pixels(f, (int)phases, q);
        if (std::fabs(px - q[0]) <= 1e-3f && std::fabs(py - q[1]) <= 1e-3f) return true;   // (phases lie 1/64 px apart at least)
    }
    return false;
}

constexpr float kSunSlope = 2.0f, kSunSlopeLines = 960.0f;   // (the slope at that internal height)
constexpr float kSunSlopeMax = 6.0f;                         // (320 lines and fewer)
constexpr uint32_t kCharacterMapMax = 768;                   // (square depth-only maps up to this side are the characters')

/// Whether a draw's targets are a sun map: 16-bit depth alone, square, past the characters' maps (the scene's own depth is 32-bit float)
inline bool sun_map(int colors, bool depth16, uint32_t width, uint32_t height) {
    return colors == 0 && depth16 && width == height && width > kCharacterMapMax;
}
/// The slope for a jittered scene drawn lines high
inline float sun_slope(uint32_t lines) {
    const float s = kSunSlope * kSunSlopeLines / (float)(lines ? lines : 1);
    return s < kSunSlopeMax ? s : kSunSlopeMax;
}

} // namespace mkwvk::jitter_bias
