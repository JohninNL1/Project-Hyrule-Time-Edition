// SPDX-License-Identifier: GPL-3.0-or-later
// The picture for the PS VR2 (present.h): the world round the player where the game drew one for the head (world.cpp), made here on the headset's
// own thread for each of its frames (paint); else the finished picture for the TV, with the menu and the loading screens on it, made half as
// large and drawn on a screen that stands still in front of the player (screen.comp), into a buffer the headset reads. The GPU writes the
// picture's number behind it: the headset's thread (session.cpp) shows only finished ones. Nothing here waits, and without somebody
// wearing a headset nothing is made: 112 MB of pictures, the first time only. HOS_HEADSET_SHARP=<0 to 100>: how much the world is sharpened where
// it is sharp (50; 0: not).
#ifdef HYRULE_HEADSET
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <thread>

#include "../vk/vk_internal.h"
#include "../vk/vk_menu.h"
#include "../vk/vk_paths.h"
#include "present.h"
#include "world.h"
#include "screen_comp_spv.h"

extern "C" uint64_t hos_ps5_direct_room(void);   // (host/ps5/win32_ps5.c: the title's free direct memory)

#include "pass.h"   // (last: it counts the commands from here on)

namespace mkwvk {
namespace {

constexpr uint64_t kEyesBytes = uint64_t(headset::kEyeW) * 2 * headset::kEyeH * 4;
constexpr uint64_t kRoomKept = 1024ull << 20;   // (left free for the game: the headset's own memory, 153 MB, comes out of it too)
constexpr uint32_t kImages = 16;

struct View { float q[2][4], eye[2][4], tangents[4], screen[4]; int32_t size[4]; };
static_assert(sizeof(View) == 112);

struct Out {
    bool tried = false, ok = false;
    VkBuffer eyes[headset::kBuffers]{}, marks{};
    VmaAllocation eyes_mem[headset::kBuffers]{}, marks_mem{};
    VkImage half{};
    VmaAllocation half_mem{};
    VkImageView view{};
    uint32_t w = 0, h = 0;
    VkFormat format = VK_FORMAT_UNDEFINED;
    VkSampler sampler{};
    headset_pass::Pass screen;
    uint64_t drawn = 0;
    // (by the display's image: what is the headset's when that is shown: a flat picture, or a set of the world's)
    struct { int slot = 0; uint64_t serial = 0; bool flat = false; int set = 0; } waiting[kImages];
} o;

VkFormat plain(VkFormat f) {   // (the stored values as they are)
    switch (f) {
    case VK_FORMAT_R8G8B8A8_SRGB: return VK_FORMAT_R8G8B8A8_UNORM;
    case VK_FORMAT_B8G8R8A8_SRGB: return VK_FORMAT_B8G8R8A8_UNORM;
    case VK_FORMAT_A8B8G8R8_SRGB_PACK32: return VK_FORMAT_A8B8G8R8_UNORM_PACK32;
    default: return f;
    }
}

bool make_pipe() {
    o.sampler = headset_pass::sampler(VK_FILTER_LINEAR);
    return o.sampler && headset_pass::make(o.screen, "sb", sizeof(View), kHeadsetScreenSpv, sizeof kHeadsetScreenSpv);
}

uint64_t paint(int slot, const headset::Tracking& now, const float look[4]);
void make_buffers() {   // (once: kept for the title's whole run)
    o.tried = true;
    VkSurfaceCapabilitiesKHR caps{};
    const bool readable = vkGetPhysicalDeviceSurfaceCapabilitiesKHR(dev.physical, dev.surface, &caps) == VK_SUCCESS &&
                          (caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
    const uint64_t room = hos_ps5_direct_room();
    void* at[headset::kBuffers]{};
    void* marks = nullptr;
    bool ok = readable && room >= kRoomKept + kEyesBytes * headset::kBuffers && make_pipe();
    for (int i = 0; ok && i < headset::kBuffers; i++) {
        ok = create_buffer(kEyesBytes, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT, true, o.eyes[i], o.eyes_mem[i], &at[i], true) &&
             at[i] && !(reinterpret_cast<uintptr_t>(at[i]) & 255);
        if (ok) std::memset(at[i], 0, kEyesBytes);
    }
    ok = ok && create_buffer(headset::kBuffers * 8, VK_BUFFER_USAGE_TRANSFER_DST_BIT, true, o.marks, o.marks_mem, &marks) && marks;
    if (ok) std::memset(marks, 0, headset::kBuffers * 8);
    o.ok = ok;
    logf("vk: headset: %d pictures of %dx%d for both eyes, %llu MB, %s (%llu MB free, the display's images %s)", headset::kBuffers, headset::kEyeW,
         headset::kEyeH, (unsigned long long)(kEyesBytes * headset::kBuffers >> 20), ok ? "made" : "NOT made", (unsigned long long)(room >> 20),
         readable ? "can be read" : "cannot be read");
    if (ok) headset::paint_with(paint);
    headset::give_buffers(ok ? at : nullptr, static_cast<const uint64_t*>(marks));
}

bool half_picture(uint32_t w, uint32_t h) {
    if (o.view && o.w == w && o.h == h && o.format == dev.swap_format) return true;
    if (o.view || o.half) {   // (another display mode: rare)
        vkDeviceWaitIdle(dev.device);
        if (o.view) vkDestroyImageView(dev.device, o.view, nullptr);
        if (o.half) destroy_image(o.half, o.half_mem);
        o.view = VK_NULL_HANDLE, o.half = VK_NULL_HANDLE;
    }
    o.w = w, o.h = h, o.format = dev.swap_format;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = o.format, ci.extent = {w, h, 1}, ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT, ci.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    if (plain(o.format) != o.format) ci.flags = VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT;
    if (!create_image(ci, o.half, o.half_mem, false, true)) return o.half = VK_NULL_HANDLE, false;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vi.image = o.half, vi.viewType = VK_IMAGE_VIEW_TYPE_2D, vi.format = plain(o.format), vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    return vkCreateImageView(dev.device, &vi, nullptr, &o.view) == VK_SUCCESS;
}

void to(VkCommandBuffer cmd, VkImage image, VkImageLayout from, VkImageLayout next) {
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.srcAccessMask = VK_ACCESS_2_MEMORY_WRITE_BIT, b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = from, b.newLayout = next, b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1, d.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}
void finish(VkCommandBuffer cmd, VkPipelineStageFlags2 stage, VkAccessFlags2 access) {
    VkMemoryBarrier2 b{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
    b.srcStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, b.srcAccessMask = VK_ACCESS_2_MEMORY_WRITE_BIT, b.dstStageMask = stage, b.dstAccessMask = access;
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.memoryBarrierCount = 1, d.pMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}

void screen_record(VkCommandBuffer cmd, const headset::Tracking& t, VkImage shown, uint32_t w, uint32_t h, VkBuffer eyes) {
    to(cmd, shown, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
    to(cmd, o.half, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    VkImageBlit bl{};
    bl.srcSubresource = bl.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    bl.srcOffsets[1] = {int32_t(w), int32_t(h), 1}, bl.dstOffsets[1] = {int32_t(o.w), int32_t(o.h), 1};
    vkCmdBlitImage(cmd, shown, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, o.half, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &bl, VK_FILTER_LINEAR);
    to(cmd, shown, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    to(cmd, o.half, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
    View v{};
    std::memcpy(v.q, t.q, sizeof v.q), std::memcpy(v.eye, t.eye, sizeof v.eye), std::memcpy(v.tangents, t.tangents, sizeof v.tangents);
    v.screen[0] = headset::kScreen.distance, v.screen[1] = headset::kScreen.half_w, v.screen[2] = headset::kScreen.half_w * float(h) / float(w);
    v.size[0] = headset::kEyeW, v.size[1] = headset::kEyeH;
    headset_pass::run(cmd, o.screen, {{o.sampler, o.view}, {{}, {}, eyes, kEyesBytes}}, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, &v, sizeof v, headset::kEyeW * 2, headset::kEyeH);
}

/// The picture in slot is whole: then its number, then both for the headset
uint64_t mark(VkCommandBuffer cmd, int slot) {
    finish(cmd, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT);
    const uint64_t serial = headset::next_number();
    vkCmdUpdateBuffer(cmd, o.marks, VkDeviceSize(slot) * 8, 8, &serial);
    finish(cmd, VK_PIPELINE_STAGE_2_HOST_BIT, VK_ACCESS_2_HOST_READ_BIT);
    return serial;
}

// ---- both eyes of the world, on the headset's thread
struct Times { double ms = 0; int n = 0; };
struct {
    bool tried = false, ok = false;
    struct { VkCommandPool pool{}; VkCommandBuffer cmd{}; bool timed = false; int kind = 0; } slots[headset::kBuffers];
    VkQueryPool times{};
    float sharp = .5f;
    // for the log
    Times times_of[4];   // (sharp where it looks, or everywhere; + 2: between two of the game's pictures)
    uint64_t made = 0, busy = 0, waited = 0;
} p;

bool paint_ready() {
    if (p.tried) return p.ok;
    p.tried = true;
    if (const char* e = getenv("HOS_HEADSET_SHARP"); e && *e) p.sharp = std::clamp(float(atof(e)) / 100.f, 0.f, 1.f);
    p.ok = true;
    for (int i = 1; i < headset::kBuffers; i++) {
        VkCommandPoolCreateInfo pi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        pi.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, pi.queueFamilyIndex = dev.queue_family;
        VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        ai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, ai.commandBufferCount = 1;
        p.ok = p.ok && vkCreateCommandPool(dev.device, &pi, nullptr, &p.slots[i].pool) == VK_SUCCESS;
        ai.commandPool = p.slots[i].pool;
        p.ok = p.ok && vkAllocateCommandBuffers(dev.device, &ai, &p.slots[i].cmd) == VK_SUCCESS;
    }
    VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
    qi.queryType = VK_QUERY_TYPE_TIMESTAMP, qi.queryCount = headset::kBuffers * 2;
    if (vkCreateQueryPool(dev.device, &qi, nullptr, &p.times) != VK_SUCCESS) p.times = VK_NULL_HANDLE;
    if (!p.ok) logf("vk: headset: no command buffers for the world round the player: black");
    return p.ok;
}
uint64_t clock_us() { return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

void paint_report() {
    const auto ms = [](int k) { return p.times_of[k].n ? p.times_of[k].ms / p.times_of[k].n : 0.; };
    logf("vk: headset: %llu pictures of the world for both eyes: on the graphics chip %.2f ms each, sharp where it looks (%d), %.2f sharp everywhere (%d); between two of the game's %.2f (%d) and "
         "%.2f (%d); %llu left out, the queue was taken; %.0f us of waiting for it each", (unsigned long long)p.made, ms(0), p.times_of[0].n, ms(1), p.times_of[1].n, ms(2), p.times_of[2].n, ms(3),
         p.times_of[3].n, (unsigned long long)p.busy, double(p.waited) / double(p.made));
    headset_world_report();
    for (Times& t : p.times_of) t = {};
    p.made = p.busy = p.waited = 0;
}

/// headset.h Paint. Its slot is free: the headset shows it no more, and the GPU wrote its number, the last thing its commands did
uint64_t paint(int slot, const headset::Tracking& now, const float look[4]) {
    if (!paint_ready()) return 0;
    rec::Direct direct;       // (its commands are its own: no wait for the recorder)
    rec::Settled settled;
    std::unique_lock queue(dev.present_mu, std::defer_lock);
    std::unique_lock world(headset_world_lock(), std::defer_lock);
    const uint64_t t0 = clock_us();
    while (std::try_lock(queue, world) != -1) {   // (tried, both: the renderer takes the second before the first)
        if (clock_us() - t0 > 4000) return p.busy++, 0;
        std::this_thread::sleep_for(std::chrono::microseconds(100));
    }
    const uint64_t t1 = clock_us(), age = headset_world_age(t1);
    if (age > 10000000) return 0;   // (no world, or none for so long that something is wrong: black)
    auto& s = p.slots[slot];
    if (uint64_t t[2]; s.timed && vkGetQueryPoolResults(dev.device, p.times, uint32_t(slot) * 2, 2, sizeof t, t, 8, VK_QUERY_RESULT_64_BIT) == VK_SUCCESS && t[1] > t[0]) {
        Times& to = p.times_of[s.kind];
        to.ms += double(t[1] - t[0]) * dev.props.limits.timestampPeriod / 1e6, to.n++;
    }
    VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    if (vkBeginCommandBuffer(s.cmd, &bi) != VK_SUCCESS) return 0;
    s.timed = p.times != VK_NULL_HANDLE;
    if (s.timed) vkCmdResetQueryPool(s.cmd, p.times, uint32_t(slot) * 2, 2);
    finish(s.cmd, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT);   // (the set, and what the slot held)
    if (s.timed) vkCmdWriteTimestamp2(s.cmd, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, p.times, uint32_t(slot) * 2);
    s.kind = (look[3] < 0 ? 1 : 0) + (headset_world_eyes(s.cmd, now, look, p.sharp, o.eyes[slot], kEyesBytes) ? 2 : 0);
    if (s.timed) vkCmdWriteTimestamp2(s.cmd, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, p.times, uint32_t(slot) * 2 + 1);
    const uint64_t serial = mark(s.cmd, slot);   // (the last: the slot is free from there)
    if (vkEndCommandBuffer(s.cmd) != VK_SUCCESS || !headset_send(s.cmd)) return s.timed = false, 0;
    p.waited += t1 - t0;
    if (++p.made == 600) paint_report();
    return serial;
}

}   // namespace

void headset_presented(uint32_t index, bool shown) {
    if (index >= kImages) return;
    const auto was = std::exchange(o.waiting[index], {});
    if (was.slot) headset::publish(was.slot, shown ? was.serial : 0);
    if (was.set) headset_world_show(was.set - 1, shown);
    else if (was.flat && shown) headset_world_show(kHeadsetFlat, true);
}

void headset_record(VkCommandBuffer cmd, VkImage shown, uint32_t w, uint32_t h, uint32_t index) {
    headset::start();
    menu_vr_tick();
    if (headset::wants_buffers() && !o.tried) make_buffers(), headset::arms_load((game_folder_path() + "hyrule_arms.bin").c_str());
    headset_presented(index, false);   // (one drawn for this image and never shown)
    if (!o.ok || index >= kImages || !shown || !w || !h) return;
    if (!headset::active()) return headset_world_show(kHeadsetFlat, true);
    if (headset::view_asked()) menu_vr_view_next();
    headset::first_person(menu_vr_view() != 0);
    headset::turning(float(menu_vr_turning()));
    headset::hands(menu_vr_gestures(), menu_is_open());
    const int set = headset_world_record(cmd);
    if (set == kHeadsetKeep) return;
    if (set >= 0) return void(o.waiting[index].set = set + 1);   // (its eyes: paint, below)
    o.waiting[index].flat = true;
    headset::Tracking t;
    const uint32_t hw = std::min(w, 1920u), hh = std::max(1u, uint32_t(uint64_t(h) * hw / w));
    if (!half_picture(hw, hh)) return;
    const int slot = headset::acquire(&t);
    if (slot < 0) return;
    screen_record(cmd, t, shown, w, h, o.eyes[slot]);
    const uint64_t serial = mark(cmd, slot);
    o.waiting[index].slot = slot, o.waiting[index].serial = serial;
    if (o.drawn++ % 1200 == 0) logf("vk: headset: flat picture %llu, %ux%u on the TV", (unsigned long long)o.drawn, w, h);
}

}   // namespace mkwvk
#endif
/// host/nn_vi.c, at each of the game's pictures
extern "C" int hos_headset_fps(void) { return headset::active() ? mkwvk::menu_vr_held() : 0; }
