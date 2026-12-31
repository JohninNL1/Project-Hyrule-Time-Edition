// gpu/vk/jitter_bias.h: which cameras carry the host's jitter, the scene's key, the sun maps and their slope
#include "../gpu/vk/jitter_bias.h"

#include <cstdio>
#include <cstring>

#define CHECK(name, condition) do { if (!(condition)) { std::fprintf(stderr, "FAIL %s at line %d\n", name, __LINE__); return 1; } } while (0)

namespace jb = mkwvk::jitter_bias;

static void projection(float p[16], float ratio) {
    const float f = 2.41421f, n = 0.1f, fa = 1000.0f;
    const float q[16] = {f / ratio, 0, 0, 0, 0, f, 0, 0, 0, 0, -(fa + n) / (fa - n), -2 * fa * n / (fa - n), 0, 0, -1, 0};
    std::memcpy(p, q, sizeof q);
}

int main() {
    const uint32_t w = 1280, h = 720, phases = 18;
    float p[16];
    projection(p, 16.0f / 9.0f);
    for (uint32_t frame = 0; frame < phases; frame++) {   // every phase the host adds is known again
        float clip[2];
        CHECK("clip", dlss_jitter_clip(p, 0.0f, frame, (int)phases, (float)w, (float)h, clip));
        const float jitter[2] = {-clip[0], -clip[1]};   // (as Camera::jitter holds P[0][2] and P[1][2])
        CHECK("a phase", jb::engine_jitter(p, jitter, 0.0f, w, h, phases));
        const float half[2] = {jitter[0], jitter[1] + 2.0f * 0.25f / (float)h};   // (one axis of another phase)
        CHECK("not a phase", !jb::engine_jitter(p, half, 0.0f, w, h, phases) || frame == 0);
        CHECK("another size", !jb::engine_jitter(p, jitter, 0.0f, w / 2, h / 2, phases) || (clip[0] == 0.0f && clip[1] == 0.0f));
    }
    const float none[2] = {0.0f, 0.0f}, lens[2] = {0.2f, 0.0f};
    CHECK("no jitter wanted", !jb::engine_jitter(p, none, 0.0f, 0, 0, 0));
    CHECK("a lens shift", !jb::engine_jitter(p, lens, 0.0f, w, h, phases));
    float square[16];
    projection(square, 1.0f);   // (a view the host's hook leaves alone)
    float clip[2];
    CHECK("clip", dlss_jitter_clip(p, 0.0f, 3, (int)phases, (float)w, (float)h, clip));
    const float jitter[2] = {-clip[0], -clip[1]};
    CHECK("another shape", !jb::engine_jitter(square, jitter, 0.0f, w, h, phases));

    CHECK("key", jb::scene_key(1, 7) != jb::scene_key(2, 7) && jb::scene_key(1, 7) != jb::scene_key(1, 8) && jb::scene_key(1ull << 32, 1) != 0);

    CHECK("sun map", jb::sun_map(0, true, 2048, 2048) && jb::sun_map(0, true, 1024, 1024));
    CHECK("character map", !jb::sun_map(0, true, 768, 768));
    CHECK("no sun map", !jb::sun_map(1, true, 2048, 2048) && !jb::sun_map(0, false, 2048, 2048) && !jb::sun_map(0, true, 2048, 1024));
    CHECK("slope", jb::sun_slope(960) == 2.0f && jb::sun_slope(480) == 4.0f && jb::sun_slope(1440) < 1.34f && jb::sun_slope(720) > 2.6f);
    CHECK("slope's bound", jb::sun_slope(100) == 6.0f && jb::sun_slope(0) == 6.0f);
    std::printf("jitter bias: ok\n");
    return 0;
}
