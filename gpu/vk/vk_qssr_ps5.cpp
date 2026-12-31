// SPDX-License-Identifier: GPL-3.0-or-later
// The base PS5's own upscaler (QSSR, sce::Psml::Mfsr2b) as one of the temporal upscaler's engines (vk_temporal.h). It draws
// wherever the Upscaler row has FSR 4 (qssr_draws; vk_temporal.cpp pick_mode), unless RX_VK_QSSR=0; the 3D's size, the jitter, the sharpening and the texture
// detail stay FSR 4's, which draws when this one cannot.
//
// The module is the owner's file in the title folder (ps5/qssr_assets.py). The calls into it are the shared bridge's (third_party/qssr), run by
// qssr_stream.cpp so that a frame's commands go into the replay's own command buffer: no submit and no wait. The images are the chain's own, each
// described by the driver itself (qssr_vulkan_export.cpp). It upscales and smooths edges; it makes no frames between frames.
//
// Whatever is not as it was in the console tests, FSR 4 draws instead: no module, a driver without the functions, words the driver did not take as
// commands, three failed frames in a row. No room for its memory (163 MB at 4K) is not for good: asked again 600 frames on.
#ifdef HOOKSHOT_QSSR

#include "vk_qssr_ps5.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <vector>

#include "fsr3_math.h"
#include "qssr_stream.h"
#include "qssr_vulkan_export.h"
#include "vk_fsr4.h"
#include "vk_gprof.h"
#include "vk_internal.h"
#include "vk_qssr_loader.h"
#include "vk_temporal.h"
#include "vk_texture.h"

#ifndef QSSR_MODULE
#define QSSR_MODULE "/app0/psml/libScePsmlMfsr2b.prx"
#endif

extern "C" uint64_t hos_ps5_direct_room(void);   // (host/ps5/win32_ps5.c: the title's free direct memory)

#include "vk_work.h"   // (after the others: the commands here count as work)

namespace mkwvk {

namespace qssr_vk {
#define QSSR_DEFINE(f) PFN_##f f;
QSSR_DEVICE_FUNCTIONS(QSSR_DEFINE)
#undef QSSR_DEFINE
}  // namespace qssr_vk

namespace {

namespace qs = qssr_stream;

constexpr uint64_t kRoomKept = 512ull << 20;   // (left free beside its memory: as for FSR 4)
constexpr uint64_t kRoomLeast = 128ull << 20;   // (while what the upscaler before it gave back is on its way: qssr_fits counted it)
constexpr uint64_t kRoomFrames = 600;          // (no room: asked again this many frames on, then twice as many each time, to 9600: FSR 4 starts anew after each)
constexpr uint64_t kGivenFrames = 30;          // (that long at most: freed once the GPU is done with it, and the console's figure is up to 200 ms old)
constexpr uint64_t kProofFrames = 30;          // (the driver has this long to take the first words)
constexpr int kBlocks = 12;                    // (frames under way; the chain frees what the GPU is done with after 4)
constexpr uint64_t kBlockBytes = 256ull << 10;
constexpr int kFailures = 3;                   // (in a row: then FSR 4 draws)
constexpr int kOddFrames = 8;                  // (an output size not tried on the console is asked for once it has stayed this long)

int env_qssr() {   // (RX_VK_QSSR=0: left out, FSR 4 draws)
    static const int v = [] {
        const char* e = getenv("RX_VK_QSSR");
        return !e || !*e ? -1 : atoi(e) != 0 ? 1 : 0;
    }();
    return v;
}

/// QSSR's own settings (RX_VK_QSSR_OPTIONS): 2, it measures how bright the scene is; 8, its own sharpening, RX_VK_QSSR_SHARPNESS percent of it. It refuses
/// 4, and 1 is for a depth the other way round (PS5_QSSRProbe): neither is passed on
struct Options {
    uint32_t bits = 0;
    float sharpness = 0.5f;
};
const Options& options() {
    static const Options v = [] {
        Options o;
        if (const char* e = getenv("RX_VK_QSSR_OPTIONS")) o.bits = (uint32_t)atoi(e) & (2u | 8u);
        if (const char* e = getenv("RX_VK_QSSR_SHARPNESS"); e && *e) o.sharpness = std::clamp((float)atoi(e) / 100.0f, 0.0f, 1.0f);
        return o;
    }();
    return v;
}

bool module_there() {   // (asked once: one look at a file's name)
    static const bool yes = [] {
        FILE* f = fopen(QSSR_MODULE, "rb");
        if (f) return fclose(f), true;
        logf("vk: Base PS5 QSSR: %s is not in this title (PS5_QSSR_PRX when it was built): FSR 4 draws", QSSR_MODULE);
        return false;
    }();
    return yes;
}

/// One output size's context in the module, and the memory its frames' commands were written to. Let go when no frame under way holds it
struct Context {
    QssrBridge* bridge = nullptr;
    uint32_t w = 0, h = 0;
    std::vector<qs::Block> idle;
    int blocks = 0;
    ~Context() {
        for (qs::Block& b : idle) qs::free_block(b);
        if (bridge) qs::destroy(bridge);
    }
};

struct State {                                    // (under the chain's lock, but for the two atomics)
    std::atomic<bool> gone{false};                // (it failed for good)
    std::atomic<uint64_t> wait_until{0};          // (no room: not asked again before this frame)
    uint64_t given_until = 0;                     // (before this frame, memory of the upscaler before it is on its way back)
    int short_times = 0;                          // (times turned away for it since it last drew)
    std::shared_ptr<Context> up;
    VkBuffer stub = VK_NULL_HANDLE;               // (the marked buffer: what is written to it becomes commands)
    VmaAllocation stub_memory = nullptr;
    uint64_t proof_frame = 0, proof_taken = 0;    // (when two words that do nothing went out, and the driver's count before them)
    bool proof_sent = false, proven = false;
    int failures = 0;
    uint32_t odd_w = 0, odd_h = 0;                // (the output size not tried on the console that came last, and for how many frames in a row)
    int odd_frames = 0;
    bool told = false;
};
State& st() {
    static State& s = *new State;   // (never destroyed: as the chain's own state)
    return s;
}

void let_go() {
    State& s = st();
    s.given_until = 0;
    if (!s.up) return;
    temporal_later([old = std::move(s.up)] {});   // (freed once the GPU is done with it)
    s.up.reset();
}

void give_up(const char* why) {
    st().gone.store(true, std::memory_order_relaxed);
    let_go();
    fsr4_room_soon();
    logf("vk: Base PS5 QSSR: %s: FSR 4 draws from now on", why);
}

const char* missing_function() {
#define QSSR_LOAD(f) \
    if (!(qssr_vk::f = (PFN_##f)vkGetDeviceProcAddr(dev.device, #f))) return #f;
    QSSR_DEVICE_FUNCTIONS(QSSR_LOAD)
#undef QSSR_LOAD
    return nullptr;
}

const char* reason(int32_t rc) {
    switch ((uint32_t)rc) {
    case QSSR_BRIDGE_ERR_MODULE_LOAD: return "the console's loader refused the module";
    case QSSR_BRIDGE_ERR_MODULE_RESOLVE: return "the module's functions were not found";
    case QSSR_BRIDGE_ERR_MODULE_INIT: return "the module would not start on this console";
    case QSSR_BRIDGE_ERR_CONTEXT_REQUIREMENT: return "the module did not say what memory it needs";
    case QSSR_BRIDGE_ERR_DIRECT_MEMORY: return "no memory for the module";
    case QSSR_BRIDGE_ERR_CONTEXT_CREATE: return "the module made no context";
    case QSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT: return "an image is not one it can read";
    case QSSR_BRIDGE_ERR_SUBMIT_FAILED: return "no memory for its commands";
    case QSSR_BRIDGE_ERR_OUT_OF_MEMORY: return "no memory for the bridge";
    case qs::ERR_LAYOUT: return "its commands are not those it was tested with";
    default: return "the bridge failed";
    }
}

uint64_t bytes_for(uint32_t w, uint32_t h) {   // (what the module asked for on the console, by output size)
    return w <= 1920 && h <= 1080 ? 0x2cc0000 : w <= 2560 && h <= 1440 ? 0x4b90000 : 0xa290000;
}

bool start() {
    State& s = st();
    char why[96] = "";
    if (const char* name = missing_function()) snprintf(why, sizeof why, "the driver has no %s", name);
    else if (!dev.vk12.bufferDeviceAddress || !vkGetBufferDeviceAddress) snprintf(why, sizeof why, "the driver gives no buffer addresses");
    else if (!create_device_buffer(1024, VK_BUFFER_USAGE_TRANSFER_DST_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT, s.stub, s.stub_memory))
        snprintf(why, sizeof why, "no memory for its marked buffer");
    if (why[0]) return give_up(why), false;
    VkBufferDeviceAddressInfo a{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
    a.buffer = s.stub;
    qs::mark(vkGetBufferDeviceAddress(dev.device, &a));
    return true;
}

/// Before anything of the module's is recorded: two words that do nothing, which the driver must have taken as commands. A driver that wrote them to the
/// marked buffer instead (a link without the hook) would leave the frame without its picture
bool proven(VkCommandBuffer cmd, const char** why) {
    State& s = st();
    if (s.proven) return true;
    *why = "QSSR's first words are on their way through the driver";
    if (!s.proof_sent) {
        const uint32_t nop[2] = {3u << 30 | qs::kNop << 8, 0};
        s.proof_taken = qs::taken(), s.proof_frame = texture_frame_no(), s.proof_sent = true;
        vkCmdUpdateBuffer(cmd, s.stub, 0, sizeof nop, nop);
        return false;
    }
    if (qs::taken() >= s.proof_taken + 2) return s.proven = true;
    if (texture_frame_no() - s.proof_frame > kProofFrames) give_up("the driver did not take its words as commands (the title's link)");
    return false;
}

uint64_t needs(uint32_t ow, uint32_t oh) { return bytes_for(ow, oh) + kBlocks * kBlockBytes; }

void no_room(uint64_t room, uint64_t need) {
    State& s = st();
    const uint64_t wait = kRoomFrames << std::min(s.short_times++, 4);
    s.wait_until.store(texture_frame_no() + wait, std::memory_order_relaxed);
    logf("vk: Base PS5 QSSR: %llu MB free, no room for its %llu MB now: FSR 4 draws, asked again in %llu frames", (unsigned long long)(room >> 20),
         (unsigned long long)(need >> 20), (unsigned long long)wait);
}

int prepare(VkCommandBuffer cmd, uint32_t rw, uint32_t rh, uint32_t ow, uint32_t oh, bool, uint32_t* in_w, uint32_t* in_h, const char** why) {
    State& s = st();
    *in_w = rw, *in_h = rh;
    if (!qssr_draws()) return *why = "QSSR does not draw now", 0;
    if (!proven(cmd, why)) return 0;
    if (ow > 3840 || oh > 2160) return *why = "no QSSR for an output this large", 0;
    if (rw > ow || rh > oh || rw * 5 < ow || rh * 5 < oh) return *why = "no QSSR from a 3D this small", 0;
    if (s.up && s.up->w == ow && s.up->h == oh) return s.odd_frames = 0, 1;
    // (a single frame between two sizes, as the 3D went from 92 % of the picture to all of it, was 3573x2010 on the console. The module has no such size, and
    // its no is for good: so such a size is only asked for if it stays, and what draws the others is not let go for it)
    if (!(ow == 1920 && oh == 1080) && !(ow == 2560 && oh == 1440) && !(ow == 3840 && oh == 2160)) {
        if (ow != s.odd_w || oh != s.odd_h) s.odd_w = ow, s.odd_h = oh, s.odd_frames = 0;
        if (++s.odd_frames < kOddFrames) return *why = "a frame between two sizes, which QSSR leaves out", 0;
    } else {
        s.odd_frames = 0;
    }
    const uint64_t need = needs(ow, oh), room = hos_ps5_direct_room();
    const bool given = texture_frame_no() < s.given_until;
    if (room < need + (given ? kRoomLeast : kRoomKept)) {
        if (given) return *why = "QSSR waits for the memory of the upscaler before it", 0;
        if (s.up) {   // (its own, for another size)
            let_go();
            s.given_until = texture_frame_no() + kGivenFrames;
            return *why = "QSSR waits for its own memory of another size", 0;
        }
        no_room(room, need);
        fsr4_room_soon();
        return *why = "no room for QSSR", 0;
    }
    let_go();
    s.short_times = 0;
    auto up = std::make_shared<Context>();
    const QssrBridgeParams params{ow, oh, 0, QSSR_MODULE, 0, 0};
    const int32_t rc = qs::create(dev.physical, dev.device, dev.queue, dev.queue_family, params, &up->bridge);
    if (rc != 0 || !up->bridge) {
        char text[128];
        snprintf(text, sizeof text, "%s (%#x)", reason(rc), (uint32_t)rc);
        give_up(text);
        return *why = "QSSR did not start", 0;
    }
    up->w = ow, up->h = oh;
    s.up = std::move(up);
    logf("vk: Base PS5 QSSR: ready for %ux%u, %llu MB of its own", ow, oh, (unsigned long long)(qs::context_bytes(s.up->bridge) >> 20));
    return 2;
}

/// One of the chain's images as the module takes it, by the driver's own description
int32_t shown(const TemporalImage& im, QssrBridgeRole role, uint32_t cover_w, uint32_t cover_h, QssrBridgeImage& out, const char** why) {
    QssrExportImage x{};
    x.image = im.image, x.view = im.view, x.format = im.format, x.width = im.width, x.height = im.height;
    x.mipLevels = x.arrayLayers = 1, x.samples = VK_SAMPLE_COUNT_1_BIT, x.tiling = VK_IMAGE_TILING_OPTIMAL;
    x.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;   // (vk_temporal.cpp make_image)
    x.layout = VK_IMAGE_LAYOUT_GENERAL, x.role = role, x.coverWidth = cover_w, x.coverHeight = cover_h;
    return qssrExportImage(dev.physical, dev.device, &x, &out, why);
}

/// 0, or what went wrong (*why). Nothing of the frame is recorded unless all of it is
int32_t draw(VkCommandBuffer cmd, const TemporalFrame& f, const char** why) {
    State& s = st();
    *why = "it is not ready";
    if (!s.up || f.output.width != s.up->w || f.output.height != s.up->h) return QSSR_BRIDGE_ERR_INVALID_ARGUMENT;
    // (the depth it was tested with has the near plane at 0. The other way round is another picture altogether: not guessed at)
    fsr3_math::Camera camera{};
    *why = "the scene's depth is not one it was tested with";
    if (f.depth_reversed || !fsr3_math::camera_from_projection(f.projection, camera) || !camera.flip_depth) return QSSR_BRIDGE_ERR_INVALID_ARGUMENT;

    QssrBridgeImage output{}, color{}, motion{}, depth{};
    const uint32_t rw = f.render_w, rh = f.render_h;
    int32_t rc = shown(f.output, QSSR_BRIDGE_ROLE_OUTPUT, s.up->w, s.up->h, output, why);
    if (rc == 0) rc = shown(f.color, QSSR_BRIDGE_ROLE_COLOR, rw, rh, color, why);
    if (rc == 0) rc = shown(f.motion, QSSR_BRIDGE_ROLE_MOTION, rw, rh, motion, why);
    if (rc == 0) rc = shown(f.depth, QSSR_BRIDGE_ROLE_DEPTH, rw, rh, depth, why);
    if (rc != 0) return rc;

    // (as proven on the console, PS5_QSSRProbe README: the jitter and the motion in render pixels as the chain has them, the motion towards the frame
    // before; linear light, not clamped)
    QssrBridgeFrame q;
    qs::defaults(q, s.up->w, s.up->h);
    q.output = &output, q.color = &color, q.motion = &motion, q.depth = &depth;
    q.renderRect = {0, 0, rw, rh};
    q.jitterX = f.jitter[0], q.jitterY = f.jitter[1];
    q.motionVectorScaleX = q.motionVectorScaleY = 1.0f;
    q.nearZ = f.near_z > 0.0f && std::isfinite(f.near_z) ? f.near_z : camera.near_plane;
    q.farZ = std::isfinite(f.far_z) && f.far_z > q.nearZ ? std::min(f.far_z, q.nearZ * 1e6f) : q.nearZ * 1e6f;   // (it takes no endless one)

    q.optionFlags = options().bits, q.sharpness = options().sharpness;

    qs::Block block;
    if (!s.up->idle.empty()) block = s.up->idle.back(), s.up->idle.pop_back();
    else if (*why = "no block for its commands"; s.up->blocks >= kBlocks || !qs::make_block(block)) return QSSR_BRIDGE_ERR_OUT_OF_MEMORY;
    else s.up->blocks++;
    // (RX_VK_QSSR_TIME=1: what this costs the renderer, every 600 frames: the module's commands made, and put into the frame)
    static const bool timed = getenv("RX_VK_QSSR_TIME") && atoi(getenv("RX_VK_QSSR_TIME")) != 0;
    using Clock = std::chrono::steady_clock;
    const Clock::time_point t0 = timed ? Clock::now() : Clock::time_point{};
    qs::Frame made;
    rc = qs::emit(s.up->bridge, q, block, f.reset, made);
    if (rc != 0) {
        s.up->idle.push_back(block);   // (never recorded)
        return *why = reason(rc), rc;
    }
    const Clock::time_point t1 = timed ? Clock::now() : Clock::time_point{};
    {
        // (the chain has a full barrier on both sides, and its next dispatch is of another pipeline than its last: what qssr_stream.h asks for)
        GprofSpan span(cmd, "qssr");
        qs::pieces(made, [&](const uint32_t* words, uint32_t count) { vkCmdUpdateBuffer(cmd, s.stub, 0, (VkDeviceSize)count * 4, words); });
    }
    if (timed) {
        static double make_us = 0, put_us = 0;
        static int frames = 0;
        make_us += std::chrono::duration<double, std::micro>(t1 - t0).count(), put_us += std::chrono::duration<double, std::micro>(Clock::now() - t1).count();
        if (++frames == 600) {
            logf("vk: Base PS5 QSSR, the renderer's time a frame: %.0f us its commands made (%u words), %.0f us put into the frame (RX_VK_QSSR_TIME)", make_us / frames, made.count,
                 put_us / frames);
            make_us = put_us = 0, frames = 0;
        }
    }
    temporal_later([up = s.up, block] { up->idle.push_back(block); });
    return 0;
}

bool evaluate(VkCommandBuffer cmd, const TemporalFrame& f) {
    State& s = st();
    const char* why = "";
    if (const int32_t rc = draw(cmd, f, &why)) {
        logf("vk: Base PS5 QSSR: a frame failed: %s (%#x)", why, (uint32_t)rc);
        if (++s.failures >= kFailures) give_up("three frames in a row failed");
        return false;
    }
    s.failures = 0;
    if (!s.told) {
        s.told = true;
        logf("vk: Base PS5 QSSR on the chain, in place of FSR 4: %ux%u -> %ux%u, jitter %+.3f %+.3f px of %u phases, near %.3f, far %.1f, options %u, sharpening %.2f", f.render_w,
             f.render_h, f.output.width, f.output.height, f.jitter[0], f.jitter[1], f.jitter_phases, f.near_z, f.far_z, options().bits, (double)options().sharpness);
    }
    return true;
}

uint64_t memory() {
    const State& s = st();
    return s.up ? qs::context_bytes(s.up->bridge) + (uint64_t)s.up->blocks * kBlockBytes : 0;
}

// (hdr: linear light, as FSR 4 is given. fsr_depth false: the depth as the game's projection writes it. retry: a failed frame is that frame's alone)
const TemporalEngine kEngine{.name = "Base PS5 QSSR", .short_name = "QSSR", .start = start, .prepare = prepare, .evaluate = evaluate, .release = let_go,
                             .memory = memory, .hdr = [] { return true; }, .retry = true, .plain_images = true};

}  // namespace

bool qssr_here() { return env_qssr() != 0 && module_there(); }
QssrNow qssr_now() {
    const State& s = st();
    if (s.gone.load(std::memory_order_relaxed)) return QssrNow::Gone;
    return texture_frame_no() < s.wait_until.load(std::memory_order_relaxed) ? QssrNow::NoRoom : QssrNow::Ready;
}
bool qssr_draws() { return dev.device && qssr_here() && qssr_now() == QssrNow::Ready; }
bool qssr_fits(uint32_t ow, uint32_t oh, uint64_t given_back) {
    State& s = st();
    if (s.up && s.up->w == ow && s.up->h == oh) return true;
    const uint64_t need = needs(ow, oh), room = hos_ps5_direct_room() + given_back;
    if (room < need + kRoomKept) return no_room(room, need), false;
    s.given_until = given_back ? texture_frame_no() + kGivenFrames : 0;
    return true;
}
const TemporalEngine* qssr_engine() { return &kEngine; }
bool qssr_wants_descriptor_buffer() { return qssr_here(); }   // (the row can choose it at any time)

}  // namespace mkwvk

#endif
