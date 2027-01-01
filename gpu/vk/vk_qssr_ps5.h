// The base PS5's own upscaler (QSSR, sce::Psml::Mfsr2b) as an engine of the frame chain (vk_temporal.h): vk_qssr_ps5.cpp. In a build with PS5_QSSR=1
// (HOOKSHOT_QSSR) it draws wherever the Upscaler row has FSR 4, and everything else stays as with FSR 4 (the 3D's size and the texture detail).
// RX_VK_QSSR=0 leaves it out. When it cannot draw, FSR 4 does. (There was a menu row for the two, to compare them from one spot on a console; 2026-12-30: 13.3
// against 18.8 ms at 4K, and the sharper picture)
#pragma once

#include <cstdint>

namespace mkwvk {

struct TemporalEngine;

enum class QssrNow { Ready, NoRoom, Gone };   // (it draws; it was turned away for want of memory a moment ago; it failed for good)

#ifdef HOOKSHOT_QSSR
/// Whether this title has it: its module is there, and RX_VK_QSSR=0 does not leave it out
bool qssr_here();
bool qssr_base();
void qssr_set_sharpness(int percent);
/// Whether it stands in for FSR 4 now: here, and Ready. No lock: asked many times a frame, on several threads, and the answer can change between two of
/// them (a frame that failed)
bool qssr_draws();
QssrNow qssr_now();
/// Asked before the upscaler that draws now is let go for it, under the chain's lock: whether there is room, counting the bytes that one gives back. If
/// not, this one is turned away for a while, and that one goes on
bool qssr_fits(uint32_t out_w, uint32_t out_h, uint64_t given_back);
const TemporalEngine* qssr_engine();
/// The device is to be made with VK_EXT_descriptor_buffer: it says where the driver put an image. Asked before there is a device
bool qssr_wants_descriptor_buffer();
#else
inline bool qssr_base() { return false; }
inline void qssr_set_sharpness(int) {}
inline bool qssr_here() { return false; }
inline bool qssr_draws() { return false; }
inline QssrNow qssr_now() { return QssrNow::Gone; }
inline bool qssr_fits(uint32_t, uint32_t, uint64_t) { return false; }
inline const TemporalEngine* qssr_engine() { return nullptr; }
inline bool qssr_wants_descriptor_buffer() { return false; }
#endif

}  // namespace mkwvk
