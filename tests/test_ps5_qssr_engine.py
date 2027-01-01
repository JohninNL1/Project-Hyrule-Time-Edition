"""The base PS5's own upscaler in the frame chain (gpu/vk/vk_qssr_ps5.cpp), the real file with stand-ins for its stream (tests/test_ps5_qssr_stream.py),
the console's memory and Vulkan. It draws wherever the Upscaler row has FSR 4 and its module is in the title, unless RX_VK_QSSR=0 leaves it out; its commands go into the frame's own command buffer, in order; a block is not
used again while the GPU may still read it; a new history is asked for; the chain's numbers reach the module as the console runs proved them; and
whatever goes wrong, it steps aside for FSR 4, says why once and gives back what it took. Then the chain's side (gpu/vk/vk_temporal.cpp), from its text.

python -I -B tests/test_ps5_qssr_engine.py [--cxx clang++] [--headers DIR]
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_H = r"""
#pragma once
#include <vulkan/vulkan.h>
extern "C" {
typedef struct QssrBridge QssrBridge;
typedef enum { QSSR_BRIDGE_ROLE_OUTPUT, QSSR_BRIDGE_ROLE_COLOR, QSSR_BRIDGE_ROLE_MOTION, QSSR_BRIDGE_ROLE_DEPTH, QSSR_BRIDGE_ROLE_EXPOSURE, QSSR_BRIDGE_ROLE_MASK } QssrBridgeRole;
typedef struct QssrBridgeParams { uint32_t width, height, colorSpace; const char *modulePath; uint32_t reserved0, reserved1; } QssrBridgeParams;
typedef struct QssrBridgeImage { VkImage image; uint32_t width, height, role; } QssrBridgeImage;
typedef struct QssrBridgeRect { uint32_t x, y, width, height; } QssrBridgeRect;
typedef struct QssrBridgeFrame { const QssrBridgeImage *output, *color, *motion, *depth, *exposure, *mask; float preExposure; QssrBridgeRect renderRect;
  float jitterX, jitterY, motionVectorScaleX, motionVectorScaleY, motionVectorOffsetX, motionVectorOffsetY, nearZ, farZ; uint32_t perceptualEncoding,
  optionFlags, smallParticleMaskBitMask; float sharpness; } QssrBridgeFrame;
enum { QSSR_BRIDGE_ERR_INVALID_ARGUMENT = 0x7fff0001, QSSR_BRIDGE_ERR_MODULE_LOAD, QSSR_BRIDGE_ERR_MODULE_RESOLVE, QSSR_BRIDGE_ERR_MODULE_INIT,
       QSSR_BRIDGE_ERR_CONTEXT_REQUIREMENT, QSSR_BRIDGE_ERR_DIRECT_MEMORY, QSSR_BRIDGE_ERR_CONTEXT_CREATE, QSSR_BRIDGE_ERR_VULKAN,
       QSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT, QSSR_BRIDGE_ERR_DISPATCH_FAILED, QSSR_BRIDGE_ERR_SUBMIT_FAILED, QSSR_BRIDGE_ERR_MARKER_TIMEOUT,
       QSSR_BRIDGE_ERR_OUT_OF_MEMORY };
}
"""
PROGRAM = r"""
#include "vk_internal.h"
#include "vk_qssr_ps5.h"
#include "vk_menu.h"
#include "vk_temporal.h"
#include "qssr_stream.h"
#include "qssr_vulkan_export.h"
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#define CHECK(x) ((x) ? void() : (std::printf("line %d: %s\n", __LINE__, #x), std::exit(1)))
using namespace mkwvk;
namespace qs = qssr_stream;

struct QssrBridge { uint32_t w, h; };
static std::vector<QssrBridge*> alive;
static int32_t create_rc, emit_rc, export_rc;
static uint32_t refused;   // (the options with which a frame is refused)
static int asked;
static uint64_t frame_no = 100, room = 4ull << 30, taken_words, marked;
static bool hook = true;
static std::string said;
static std::vector<std::pair<uint64_t, std::function<void()>>> later;
static std::map<const uint32_t*, uint64_t> under_way;   // (a block and the frame it was written in: the GPU is done with it 4 frames on)
struct Emit { QssrBridgeFrame f; const uint32_t* block; bool fresh; };
static std::vector<Emit> emits;
static std::vector<uint32_t> recorded;
static int blocks_alive, stubs, soon;
static uint32_t memory[64][64];
static uint32_t words[600];

namespace qssr_stream {
bool make_block(Block& b) { CHECK(blocks_alive < 64); b.words = memory[blocks_alive], b.physical = blocks_alive++; return true; }
void free_block(Block& b) { CHECK(!under_way.count(b.words)); blocks_alive--; b = {}; }
int32_t create(VkPhysicalDevice, VkDevice, VkQueue, uint32_t, const QssrBridgeParams& p, QssrBridge** out) {
    if (create_rc) return create_rc;
    alive.push_back(*out = new QssrBridge{p.width, p.height});
    return 0;
}
void destroy(QssrBridge* b) { CHECK(std::erase(alive, b) == 1); delete b; }
void defaults(QssrBridgeFrame& f, uint32_t w, uint32_t h) { f = {}; f.preExposure = 1, f.renderRect = {0, 0, w, h}, f.motionVectorScaleX = f.motionVectorScaleY = 1; }
uint64_t context_bytes(const QssrBridge* b) { return b ? 170655744 : 0; }
int32_t emit(QssrBridge* b, const QssrBridgeFrame& f, const Block& k, bool fresh, Frame& out) {
    CHECK(b == alive.back() && k.words && !under_way.count(k.words));
    asked++;
    if (emit_rc) return emit_rc;
    if (f.optionFlags & refused) return ERR_LAYOUT;
    emits.push_back({f, k.words, fresh});
    for (int i = 0; i < 100; i++) words[i * 6] = 0xc0047600, words[i * 6 + 1] = i;   // (SET_SH_REG, whole)
    out = {words, 600};
    under_way[k.words] = frame_no;
    return 0;
}
bool known(const Frame&) { return true; }
void mark(uint64_t a) { marked = a; }
uint64_t taken() { return taken_words; }
}
int32_t qssrExportImage(VkPhysicalDevice, VkDevice, const QssrExportImage* s, QssrBridgeImage* out, const char** why) {
    CHECK(s->layout == VK_IMAGE_LAYOUT_GENERAL && s->mipLevels == 1 && s->arrayLayers == 1 && s->samples == VK_SAMPLE_COUNT_1_BIT && s->view);
    CHECK(s->usage & (s->role == QSSR_BRIDGE_ROLE_OUTPUT ? VK_IMAGE_USAGE_STORAGE_BIT : VK_IMAGE_USAGE_SAMPLED_BIT));
    CHECK(s->width >= s->coverWidth && s->height >= s->coverHeight && s->coverWidth);
    *why = "the driver compresses this image";
    *out = {s->image, s->width, s->height, (uint32_t)s->role};
    return export_rc;
}
extern "C" uint64_t hos_ps5_direct_room(void) { return room; }
extern "C" int hos_ps5_console_model(void) {
    const char* m = getenv("T_MODEL");
    return m && !strcmp(m, "pro") ? 2 : m && !strcmp(m, "unknown") ? 0 : 1;
}
static VKAPI_ATTR void VKAPI_CALL update(VkCommandBuffer c, VkBuffer b, VkDeviceSize at, VkDeviceSize n, const void* data) {
    CHECK(c == (VkCommandBuffer)7 && b == (VkBuffer)8 && at == 0 && n < 1024 && n % 4 == 0);
    if (hook && marked == 0x55000) taken_words += n / 4;
    recorded.insert(recorded.end(), (const uint32_t*)data, (const uint32_t*)data + n / 4);
}
static VKAPI_ATTR VkDeviceAddress VKAPI_CALL address(VkDevice, const VkBufferDeviceAddressInfo* i) { CHECK(i->buffer == (VkBuffer)8); return 0x55000; }
static VKAPI_ATTR void VKAPI_CALL nothing() {}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL device_proc(VkDevice, const char* name) {
    return getenv("T_NO_PROC") && !strcmp(name, getenv("T_NO_PROC")) ? nullptr : (PFN_vkVoidFunction)nothing;
}
namespace vkx {
PFN_vkGetDeviceProcAddr vkGetDeviceProcAddr = device_proc;
PFN_vkCmdUpdateBuffer vkCmdUpdateBuffer = update;
PFN_vkGetBufferDeviceAddress vkGetBufferDeviceAddress = address;
}
namespace mkwvk {
Device dev;
Options opts;
void fsr4_room_soon() { soon++; }
bool barrier_lean_on() { return false; }
std::atomic<bool> par_active{false};
std::atomic<uint64_t> work_epoch{0};
bool gprof_on() { return false; }
bool gprof_begin(VkCommandBuffer) { return false; }
void gprof_end(VkCommandBuffer, const std::string&, int, uint64_t) {}
uint64_t texture_frame_no() { return frame_no; }
void temporal_later(std::function<void()> f) { later.push_back({frame_no, std::move(f)}); }
bool create_device_buffer(uint64_t n, VkBufferUsageFlags u, VkBuffer& b, VmaAllocation&, bool) {
    CHECK(n >= 1024 && (u & VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT) && (u & VK_BUFFER_USAGE_TRANSFER_DST_BIT));
    b = (VkBuffer)8, stubs++;
    return true;
}
void logf(const char* f, ...) { char b[600]; va_list a; va_start(a, f); vsnprintf(b, sizeof b, f, a); va_end(a); said += b; said += '\n'; }
}
static void next_frame() {   // (what is let go is freed a few frames on, as the chain does)
    frame_no++;
    std::erase_if(under_way, [](const auto& b) { return frame_no - b.second > 4; });
    for (size_t i = 0; i < later.size();)
        if (frame_no - later[i].first > 4) {
            auto f = std::move(later[i].second);
            later.erase(later.begin() + i);
            f();
        } else i++;
}
static TemporalFrame frame(uint32_t rw, uint32_t rh, uint32_t ow, uint32_t oh) {
    TemporalFrame f;
    f.color = {(VkImage)1, (VkImageView)11, VK_FORMAT_R16G16B16A16_SFLOAT, rw, rh}, f.depth = {(VkImage)2, (VkImageView)12, VK_FORMAT_R32_SFLOAT, rw, rh};
    f.motion = {(VkImage)3, (VkImageView)13, VK_FORMAT_R16G16_SFLOAT, rw, rh}, f.output = {(VkImage)4, (VkImageView)14, VK_FORMAT_R16G16B16A16_SFLOAT, ow, oh};
    f.render_w = rw, f.render_h = rh, f.jitter[0] = 0.25f, f.jitter[1] = -0.375f, f.near_z = 10, f.far_z = 12000;
    // (near plane at 0: depth = far / (far - near) * (1 - near / z), and that in GL's -1 to 1)
    const float n = 10, r = 12000;
    f.projection[0] = 1, f.projection[5] = 1.7f, f.projection[10] = -(r + n) / (r - n), f.projection[11] = -2 * r * n / (r - n), f.projection[14] = -1;
    if (getenv("T_REVERSED")) f.projection[10] = (r + n) / (r - n), f.projection[11] = 2 * r * n / (r - n);
    return f;
}
int main() {
    dev.physical = (VkPhysicalDevice)1, dev.device = (VkDevice)2, dev.queue = (VkQueue)3, dev.vk12.bufferDeviceAddress = !getenv("T_NO_ADDRESS");
    const std::string mode = getenv("T_MODE") ? getenv("T_MODE") : "";
    CHECK(qssr_wants_descriptor_buffer() == (mode != "off" && mode != "absent"));
    if (mode == "off") {      // (RX_VK_QSSR=0: left out)
        CHECK(!qssr_here() && !qssr_draws() && said.empty() && alive.empty() && !stubs);
        return puts("OK"), 0;
    }
    if (mode == "alone") {    // (nothing chosen anywhere, no device yet, then one: it draws)
        dev.device = VK_NULL_HANDLE; CHECK(qssr_here() && !qssr_draws());
        dev.device = (VkDevice)2; CHECK(qssr_here() && qssr_draws() && qssr_now() == QssrNow::Ready && said.empty() && !stubs);
        return puts("OK"), 0;
    }
    if (mode == "absent") {
        CHECK(!qssr_here() && !qssr_draws() && !qssr_draws() && said.find("not in this title") != std::string::npos && said.find('\n') == said.size() - 1);
        return puts("OK"), 0;
    }
    if (mode == "pro") {      // (PS5 Pro: system PSSR, module and RX_VK_QSSR ignored)
        CHECK(qssr_here() && qssr_draws() && qssr_wants_descriptor_buffer() && alive.empty() && !stubs);
        const TemporalEngine& pe = *qssr_engine();
        CHECK(!strcmp(pe.short_name, "PSSR") && !strcmp(pe.name, "PS5 Pro PSSR") && pe.hdr && pe.hdr() && pe.retry && pe.plain_images);
        return puts("OK"), 0;
    }
    CHECK(qssr_draws());
    const TemporalEngine& e = *qssr_engine();
    CHECK(e.hdr && e.hdr() && !e.fsr_depth && e.retry && e.plain_images && !strcmp(e.short_name, "QSSR"));
    if (mode == "driver") {   // (the driver lacks something: FSR 4)
        CHECK(!e.start() && !qssr_draws() && said.find(getenv("T_WORD")) != std::string::npos);
        return puts("OK"), 0;
    }
    CHECK(e.start());
    uint32_t iw = 0, ih = 0;
    const char* why = nullptr;
    const VkCommandBuffer cmd = (VkCommandBuffer)7;
    const auto prepare = [&](uint32_t rw, uint32_t rh, uint32_t ow, uint32_t oh) { why = nullptr; return e.prepare(cmd, rw, rh, ow, oh, false, &iw, &ih, &why); };

    // before the first frame: the driver must have taken two words that do nothing as commands. Until then nothing is made
    hook = mode != "nohook";
    CHECK(prepare(1920, 1080, 3840, 2160) == 0 && why && alive.empty() && recorded.size() == 2 && recorded[0] >> 30 == 3 && (recorded[0] >> 8 & 255) == 0x10);
    if (!hook) {
        for (int i = 0; i < 40 && qssr_draws(); i++) next_frame(), CHECK(prepare(1920, 1080, 3840, 2160) == 0);
        CHECK(!qssr_draws() && alive.empty() && recorded.size() == 2 && said.find("commands") != std::string::npos);
        return puts("OK"), 0;
    }
    next_frame(), recorded.clear();
    if (mode == "create") {
        create_rc = (int32_t)strtoul(getenv("T_RC"), nullptr, 0);
        CHECK(prepare(1920, 1080, 3840, 2160) == 0 && !qssr_draws() && said.find(getenv("T_WORD")) != std::string::npos && said.find(getenv("T_RC")) != std::string::npos);
        return puts("OK"), 0;
    }
    if (mode == "room") {     // (no room: FSR 4 meanwhile, asked again 600 frames on, then twice as long, and this is not for good)
        room = 600ull << 20;
        CHECK(prepare(1920, 1080, 3840, 2160) == 0 && alive.empty() && !qssr_draws() && qssr_now() == QssrNow::NoRoom && qssr_here() && soon == 1);
        frame_no += 599; CHECK(!qssr_draws());
        frame_no += 1; CHECK(qssr_draws() && qssr_now() == QssrNow::Ready);
        CHECK(prepare(1920, 1080, 3840, 2160) == 0 && !qssr_draws());
        frame_no += 1199; CHECK(!qssr_draws());
        frame_no += 1; CHECK(qssr_draws());
        room = 2ull << 30;
        CHECK(prepare(1920, 1080, 3840, 2160) == 2 && alive.size() == 1);
        room = 300ull << 20;                                 // (another size: its own memory is on its way back, which is no want of memory)
        CHECK(prepare(1707, 960, 2560, 1440) == 0 && qssr_draws() && soon == 2);
        for (int i = 0; i < 8; i++) next_frame();
        CHECK(alive.empty());
        room = 460ull << 20;
        CHECK(prepare(1707, 960, 2560, 1440) == 2 && alive.size() == 1 && soon == 2);
        return puts("OK"), 0;
    }
    if (mode == "after") {    // (after another upscaler: asked before that one lets its memory go, which then counts as free)
        const uint64_t MB = 1ull << 20;
        room = 300 * MB;
        CHECK(!qssr_fits(3840, 2160, 254 * MB) && !qssr_draws() && qssr_now() == QssrNow::NoRoom && said.find("no room") != std::string::npos && !soon);
        frame_no += 600; CHECK(qssr_draws());
        room = 200 * MB;      // (it fits, but what was let go is not there yet: a few frames, not 600)
        CHECK(qssr_fits(3840, 2160, 600 * MB) && qssr_draws());
        for (int i = 0; i < 10; i++) CHECK(prepare(1920, 1080, 3840, 2160) == 0 && why && alive.empty() && qssr_draws()), next_frame();
        room = 420 * MB;      // (the console's figure is up to 200 ms old: enough for it is enough now, the 512 MB beside it come back too)
        CHECK(prepare(1920, 1080, 3840, 2160) == 2 && alive.size() == 1);
        CHECK(qssr_fits(3840, 2160, 0) && prepare(1920, 1080, 3840, 2160) == 1);   // (its own is there: nothing to ask)
        e.release();
        for (int i = 0; i < 8; i++) next_frame();
        room = 200 * MB;
        CHECK(alive.empty() && qssr_fits(3840, 2160, 600 * MB));
        int waited = 0;
        while (qssr_draws() && waited < 100) CHECK(prepare(1920, 1080, 3840, 2160) == 0), next_frame(), waited++;
        CHECK(waited >= 25 && waited <= 40 && qssr_now() == QssrNow::NoRoom && soon == 1);   // (it never came: FSR 4 is back at once)
        return puts("OK"), 0;
    }
    CHECK(prepare(700, 400, 3840, 2160) == 0 && alive.empty() && qssr_draws());        // (more than 5 times: the module refuses it)
    CHECK(prepare(1920, 1080, 3840, 2160) == 2 && iw == 1920 && ih == 1080 && alive.size() == 1);
    CHECK(prepare(1920, 1080, 3840, 2160) == 1 && prepare(1280, 720, 3840, 2160) == 1 && alive.size() == 1);   // (another 3D size: the same context)

    TemporalFrame f = frame(1920, 1080, 3840, 2160);
    if (mode == "reversed") {   // (depth it was not tested with: not guessed at)
        for (int i = 0; i < 3; i++) CHECK(!e.evaluate(cmd, f)), next_frame();
        CHECK(emits.empty() && recorded.empty() && !qssr_draws() && said.find("depth") != std::string::npos);
        return puts("OK"), 0;
    }
    if (mode == "emit" || mode == "export") {   // (one bad frame is a bad frame; three in a row and FSR 4 draws)
        int32_t& rc = mode == "emit" ? emit_rc : export_rc;
        rc = (int32_t)0x8a8a0002; CHECK(!e.evaluate(cmd, f) && !e.evaluate(cmd, f) && qssr_draws());
        rc = 0; CHECK(e.evaluate(cmd, f) && emits.back().f.optionFlags == 10);   // (and nothing was left out for it)
        next_frame(), recorded.clear();
        rc = (int32_t)0x8a8a0002; CHECK(!e.evaluate(cmd, f) && !e.evaluate(cmd, f) && qssr_draws() && !e.evaluate(cmd, f) && !qssr_draws());
        CHECK(qssr_here() && qssr_now() == QssrNow::Gone);   // (the row stays and says so)
        CHECK(recorded.empty() && said.find("0x8a8a0002") != std::string::npos && said.find("FSR 4") != std::string::npos);
        CHECK(soon == 1);                                    // (its memory goes back by itself, and FSR 4 looks for it)
        for (int i = 0; i < 8; i++) next_frame();
        CHECK(alive.empty() && blocks_alive == 0);
        return puts("OK"), 0;
    }
    if (mode == "effects") {   // (an effect it will not do is left out, from that frame on and without a frame lost; the other one, and QSSR itself, stay)
        refused = atoi(getenv("T_REFUSED"));
        const uint32_t left = 10 & ~refused;
        CHECK(e.evaluate(cmd, f) && qssr_draws() && emits.size() == 1);
        CHECK(emits[0].f.optionFlags == left && emits[0].f.sharpness == (left & 8 ? 0.2f : 0.f) && emits[0].fresh);
        CHECK(said.find("FSR 4 draws from now on") == std::string::npos && said.find("declined") != std::string::npos);
        const int before = asked;
        for (int i = 0; i < 5; i++) next_frame(), CHECK(e.evaluate(cmd, f) && emits.back().f.optionFlags == left && !emits.back().fresh);
        CHECK(asked == before + 5 && qssr_draws() && blocks_alive <= 6);   // (not asked for again with every frame)
        return puts("OK"), 0;
    }
    if (mode == "odd") {   // (a frame between two sizes, 3573x2010 on a console as the 3D went from 92 % to the whole picture: not one it has. That frame goes without, no more)
        create_rc = (int32_t)0x7fff0005;
        for (int i = 0; i < 7; i++) CHECK(prepare(3573, 2010, 3573, 2010) == 0 && why && qssr_draws() && alive.size() == 1), next_frame();
        CHECK(prepare(1920, 1080, 3840, 2160) == 1 && alive.size() == 1 && qssr_draws());   // (the one it had draws on, not made again)
        for (int i = 0; i < 7; i++) CHECK(prepare(3573, 2010, 3573, 2010) == 0 && qssr_draws()), next_frame();   // (counted anew)
        CHECK(said.find("FSR 4 draws from now on") == std::string::npos);
        CHECK(prepare(3573, 2010, 3573, 2010) == 0 && !qssr_draws() && qssr_now() == QssrNow::Gone && said.find("0x7fff0005") != std::string::npos);   // (a size that stays is asked for, and its no is a no)
        return puts("OK"), 0;
    }
    if (mode == "other") {   // (a size of its own that stays, and that the module takes)
        for (int i = 0; i < 7; i++) CHECK(prepare(1600, 900, 3200, 1800) == 0 && alive.size() == 1), next_frame();
        CHECK(prepare(1600, 900, 3200, 1800) == 2 && prepare(1600, 900, 3200, 1800) == 1 && qssr_draws());
        return puts("OK"), 0;
    }
    if (mode == "options") {   // (QSSR's own settings by hand: only the two it takes, and its sharpening from 0 to 1)
        f.reset = true;
        CHECK(e.evaluate(cmd, f) && emits.size() == 1 && emits[0].f.optionFlags == (uint32_t)atoi(getenv("T_FLAGS")));
        CHECK(std::fabs(emits[0].f.sharpness - (float)atof(getenv("T_SHARP"))) < 1e-5f);
        return puts("OK"), 0;
    }
    f.reset = true;
    CHECK(e.evaluate(cmd, f) && emits.size() == 1);
    CHECK(recorded.size() == 600 && !memcmp(recorded.data(), words, sizeof words));    // (all of it, in order, in this command buffer)
    {
        const QssrBridgeFrame& q = emits[0].f;
        CHECK(emits[0].fresh && q.jitterX == 0.25f && q.jitterY == -0.375f && q.motionVectorScaleX == 1 && q.motionVectorScaleY == 1 && q.preExposure == 1);
        CHECK(q.renderRect.x == 0 && q.renderRect.y == 0 && q.renderRect.width == 1920 && q.renderRect.height == 1080);
        CHECK(q.nearZ == 10 && q.farZ == 12000 && !q.exposure && !q.mask && !q.perceptualEncoding && q.optionFlags == 10 && q.sharpness == 0.2f);
    }
    f.reset = false, f.far_z = INFINITY;
    next_frame(), CHECK(e.evaluate(cmd, f) && !emits[1].fresh && emits[1].f.farZ > 10 && std::isfinite(emits[1].f.farZ) && emits[1].block != emits[0].block);
    for (int i = 0; i < 40; i++) next_frame(), CHECK(e.evaluate(cmd, f));              // (emit checks that no block under way is written)
    CHECK(blocks_alive >= 5 && blocks_alive <= 12 && e.memory() >= 170655744);

    for (int pct = 0; pct <= 60; pct += 10) {
        qssr_set_sharpness(pct);
        next_frame();
        CHECK(e.evaluate(cmd, f));
        CHECK(emits.back().f.optionFlags == (pct ? 10u : 2u));
        CHECK(std::fabs(emits.back().f.sharpness - pct / 100.0f) < 1e-5f);
    }
    f.particle_mask = {(VkImage)5, (VkImageView)15, VK_FORMAT_R8_UNORM, f.render_w, f.render_h};
    next_frame();
    CHECK(e.evaluate(cmd, f) && emits.back().f.mask && emits.back().f.smallParticleMaskBitMask == 0x80);
    f.particle_mask = {};
    next_frame();
    CHECK(e.evaluate(cmd, f) && !emits.back().f.mask && !emits.back().f.smallParticleMaskBitMask);

    // another output: a new context, the old one kept until the GPU is done with it
    CHECK(prepare(1707, 960, 2560, 1440) == 2 && alive.size() == 2);
    for (int i = 0; i < 8; i++) next_frame();
    CHECK(alive.size() == 1 && alive[0]->w == 2560);
    e.release();
    CHECK(alive.size() == 1);
    for (int i = 0; i < 8; i++) next_frame();
    CHECK(alive.empty() && blocks_alive == 0 && qssr_draws());
    CHECK(prepare(1707, 960, 2560, 1440) == 2);                                       // (and it comes back)
    CHECK(prepare(3840, 2160, 7680, 4320) == 0);                                      // (more than its largest)
    puts("OK");
}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default=os.environ.get("CXX", "clang++"))
    ap.add_argument("--headers", default=str(ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"))
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        module = d / "app0/psml/libScePsmlMfsr2b.prx"
        (d / "qssr_vulkan_bridge.h").write_text(BRIDGE_H)
        (d / "t.cpp").write_text(PROGRAM)
        flags = ["-std=c++20", "-O1", "-w", "-fno-pie", "-mcx16", "-DVK_NO_PROTOTYPES", "-D_GNU_SOURCE", "-DHOOKSHOT_QSSR", "-DQSSR_TEST", f'-DQSSR_MODULE="{module}"',
                 "-I", str(d), "-I", str(ROOT / "gpu/vk"), "-I", str(ROOT / "host/posix"), "-I", str(ROOT / "gpu/compat"), "-I", a.headers]
        jobs = [subprocess.Popen([a.cxx, *flags, "-c", str(s), "-o", str(d / (s.stem + ".o"))]) for s in (d / "t.cpp", ROOT / "gpu/vk/vk_qssr_ps5.cpp")]
        assert all([j.wait() == 0 for j in jobs])
        # (the recorder names every Vulkan command; it is off here and calls none but the update)
        subprocess.run([a.cxx, "-no-pie", "-Wl,--unresolved-symbols=ignore-all", str(d / "t.o"), str(d / "vk_qssr_ps5.o"), "-o", str(d / "t")], check=True)

        def run(mode, asked="1", **env):
            e = {k: v for k, v in os.environ.items() if k != "RX_VK_QSSR"}
            r = subprocess.run([str(d / "t")], env=dict(e, T_MODE=mode, **({} if asked is None else {"RX_VK_QSSR": asked}), **env),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            assert r.stdout.strip() == "OK", (mode, asked, env, r.returncode, r.stdout[-600:])

        run("absent")
        run("pro", "0", T_MODEL="pro")
        module.parent.mkdir(parents=True)
        module.write_bytes(b"\x7fELF" + bytes(96))
        for value in ("0", "off"):
            run("off", value)
        for value in (None, ""):
            run("alone", value)
        run("")
        run("driver", T_NO_PROC="vkGetDescriptorEXT", T_WORD="vkGetDescriptorEXT")
        run("driver", T_NO_ADDRESS="1", T_WORD="buffer addresses")
        run("nohook")
        run("room")
        run("after")
        run("reversed", T_REVERSED="1")
        run("odd")
        run("other")
        run("options", T_FLAGS="10", T_SHARP="0.15", RX_VK_QSSR_OPTIONS="10", RX_VK_QSSR_SHARPNESS="15")
        run("options", T_FLAGS="2", T_SHARP="1", RX_VK_QSSR_OPTIONS="7", RX_VK_QSSR_SHARPNESS="400")
        run("emit")
        for left_out in ("2", "8", "10"):
            run("effects", T_REFUSED=left_out)
        run("export")
        run("create", T_RC="0x7fff0004", T_WORD="would not start")
        run("create", T_RC="0x8a8a0016", T_WORD="the bridge failed")

    # the chain: QSSR where the row has FSR 4 and nowhere else, in a slot of its own, and frame generation still gets its depth
    chain = (ROOT / "gpu/vk/vk_temporal.cpp").read_text()
    pick = chain[chain.index("int pick_mode(int& row, bool* by_qssr = nullptr) {"):chain.index("int temporal_mode() {")]
    assert re.search(r"if \(ur::is_fsr4\(v\) && qssr_draws\(\)\) \{\s*if \(by_qssr\) \*by_qssr = true;\s*return row = v;\s*\}", pick)
    assert pick.index("qssr_draws()") < pick.index("fsr4_ready(")   # (FSR 4 then takes no memory)
    assert re.search(r"ur::is_fsr4\(mode\) \? by_qssr \? 4 : 1", chain) and "Engine engines[5];" in chain
    assert re.search(r"publish_temporal\(", chain) and "fi_depth" in chain
    main_cpp = (ROOT / "gpu/vk/vk_main.cpp").read_text()
    assert re.search(r"if \(fsr4_wants_descriptor_buffer\(\) \|\| qssr_wants_descriptor_buffer\(\)\)", main_cpp)
    # one answer for the whole frame: the row is stepped on another thread
    draw = chain[chain.index("bool temporal_upscale(VkCommandBuffer cmd"):]
    assert "pick_mode(row, &by_qssr)" in draw[:900] and "engine_of(mode, by_qssr)" in draw and "engine_of(mode)" not in draw
    # room for it is asked before the upscaler that draws is let go; without room that one goes on, in the same frame
    ask = draw.index("!qssr_fits(ow_asked, oh_asked, s.drawing->memory())")
    assert ask < draw.index("Engine& engine = engine_of(mode, by_qssr);") < draw.index("s.drawing->release();")
    assert re.search(r"by_qssr = false;\s*mode = pick_mode\(row, &by_qssr\);", draw[ask:ask + 500])
    # no memory for the turned depth: that frame is upscaled all the same, and only the made frame goes without
    assert re.search(r"!make_image\(cmd, s\.fi_depth,[^;]*\)\) fi_depth = has_fsr_cam = false;", chain)
    prep = draw[draw.index("const auto prep ="):draw.index("const int actors =")]
    assert prep.count("prep();") == 1 and prep.count("vkCmdDispatch(") == 1 and prep.count("full_barrier(cmd)") == 2
    assert "fi_depth ? s.fi_depth.view : s.depth.view" in prep and "fi_depth ? 16 : 0" in draw
    assert "const int pct = base_native ? 0 : up_sharpen_pct();" in draw
    shader = (ROOT / "gpu/vk/shaders/dlss_prep.comp").read_text()
    assert "if ((pc.flags & 16) != 0) imageStore(fi_depth, g, vec4(1.0 - d));" in shader
    assert "imageStore(depth, g, vec4((pc.flags & 8) != 0 ? 1.0 - d : d));" in shader
    # the row stepped back to FSR 4: QSSR's memory is let go at once, and FSR 4 looks for it
    step = chain[chain.index("void temporal_reset_failure() {"):chain.index("void temporal_idle() {")]
    assert re.search(r"if \(s\.drawing && s\.drawing == qssr_engine\(\) && !qssr_draws\(\)\) \{[^}]*s\.drawing->release\(\);[^}]*s\.drawing = nullptr;[^}]*fsr4_room_soon\(\);", step)
    # and nowhere else in the game but the menu's row
    users = sorted(p.name for folder in ("gpu", "host") for p in (ROOT / folder).rglob("*") if p.suffix in (".c", ".cpp", ".h")
                   and re.search("qssr", p.read_text(errors="replace"), re.I))
    host = (ROOT / "host/ps5/win32_ps5.c").read_text()
    submit = host[host.index("int32_t __wrap_sceAgcDriverSubmitDcb(void *description) {"):]
    assert "extern void qssrStreamSubmitting(const void *description) __attribute__((weak));" in host
    assert submit.index("if (qssrStreamSubmitting) qssrStreamSubmitting(description);") < submit.index("__real_sceAgcDriverSubmitDcb")
    assert users == ["between.h", "picture_mode.c", "ps5_console_policy.h", "ps5_picture_mode.h", "pssr_stream.h", "pssr_vulkan_bridge.cpp", "pssr_vulkan_bridge.h", "qssr_stream.cpp", "qssr_stream.h", "qssr_vulkan_export.cpp", "qssr_vulkan_export.h", "session.cpp", "vk_main.cpp", "vk_menu.cpp", "vk_qssr_loader.h",
                     "vk_qssr_ps5.cpp", "vk_qssr_ps5.h", "vk_temporal.cpp", "vk_temporal.h", "win32_ps5.c"], users
    print("PASS: QSSR draws where its module is, in the frame's own command buffer, and steps aside for FSR 4 when anything is wrong")


if __name__ == "__main__":
    main()
