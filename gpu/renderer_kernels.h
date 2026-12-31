// SPDX-License-Identifier: GPL-3.0-or-later
// The renderer's modules whose pipelines go into prepared/hyrule_kernels.pack, record "renderer" (gpu/vk/host_kernel.h). Each of these is at the
// end of its module's own source, in the PC tool's build alone (HYRULE_OFFLINE_DRIVER), and calls the functions the console calls, so a
// pipeline cannot be asked for there in one way and made here in another. true: every one of the module's was made.
//
// A module joins by calling host_kernel, by its function here, and by its source in nx2/fsr4_sets.py RENDERER.
//
// (Not named offline*.h: those are part of the guest programs' identity, nx2/offline_build_inputs.py, and a change here would make every
// prepared package stale.)
#pragma once

namespace mkwvk {

bool offline_make_temporal();      // (vk_temporal.cpp: the chain's inputs and outputs, sharpening, the actors' motion, the lens)
bool offline_make_fsr3_inputs();   // (vk_fsr3_inputs.cpp)
bool offline_make_fsr3();          // (vk_fsr3.cpp: FSR 3.1's upscaler)
bool offline_make_reactive();      // (vk_reactive.cpp)
bool offline_make_fsr1();          // (vk_fsr1.cpp: the present's spatial upscale)
bool offline_make_framegen();     // (vk_framegen.cpp: the renderer's own made frame, the HUD kept out, the present's scale)
bool offline_make_fsr3fi();       // (vk_fsr3fi.cpp: FSR 3.1's frame interpolation and its optical flow)
bool offline_make_meshfb();        // (vk_meshfb.cpp: the mesh fallback's count gate and the dealing of its records' buffer)
bool offline_make_taau();          // (vk_taau_upscale.cpp: the stand-in for the game's upscaling networks)
bool offline_make_passes();        // (vk_pass_kernels.cpp: the late pages' fix, the write-back's diff, the tree-shadow mask, the movies' upscale)
bool offline_make_texture();       // (vk_texture_kernels.cpp: the ASTC decoder, the BC encoders, the block-linear unswizzler)

struct OfflineKernels {
    const char* module;
    bool (*make)();
};
inline constexpr OfflineKernels kOfflineKernels[] = {
    {"temporal", offline_make_temporal},
    {"fsr3_inputs", offline_make_fsr3_inputs},
    {"fsr3", offline_make_fsr3},
    {"reactive", offline_make_reactive},
    {"fsr1", offline_make_fsr1},
    {"framegen", offline_make_framegen},
    {"fsr3fi", offline_make_fsr3fi},
    {"meshfb", offline_make_meshfb},
    {"taau", offline_make_taau},
    {"passes", offline_make_passes},
    {"texture", offline_make_texture},
};

} // namespace mkwvk
