#pragma once
#include <cstdint>
namespace mkwvk {
inline bool fsr1_output_wanted(uint32_t w, uint32_t h, uint32_t dw, uint32_t dh, int filter,
                               bool pq, int hdr, int sides, uint32_t slot) {
    return filter == 3 && !pq && !hdr && !sides && slot < 8 && w && h && dw >= w && dh >= h && (dw > w || dh > h);
}
}
