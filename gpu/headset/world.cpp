// SPDX-License-Identifier: GPL-3.0-or-later
// The world round the player, the renderer's part (world.h, world.comp). The game drew one wide picture from between the player's eyes: its
// depth is kept when the upscaler has read it, the picture itself before the game draws its HUD over it, and the HUD as a layer when the picture is
// presented: a set. Both eyes are made on the headset's thread, 60 times a second, for where the head is then: the game may be slower, or stand
// still for a moment. They are made of the world as it was between two of the newest sets (between.h, world.comp MOVE and LAND), so that it moves
// 60 times a second as well; HOS_HEADSET_BETWEEN=0: of the newest set as it is. A picture that was drawn with no head position (the title, a cutscene, a menu) is left to
// the large screen (present.cpp).
//
// The GPU does everything in the order it is sent, so nothing waits for anything here: an eye picture is sent while w.mu is held, so before any
// later command that writes a set, and only from a set whose own commands were sent (headset_world_show). Five sets: the
// three newest shown, which the eyes may be made from, one on its way to the screen, one being written.
#ifdef HYRULE_HEADSET
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <mutex>
#include <vector>

#include "../vk/vk_menu.h"
#include "../vk/vk_temporal.h"
#include "../vk/vk_texture.h"
#include "between.h"
#include "present.h"
#include "world.h"
#include "world_comp_spv.h"
#include "pass.h"   // (last: it counts the commands from here on)

extern "C" float hos_headset_lens(float* angle);   // (session.cpp)
extern "C" uint64_t hos_ps5_direct_room(void);   // (host/ps5/win32_ps5.c: the title's free direct memory)

namespace mkwvk {
namespace {

using headset_pass::Pass;
struct Image { VkImage image{}; VmaAllocation memory{}; VkImageView view{}; uint32_t w = 0, h = 0; VkFormat format = VK_FORMAT_UNDEFINED; };
struct Set {
    Image scene, nearness, motion, tile, layer;   // (the picture before its HUD, its depth and motion, and the HUD)
    headset::Sample sample;
    uint64_t frame = 0, arrived = 0;      // (which of the frames it is; since when the eyes may be made from it)
    bool moves = false;                   // (its motion leads to the frame before)
    std::atomic<bool> sent{false};        // (whole, and on its way to the screen: not to be written)
};
constexpr int kSets = 5, kShown = 3;
static_assert(sizeof(headset::Eyes) == 208);

struct World {
    std::mutex mu;                        // (the renderer's workers and the presenter)
    bool tried = false, failed = false, told = false;
    Pass near, tiles, hud, wipe, move, land, eyes;
    VkSampler point{}, smooth{};
    Set sets[kSets];
    Image after[2], fit;
    int k = 0;                            // (this frame's picture with its HUD; the frame before's at k ^ 1)
    int prev = -1;                        // (the set of the frame before; -1: there is none)
    int writing = 0;                      // (this frame's set)
    std::atomic<uint32_t> shown{0};       // (the newest shown, each a byte: its set + 1, the newest lowest; 0: the large screen)
    // between two of them (the headset's thread's, while it has mu; made by the renderer's)
    Image keys, near_then, between, tile_then;
    headset::Flow flow;
    headset::Pair pair;                   // (what it is making them from)
    uint64_t frames = 0, last_at = 0, made = 0, whole = 0, same = 0, behind = 0, arrived = 0, least = 0, most = 0;
    bool scene = false, picture = false;  // (this frame's depth and picture are kept)
    bool full = false;                    // (no set was free for this frame: the eyes go on with the one they have)
    const Texture* tex = nullptr;         // (the game's picture: read only while texture_alive finds it still there)
    VkImage image{};
    uint64_t gpu = 0, last_us = 0, drawn = 0, missed = 0, no_room = 0, no_set = 0, no_scene = 0, no_picture = 0, menu = 0, gone = 0;
    headset::Follow panel;
    struct Dead { uint64_t frame, value; Image image; };
    std::vector<Dead> dead;
} w;

int shown_at(uint32_t shown, int i) { return int(shown >> (8 * i) & 255u) - 1; }
bool is_shown(uint32_t shown, int set) {
    for (int i = 0; i < kShown; i++) if (shown_at(shown, i) == set) return true;
    return false;
}
uint64_t clock_us() { return uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now().time_since_epoch()).count()); }
bool between_on() {
    static const bool on = !std::getenv("HOS_HEADSET_BETWEEN") || std::atoi(std::getenv("HOS_HEADSET_BETWEEN")) != 0;
    return on && menu_vr_held() < 60;
}
void general(VkCommandBuffer cmd, VkImage image) {
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL, b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1, d.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}
void retire(Image& i) {   // (never at once: a command buffer on its way may use it)
    if (i.image) w.dead.push_back({texture_frame_no(), vk_retirement_value(), i});
    i = {};
}
void free_dead() {
    const uint64_t now = texture_frame_no(), done = w.dead.empty() ? 0 : vk_timeline_completed();
    for (size_t i = 0; i < w.dead.size();) {
        World::Dead& d = w.dead[i];
        if (now - d.frame <= 4 || !d.value || done < d.value) { i++; continue; }
        if (d.image.view) vkDestroyImageView(dev.device, d.image.view, nullptr);
        destroy_image(d.image.image, d.image.memory);
        d = w.dead.back(), w.dead.pop_back();
    }
}
/// i as asked: made, or made anew
bool image(VkCommandBuffer cmd, Image& i, uint32_t width, uint32_t height, VkFormat format, VkImageUsageFlags usage) {
    if (i.view && i.w == width && i.h == height && i.format == format) return true;
    retire(i);
    if (hos_ps5_direct_room() < 512ull << 20) return false;   // (the game's own needs first)
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = format, ci.extent = {width, height, 1}, ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT, ci.usage = usage;
    if (!create_image(ci, i.image, i.memory, false, true)) return i = {}, false;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vi.image = i.image, vi.viewType = VK_IMAGE_VIEW_TYPE_2D, vi.format = format, vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    if (vkCreateImageView(dev.device, &vi, nullptr, &i.view) != VK_SUCCESS) return destroy_image(i.image, i.memory), i = {}, false;
    i.w = width, i.h = height, i.format = format;
    general(cmd, i.image);
    return true;
}
constexpr VkImageUsageFlags kMade = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT, kCopied = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;

bool passes() {
    if (w.tried) return !w.failed;
    w.tried = true;
    w.point = headset_pass::sampler(VK_FILTER_NEAREST), w.smooth = headset_pass::sampler(VK_FILTER_LINEAR);
    w.failed = !w.point || !w.smooth || !headset_pass::make(w.near, "sisi", 20, kHeadsetNearSpv, sizeof kHeadsetNearSpv) ||
               !headset_pass::make(w.tiles, "si", 8, kHeadsetTilesSpv, sizeof kHeadsetTilesSpv) ||
               !headset_pass::make(w.hud, "ssssii", 12, kHeadsetHudSpv, sizeof kHeadsetHudSpv) ||
               !headset_pass::make(w.wipe, "i", 8, kHeadsetWipeSpv, sizeof kHeadsetWipeSpv) || !headset_pass::make(w.move, "ssi", 16, kHeadsetMoveSpv, sizeof kHeadsetMoveSpv) ||
               !headset_pass::make(w.land, "ssssiii", 12, kHeadsetLandSpv, sizeof kHeadsetLandSpv) ||
               !headset_pass::make(w.eyes, "ssssbss", sizeof(headset::Eyes), kHeadsetEyesSpv, sizeof kHeadsetEyesSpv);
    logf("vk: headset: the world round the player: its shaders %s", w.failed ? "were NOT made: the large screen alone" : "are made");
    return !w.failed;
}
void copy(VkCommandBuffer cmd, VkImage from, const Image& to) {
    const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {to.w, to.h, 1}};
    vkCmdCopyImage(cmd, from, VK_IMAGE_LAYOUT_GENERAL, to.image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
}
constexpr VkImageLayout kGeneral = VK_IMAGE_LAYOUT_GENERAL;

}   // namespace

bool headset_wanted() { return headset::active(); }
float headset_shape() {
    float angle;
    return headset::active() ? hos_headset_lens(&angle) : 0.f;
}

void headset_scene(VkCommandBuffer cmd, const TemporalFrame& f, const float projection[16], const float view_projection[16]) {
    if (!headset::active()) return;
    std::lock_guard lk(w.mu);
    w.scene = w.picture = w.full = false;
    w.frames++;
    headset::Sample sample;
    if (!headset::find(projection, view_projection, &sample)) { w.missed++; return; }
    if (!passes() || !f.depth.view || !f.render_w || !f.render_h) return;
    const uint32_t rw = f.render_w, rh = f.render_h;
    int i = 0;
    while (i < kSets && (w.sets[i].sent || is_shown(w.shown, i))) i++;   // (in this order: headset_world_show writes them the other way round)
    if (i == kSets) { w.no_set++, w.full = true; return; }
    if (w.prev == i) w.prev = -1;
    w.writing = i;
    Set& s = w.sets[i];
    s.sample = sample, s.frame = w.frames, s.moves = f.motion.view && !f.reset;
    full_barrier(cmd);   // (the upscaler's; and an earlier picture for the eyes, which read these)
    if (!image(cmd, s.nearness, rw, rh, VK_FORMAT_R32_SFLOAT, kMade) || !image(cmd, s.motion, rw, rh, VK_FORMAT_R16G16_SFLOAT, kMade) ||
        !image(cmd, s.tile, (rw + 31) / 32, (rh + 7) / 8, VK_FORMAT_R32_SFLOAT, kMade)) return;
    if (between_on() && !(image(cmd, w.keys, rw, rh, VK_FORMAT_R32_UINT, kMade) && image(cmd, w.near_then, rw, rh, VK_FORMAT_R32_SFLOAT, kMade) &&
                          image(cmd, w.between, rw, rh, VK_FORMAT_R16G16B16A16_SFLOAT, kMade) && image(cmd, w.tile_then, s.tile.w, s.tile.h, VK_FORMAT_R32_SFLOAT, kMade)))
        s.moves = false;   // (no memory for them: its picture as it is)
    // (the depth buffer holds a + b / metres, by the projection's third row; the game's has the near plane at 0: b < 0)
    const float a = .5f * (1.f - projection[10]), b = .5f * projection[11];
    if (!(std::fabs(b) > 1e-9f)) return;
    const struct { int32_t w, h; float from, times; int32_t moves; } near{int32_t(rw), int32_t(rh), f.depth_reversed ? 1.f - a : a, f.depth_reversed ? -1.f / b : 1.f / b, s.moves};
    headset_pass::run(cmd, w.near, {{w.point, f.depth.view}, {{}, s.nearness.view}, {w.point, s.moves ? f.motion.view : f.depth.view}, {{}, s.motion.view}}, kGeneral, &near, sizeof near, rw, rh);
    full_barrier(cmd);
    const int32_t size[2] = {int32_t(rw), int32_t(rh)};
    headset_pass::run(cmd, w.tiles, {{w.point, s.nearness.view}, {{}, s.tile.view}}, kGeneral, size, sizeof size, s.tile.w, s.tile.h);
    full_barrier(cmd);
    w.scene = true;
}

void headset_hud_before(VkCommandBuffer cmd, Texture* picture, uint32_t level) {
    if (!headset::active() || !picture || level || !picture->image || picture->samples != VK_SAMPLE_COUNT_1_BIT || picture->type != VK_IMAGE_TYPE_2D) return;
    std::lock_guard lk(w.mu);
    if (!w.scene) return;
    full_barrier(cmd);
    Image& i = w.sets[w.writing].scene;
    if (!image(cmd, i, picture->width, picture->height, picture->format, kCopied)) return;
    copy(cmd, picture->image, i);
    full_barrier(cmd);   // (before the game draws its HUD over it)
    w.tex = picture, w.image = picture->image, w.gpu = picture->gpu;
    w.picture = true;
}

bool headset_world_next() {
    if (!headset::active()) return false;
    std::lock_guard lk(w.mu);
    return w.scene && w.picture && !menu_is_open() && texture_alive(w.gpu, w.tex, w.image);
}
int headset_world_record(VkCommandBuffer cmd) {
    std::lock_guard lk(w.mu);
    free_dead();
    const bool scene = std::exchange(w.scene, false), picture = std::exchange(w.picture, false);
    if (std::exchange(w.full, false)) return kHeadsetKeep;
    // (this program's own menu is drawn over the finished picture: the large screen has it)
    uint64_t* const why = !scene ? &w.no_scene : !picture ? &w.no_picture : menu_is_open() ? &w.menu : !texture_alive(w.gpu, w.tex, w.image) ? &w.gone : nullptr;
    if (scene && why && (*why)++ % 1200 == 0)
        logf("vk: headset: a head position, but the large screen: no picture before the HUD %llu, the menu open %llu, the picture gone %llu", (unsigned long long)w.no_picture,
             (unsigned long long)w.menu, (unsigned long long)w.gone);
    else if (why == &w.no_scene) w.no_scene++;
    if (why) return w.prev = -1, kHeadsetFlat;
    Set& s = w.sets[w.writing];
    const int k = w.k;
    const uint32_t pw = s.scene.w, ph = s.scene.h;
    full_barrier(cmd);   // (the game's last writes to its picture)
    const auto alike = [&](const Image& i) { return i.view && i.w == pw && i.h == ph && i.format == s.scene.format; };
    if (w.prev >= 0 && !(alike(w.sets[w.prev].scene) && alike(w.after[k]) && alike(w.after[k ^ 1]))) w.prev = -1;
    if (!image(cmd, w.after[k], pw, ph, s.scene.format, kCopied) || !image(cmd, w.fit, pw, ph, VK_FORMAT_R16G16B16A16_SFLOAT, kMade) ||
        !image(cmd, s.layer, pw, ph, VK_FORMAT_R8G8B8A8_UNORM, kMade)) {
        if (!w.no_room++) logf("vk: headset: no memory for the world round the player: the large screen");
        return w.prev = -1, kHeadsetFlat;
    }
    copy(cmd, w.image, w.after[k]);
    full_barrier(cmd);
    const Set& before = w.sets[w.prev >= 0 ? w.prev : w.writing];   // (no frame before: this one in its place, not read)
    const int32_t hud[3] = {int32_t(pw), int32_t(ph), w.prev >= 0 ? 1 : 0};
    headset_pass::run(cmd, w.hud, {{w.point, s.scene.view}, {w.point, w.after[k].view}, {w.point, before.scene.view}, {w.point, w.after[w.prev >= 0 ? k ^ 1 : k].view},
                                   {{}, w.fit.view}, {{}, s.layer.view}}, kGeneral, hud, sizeof hud, pw, ph);
    full_barrier(cmd);
    if (w.drawn++ % 1200 == 0)
        logf("vk: headset: the world round the player, picture %llu: %ux%u, its depth %ux%u (%llu without a head position, %llu with no set free)", (unsigned long long)w.drawn, pw, ph,
             s.nearness.w, s.nearness.h, (unsigned long long)w.missed, (unsigned long long)w.no_set);
    s.sent = true;
    w.k ^= 1;
    return w.prev = w.writing;
}

void headset_world_show(int set, bool shown) {
    // (without mu: the presenter may have the queue's lock here, and the renderer may take that one while it has mu. The set is never free
    // in between; and the ones before may be written again only with mu, so after the eyes made from them were sent)
    const bool one = set >= 0 && set < kSets;
    if (shown && one) w.sets[set].arrived = clock_us();
    if (shown) w.shown = one ? (w.shown << 8 | uint32_t(set + 1)) & 0xffffffu : 0;   // (kShown bytes; the presenter alone writes it)
    if (one) w.sets[set].sent = false;
}

std::mutex& headset_world_lock() { return w.mu; }
uint64_t headset_world_age(uint64_t now_us) {
    const uint32_t shown = w.shown;
    headset::Shown s[kShown];
    int n = 0;
    for (; n < kShown && shown_at(shown, n) >= 0; n++) {
        const Set& of = w.sets[shown_at(shown, n)];
        s[n] = {shown_at(shown, n), of.sample.at_us, of.arrived, false};
        if (n) {   // (whether the newer one's motion leads to this one, and both are as large as what is made between them)
            const Set& newer = w.sets[s[n - 1].set];
            s[n - 1].follows = newer.moves && newer.frame == of.frame + 1 && newer.nearness.w == of.nearness.w && newer.nearness.h == of.nearness.h && newer.nearness.w == w.near_then.w &&
                               newer.nearness.h == w.near_then.h && newer.scene.w == of.scene.w && newer.scene.h == of.scene.h;
        }
    }
    if (n && s[0].arrived != w.arrived) {   // (for the log: how far apart the game's pictures are)
        const uint64_t apart = n > 1 && s[0].at > s[1].at ? s[0].at - s[1].at : 0;
        if (apart) w.least = w.least ? std::min(w.least, apart) : apart, w.most = std::max(w.most, apart);
        w.arrived = s[0].arrived;
    }
    if (between_on()) w.pair = w.flow.choose(s, n, now_us);
    else w.pair = n ? headset::Pair{-1, s[0].set, 1, s[0].at} : headset::Pair{};
    return w.pair.to < 0 || !w.pair.at ? UINT64_MAX : now_us > w.pair.at ? now_us - w.pair.at : 0;
}
bool headset_world_eyes(VkCommandBuffer cmd, const headset::Tracking& now, const float look[4], float sharp, VkBuffer out, uint64_t bytes) {
    const Set& s = w.sets[w.pair.to];
    const bool made = w.pair.from >= 0;
    const Set& older = w.sets[made ? w.pair.from : w.pair.to];
    const uint64_t t = clock_us();
    w.panel.update(now.q[0], w.last_us && t > w.last_us ? std::min(float(t - w.last_us) * 1e-6f, .1f) : .016f);
    w.last_us = t;
    (made ? w.made : w.whole)++, w.same += w.pair.at == w.last_at, w.last_at = w.pair.at, w.behind += t > w.pair.at ? t - w.pair.at : 0;
    const int32_t rw = int32_t(s.nearness.w), rh = int32_t(s.nearness.h);
    if (made) {
        const auto then = [&] {   // (what one pass wrote, the next one reads)
            VkMemoryBarrier2 b{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
            b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT;
            b.srcAccessMask = VK_ACCESS_2_SHADER_WRITE_BIT, b.dstAccessMask = VK_ACCESS_2_SHADER_READ_BIT | VK_ACCESS_2_SHADER_WRITE_BIT;
            VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
            d.memoryBarrierCount = 1, d.pMemoryBarriers = &b;
            vkCmdPipelineBarrier2(cmd, &d);
        };
        const int32_t size[2] = {rw, rh};
        headset_pass::run(cmd, w.wipe, {{{}, w.keys.view}}, kGeneral, size, sizeof size, uint32_t(rw), uint32_t(rh));
        then();
        const float part = w.pair.part;
        struct { int32_t w, h; float by; int32_t newer; } move{rw, rh, 1 - part, 1};
        headset_pass::run(cmd, w.move, {{w.point, s.nearness.view}, {w.point, s.motion.view}, {{}, w.keys.view}}, kGeneral, &move, sizeof move, uint32_t(rw), uint32_t(rh));
        if (older.moves) {   // (the larger key stays, whichever comes first: no wait between the two)
            move.by = -part, move.newer = 0;
            headset_pass::run(cmd, w.move, {{w.point, older.nearness.view}, {w.point, older.motion.view}, {{}, w.keys.view}}, kGeneral, &move, sizeof move, uint32_t(rw), uint32_t(rh));
        }
        then();
        const struct { int32_t w, h; float part; } land{rw, rh, part};
        headset_pass::run(cmd, w.land, {{w.point, s.nearness.view}, {w.point, s.motion.view}, {w.point, older.nearness.view}, {w.point, older.motion.view}, {{}, w.keys.view},
                                        {{}, w.near_then.view}, {{}, w.between.view}}, kGeneral, &land, sizeof land, uint32_t(rw), uint32_t(rh));
        then();
        headset_pass::run(cmd, w.tiles, {{w.point, w.near_then.view}, {{}, w.tile_then.view}}, kGeneral, size, sizeof size, w.tile_then.w, w.tile_then.h);
        then();
    }
    headset::Eyes e = headset::eyes_of(made ? headset::mixed(older.sample.t, s.sample.t, w.pair.part) : s.sample.t, now, w.panel, float(s.scene.h) / float(s.scene.w), look, sharp,
                                       made ? w.pair.part : 1.f);
    headset::aim_seen(older.sample, s.sample, made ? w.pair.part : 1.f, e);
    e.size[0] = headset::kEyeW, e.size[1] = headset::kEyeH, e.render[0] = rw, e.render[1] = rh;
    headset_pass::run(cmd, w.eyes, {{w.smooth, s.scene.view}, {w.point, made ? w.near_then.view : s.nearness.view}, {w.point, made ? w.tile_then.view : s.tile.view}, {w.smooth, s.layer.view},
                                    {{}, {}, out, bytes}, {w.smooth, older.scene.view}, {w.point, made ? w.between.view : s.motion.view}},
                      kGeneral, &e, sizeof e, headset::kEyeW, headset::kEyeH / 2);   // (2x2 pixels at a time)
    return made;
}
void headset_world_report() {
    const uint64_t n = w.made + w.whole;
    if (n) logf("vk: headset: of %llu pictures %llu are between two of the game's, %llu one of its own, %llu the same as the one before; the world in them is %.0f ms behind (%.0f of them kept); "
                "the game's own %.1f to %.1f ms apart", (unsigned long long)n, (unsigned long long)w.made, (unsigned long long)w.whole, (unsigned long long)w.same, double(w.behind) / double(n) / 1000.,
                double(w.flow.lag) / 1000., double(w.least) / 1000., double(w.most) / 1000.);
    w.made = w.whole = w.same = w.behind = w.least = w.most = 0;
}

}   // namespace mkwvk
#endif
