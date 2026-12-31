// Frame interpolation (vk_framegen.cpp): made frames shown between the game's (in a window; RX_VK_FRAMEGEN=0: off).
#pragma once

#include "vk_internal.h"

namespace mkwvk {

struct Texture;

/// Made frames are shown: the Frame generation row, and on the console room for them on the screen (framegen_rules.h)
bool framegen_on();
/// Whether the screen has a refresh to spare for a made frame at the game's frame rate cap (framegen_rules.h; always, but on the console)
bool framegen_room();
/// Whether this present's made frame will be given the picture without its HUD (vk_framegen.cpp hud_scene): FSR 3.1's or Lossless
/// Scaling's frames at 2x. False with frame generation off: then framegen_hud_before does nothing
bool framegen_hud_wanted();
/// The game's gameplay upscale, or what stands in for it, has written picture's level (vk_draw.cpp; any replay thread; null: nothing).
/// The picture is copied here, before the game draws its HUD over it
void framegen_hud_before(VkCommandBuffer cmd, Texture* picture, uint32_t level);
/// Auto's frames are made from the scene's depth and motion (vk_framegen.cpp motion_frame): an upscaler of the temporal chain draws. False: from
/// the colour, or by who the Frame generation by row names
bool framegen_motion_wanted();
/// A frame's depth (reversed: 1 at the near plane) and motion (render pixels toward the frame before), w x h, just after the upscaler was given
/// them: kept for the present's made frames. view: fsr3_math.h Camera's device_to_view_depth. Any replay thread; nothing while not wanted
void framegen_keep_motion(VkCommandBuffer cmd, VkImageView depth, VkImageView motion, uint32_t w, uint32_t h, const float view[2], bool reset,
                          uint64_t frame, bool faded);
/// Replay/present owner only, after framegen_queue: release unused images after 120 idle presents.
/// recorded protects this present's set even if the menu changed during recording.
void framegen_idle(bool recorded);
/// Records the frame's processing into the present's recording (src: the window texture's view, sw x sh, the crop
/// x, y, w, h; native_pq: the encoding of that captured present); false when interpolation cannot run
/// (the present goes to the window as without it)
bool framegen_record(VkCommandBuffer cmd, VkImageView src, uint32_t sw, uint32_t sh, const int crop[4], bool native_pq, int64_t game_at = 0, int64_t game_wait = 0);
/// (hyrule) Who made the made frames of the sets shown lately (the last 64, about a second at 60): what the Insert menu's
/// Frame generation by row and the FPS counter name. None: none made (Off, nothing to blend from, none for half a second)
enum class FgMaker { None, BuiltIn, Dlss, Fsr3, Mihawk, Lossless };
FgMaker framegen_maker();
/// The first frame the last framegen_record made (null when it made none), w x h, GENERAL
VkImage framegen_made_image(uint32_t* w, uint32_t* h);
/// After that recording's submit (value): the display thread shows its frames
void framegen_queue(uint64_t value);
/// The window's present of an image (GENERAL, w x h; crop as above or null), vk_replay.cpp: the display thread's
bool present_image(VkImage src, uint32_t w, uint32_t h, const int crop[4], VkImageView view = VK_NULL_HANDLE, bool valid_guest = false);
/// (hyrule) Present ahead (vk_framegen.cpp display_main, #1702): while present_defer_into is set on a thread, present_image
/// submits the frame's copy into its swapchain image and stops there, with what present_commit needs to show it later. The
/// copy is then on the queue before the game's next frame, so its present at its time does not wait for that frame's rendering
struct PendingPresent {
    bool used = false;
    uint32_t index = 0;
    VkFence done = VK_NULL_HANDLE;           // (the copy's fence)
    VkSwapchainKHR swapchain = VK_NULL_HANDLE;
    uint64_t reflex_frame = ~0ull;           // (NVIDIA Reflex: the frame it shows, vk_reflex.h reflex_present_frame)
    uint64_t antilag_frame = ~0ull;          // (AMD Anti-Lag 2: the frame it shows, vk_antilag.h antilag_present_frame)
    uint64_t swapchain_generation = 0;
};
extern thread_local PendingPresent* present_defer_into;
bool present_commit(const PendingPresent& p);   // (false: not shown, nothing deferred or a swapchain made again since)
/// The Insert menu's output effects at dw x dh: window scaling/sharpness/sides, then the optional SDR CRT.
/// Returns null when Off or unavailable, leaving the existing direct-copy path. CRT runs after frame generation.
/// pq: src is Native HDR10, scaled in RGB10A2; the SDR CRT is bypassed, never applied to PQ codes.
VkImage framegen_scale(VkCommandBuffer cmd, VkImageView src, VkImage image, uint32_t sw, uint32_t sh, const int crop[4], uint32_t dw, uint32_t dh,
                       bool pq = false, uint32_t slot = UINT32_MAX, uint32_t phase = 0);
bool framegen_present_scaled(VkCommandBuffer cmd, VkImage image, VkImage destination, VkRect2D rect);
VkImageView framegen_scaled_view();   // final scale/CRT view for the existing HDR expansion
/// (hyrule) The HDR10 picture of src's crop at dw x dh (the Insert menu's HDR), GENERAL; null: none (the SDR picture then;
/// Native's scaled picture, else black: present_image).
/// pq: src is the game's own HDR10 picture (Native), its PQ codes as they are at 100% contrast, else graded and written again;
/// else the SDR picture, expanded
VkImage framegen_hdr(VkCommandBuffer cmd, VkImageView src, uint32_t sw, uint32_t sh, const int crop[4], uint32_t dw, uint32_t dh,
                     bool pq = false);
/// Each present: ultrawide's menus (the Insert menu's setting to the game's side, the sides blurred or black while a menu shows)
void wide_sides_tick();
/// Whether ultrawide's menu sides can show at all: Ultrawide with a margin and the Insert menu's setting on
bool wide_sides_possible();

} // namespace mkwvk
