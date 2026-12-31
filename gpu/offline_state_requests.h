#pragma once
#include <cstdint>
// Device-resolved requests exported by the real vk_draw state reader. This is
// preparation IPC only; the original HKSTATE2 remains the durable input.
struct OfflineStateRequest {
 uint64_t code[4],variant;
 uint32_t mesh,topo,n,samples,depth_format,has_depth;
 uint32_t color_format[8];uint8_t color_types[8];uint64_t blend[8];
 uint32_t vattr[16],nvattr,stride[16],divisor[16];
 uint32_t blend_en,chmask,poly_mode,depth_clamp,a2c,pad;
 uint32_t nanswers,nquestions,answers[24];uint8_t questions[32];
};
static_assert(sizeof(OfflineStateRequest)==528);
