#pragma once
#include "dlss_math.h"
#include <cstdint>
#include <cstring>
namespace mkwvk {
struct FramegenCameraHistory {
    float previous[16]{};
    uint64_t frame = 0;
    uint32_t width = 0, height = 0;
    bool scene = false;
    bool update(const float* current, const float* projection, const float* jitter,
                uint64_t now, uint32_t w, uint32_t h, bool valid) {
        if (!valid) { const bool reset = scene; scene = false; frame = 0; return reset; }
        float vp[16], p[16], reproject[16];
        std::memcpy(vp, current, sizeof vp); std::memcpy(p, projection, sizeof p);
        dlss_math::unjitter(vp, jitter); dlss_math::unjitter(p, jitter);
        const bool reset = !scene || now <= frame || now - frame > 2 || width != w || height != h ||
            !dlss_math::reprojection(vp, previous, reproject) || dlss_math::camera_cut(reproject, p);
        std::memcpy(previous, vp, sizeof previous);
        scene = true; frame = now; width = w; height = h;
        return reset;
    }
};
}
