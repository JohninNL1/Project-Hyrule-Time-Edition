// SPDX-License-Identifier: GPL-3.0-or-later
// The presenter's side of the PS VR2 (present.cpp): what goes to the TV is drawn for the headset too, when it asks for a picture.
// Include after the Vulkan headers. All calls under the presenter's own lock (vk_replay.cpp present_image_mu).
#pragma once
#include <cstdint>
#include <mutex>
namespace headset { struct Tracking; }
namespace mkwvk {
/// The picture in the display's image `index` is whole, in VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, and stays so
void headset_record(VkCommandBuffer cmd, VkImage shown, uint32_t w, uint32_t h, uint32_t index);
/// That image goes to the display now (shown), or never
void headset_presented(uint32_t index, bool shown);

// ---- the world round the player (world.cpp). The first four on the renderer's threads, as frame generation's (vk_framegen.h)
struct Texture;
struct TemporalFrame;
/// Whether anything of a frame is asked for: somebody wears the headset
bool headset_wanted();
/// How much wider than high the game's lens is for it; 0: not for it
float headset_shape();
/// The upscaler has just drawn: its depth and its camera (row major, clip = m * place)
void headset_scene(VkCommandBuffer cmd, const TemporalFrame& f, const float projection[16], const float view_projection[16]);
/// Its picture is in `picture` now, and the game has not drawn its HUD over it yet
void headset_hud_before(VkCommandBuffer cmd, Texture* picture, uint32_t level);
/// The presenter's. Whether the eyes get this frame as the world round the player, and so nothing of the TV's copy
bool headset_world_next();
/// This frame's set made whole (the HUD's layer), and which it is; or: the large screen, or: nothing new, the eyes keep theirs
constexpr int kHeadsetFlat = -1, kHeadsetKeep = -2;
int headset_world_record(VkCommandBuffer cmd);
/// Those commands were sent: the eyes are made from that set from now on (kHeadsetFlat: from none, the large screen is on). shown false: they never will be
void headset_world_show(int set, bool shown);
/// The headset's thread's, with this lock held from the first to the sending of the commands: how long ago it was in the world
/// they are to show (UINT64_MAX: there is none), and both eyes made of that; true: between two of the game's pictures
std::mutex& headset_world_lock();
uint64_t headset_world_age(uint64_t now_us);
bool headset_world_eyes(VkCommandBuffer cmd, const headset::Tracking& now, const float look[4], float sharp, VkBuffer eyes, uint64_t bytes);
/// For the log: what became of the pictures since the last time
void headset_world_report();
/// vk_menu.cpp's: where the player is, 0 behind Link, 1 at his eyes
int menu_vr_view();
/// How the right stick turns the player at his eyes: 0 in steps, else smoothly, so many degrees a second
int menu_vr_turning();
/// Whether the Sense controllers press buttons by what the player's hands do
bool menu_vr_gestures();
/// The other view from now on, and at the next start
void menu_vr_view_next();
/// The VR picture row's (host/ps5_vr_picture.h): the game's pictures a second while it is worn; under 60 others are made between them
int menu_vr_held();
/// The presenter's, for each of its pictures: what the 3D's size changes with it, when the headset is put on or taken off or another picture is chosen
void menu_vr_tick();
/// vk_replay.cpp's: this thread's reads of the game's uniform memory from addr on find these bytes for now, and not what is there (vk_draw.cpp own_arms); n 0: nothing of it any more
void ub_alter(uint64_t addr, const void* bytes, uint64_t n);
/// vk_replay.cpp's: cmd sent behind all that was sent before, by the thread that makes the submits (dev.present_mu held)
bool headset_send(VkCommandBuffer cmd);
}   // namespace mkwvk
