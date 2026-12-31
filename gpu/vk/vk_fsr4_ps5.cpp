// SPDX-License-Identifier: GPL-3.0-or-later
// AMD FSR 4 on the console: one of the temporal upscaler's engines (vk_temporal.h), in the Upscaler row beside FSR 3.1 and Off. AMD's library
// is Windows only and has nothing for this GPU; what runs is FSR 4.1.2 Lite, AMD's small network for laptops' graphics, as compute passes
// (vk_fsr4_lite.h), its programs made over for a GPU without AMD's dot product instruction (third_party/fsr4_lite). After Longshot Oberon 4.6.0's
// engine (F4L1, GPL-3.0; docs/credits.md), written again here for the prepared package:
//
// its pipelines come from the PC. prepared/hyrule_kernels.pack holds the driver's machine code for each output size (prepared_kernels.h), read
// on a worker when FSR 4 is first chosen: nothing is opened at the start, and nothing of it is ever compiled on the console. A package without
// that file, or for another build, does not offer FSR 4. Until the pipelines are there FSR 3.1 draws. While there is no room for its images
// (66 MB at 1080p, 112 MB at 1440p) the plain stretch does: FSR 3.1's own take 96 MB and are made unasked (vk_temporal.cpp temporal_mode).
//
// It takes what FSR 3.1 takes from the chain: the scene in linear light, the depth with the near plane at 1, the motion with the actors' own and
// the camera's jitter. The network has no reactive mask. RX_VK_FSR4=0: not offered. RX_VK_FSR4=1: over the row, for a run.
#ifdef __PROSPERO__

#include "vk_fsr4.h"

#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

#include "fsr4_kernels.h"
#include "prepared_kernels.h"
#include "vk_draw.h"
#include "vk_fsr4_lite.h"
#include "vk_gprof.h"
#include "vk_internal.h"
#include "vk_jobs.h"
#include "vk_paths.h"
#include "vk_temporal.h"
#include "vk_texture.h"

extern "C" uint64_t hos_ps5_direct_room(void);   // (host/ps5/win32_ps5.c: the title's free direct memory)
extern const unsigned fsr4_lite_sets_size;       // (third_party/fsr4_lite/lite_sets.bin, compiled in: nx2/fsr4_sets.py)
extern const unsigned char fsr4_lite_sets[];
extern const char fsr4_lite_kernels[];           // (their identity, which the pack must name)

#include "vk_work.h"   // (after the others: the commands here count as work)

namespace mkwvk {

namespace {

constexpr uint64_t kRoomKept = 512ull << 20;   // (left free beside its images)
constexpr uint64_t kRoomFrames = 600;          // (no room: asked again this many frames on)
constexpr uint64_t kSoonFrames = 30, kSoonStep = 3;   // (but for this many frames after another upscaler let its memory go, every third: fsr4_room_soon)

bool env_off() {
    static const bool off = [] {
        const char* e = getenv("RX_VK_FSR4");
        return e && *e && atoi(e) == 0;
    }();
    return off;
}
std::string pack_path() { return game_folder_path() + "prepared/hyrule_kernels.pack"; }

enum Made : int { NOT_ASKED, BEING_MADE, THERE, NOT_MADE };
struct State {
    std::mutex mu;                                    // (programs)
    std::shared_ptr<fsr4lite::Programs> programs[fsr4_kernels::kSets];
    std::atomic<int> made[fsr4_kernels::kSets]{};
    std::shared_ptr<fsr4lite::Upscaler> up;           // (the chain's lock)
    std::atomic<uint64_t> up_size{0};                 // (its output, width << 32 | height; 0: none)
    std::atomic<uint64_t> wait_until{0};              // (no room for its images: not asked again before this frame)
    std::atomic<uint64_t> soon_until{0};              // (before this frame, room is expected: fsr4_room_soon)
    uint64_t drawn = 0;
};
State& st() {
    static State& s = *new State;   // (never destroyed: as the chain's own state)
    return s;
}

/// The worker's cache while it makes a set's pipelines: the record's
thread_local VkPipelineCache making_from = VK_NULL_HANDLE;
VkResult make_prepared(const VkComputePipelineCreateInfo* ci, VkPipeline* out) {
    VkComputePipelineCreateInfo asked = *ci;
    asked.flags |= VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT;   // (never compiled here)
    return extern_guarded_compute(making_from, &asked, out);
}

const fsr4lite::Host& host() {
    static const fsr4lite::Host h = [] {
        fsr4lite::Host k;
        k.device = dev.device;
        VkPhysicalDeviceSubgroupSizeControlProperties sc{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_PROPERTIES};
        VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &sc};
        vkGetPhysicalDeviceProperties2(dev.physical, &p2);
        k.wave_sizes = fsr4_kernels::wave_sizes(dev.vk13.subgroupSizeControl, sc);
        k.make_image = [](const VkImageCreateInfo& ci, VkImage& image, void*& memory) {
            VmaAllocation a = nullptr;
            if (!create_image(ci, image, a)) return false;
            return memory = a, true;
        };
        k.free_image = [](VkImage image, void* memory) { destroy_image(image, (VmaAllocation)memory); };
        k.make_buffer = [](VkDeviceSize size, VkBufferUsageFlags usage, VkBuffer& buffer, void*& memory) {
            VmaAllocation a = nullptr;
            if (!create_device_buffer(size, usage, buffer, a, size >= (16ull << 20))) return false;
            return memory = a, true;
        };
        k.free_buffer = [](VkBuffer buffer, void* memory) { destroy_buffer(buffer, (VmaAllocation)memory); };
        k.upload = [](const void* data, VkDeviceSize size, VkDescriptorBufferInfo& at) {
            const UniformUpload u = uniform_upload(size);
            if (!u.binding) return false;
            memcpy(u.mapped, data, size);
            flush_mapped_range(u.memory, u.binding.offset, u.binding.size);
            return at = {u.binding.buffer, u.binding.offset, size}, true;
        };
        k.make_pipeline = make_prepared;
        return k;
    }();
    return h;
}

/// What the programs and their recording need of the driver, and the pack beside the game (asked once: one look at a file's name)
bool runs_here() {
    static const bool yes = [] {
        const bool ok = dev.push_descriptor && vkCmdPushDescriptorSetKHR && dev.max_push_descriptors >= 16 && dev.features.shaderInt16 &&
                        dev.vk12.shaderFloat16 && dev.features.shaderStorageImageExtendedFormats && dev.features.shaderStorageImageWriteWithoutFormat &&
                        dev.vk13.pipelineCreationCacheControl;
        if (!ok) return logf("vk: AMD FSR 4: not on this driver"), false;
        FILE* f = fopen(pack_path().c_str(), "rb");
        if (!f) return logf("vk: AMD FSR 4: not in this prepared package (no hyrule_kernels.pack)"), false;
        return fclose(f), true;
    }();
    return yes;
}

/// A set's pipelines from its record, on a worker
void make_programs(int k) {
    State& s = st();
    std::string why;
    std::shared_ptr<fsr4lite::Programs> p;
    prepared_kernels::Identity id;
    id.vendor = dev.props.vendorID, id.device = dev.props.deviceID, id.kernels = fsr4_lite_kernels;
    memcpy(id.uuid.data(), dev.props.pipelineCacheUUID, id.uuid.size());
    std::vector<uint8_t> data;
    if (prepared_kernels::read(pack_path(), id, fsr4_kernels::kNames[k], data, why)) {
        const std::vector<uint8_t> sets = fsr4_kernels::unpack(fsr4_lite_sets, fsr4_lite_sets_size);
        VkPipelineCacheCreateInfo cc{VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
        cc.initialDataSize = data.size(), cc.pInitialData = data.data();
        VkPipelineCache cache = VK_NULL_HANDLE;
        if (sets.empty()) why = "its programs did not unpack";
        else if (vkCreatePipelineCache(dev.device, &cc, nullptr, &cache) != VK_SUCCESS) why = "its record was not taken";
        else {
            making_from = cache;
            p = fsr4lite::Programs::make(host(), k, sets.data(), sets.size(), why);
            making_from = VK_NULL_HANDLE;
            vkDestroyPipelineCache(dev.device, cache, nullptr);
        }
    }
    if (p) logf("vk: AMD FSR 4: its prepared pipelines are ready (4.1.2 Lite, %s)", fsr4_kernels::kNames[k]);
    else logf("vk: AMD FSR 4: %s: %s: FSR 3.1 draws. Rebuild the prepared package on PC", fsr4_kernels::kNames[k], why.c_str());
    {
        std::lock_guard lk(s.mu);
        s.programs[k] = p;
    }
    s.made[k].store(p ? THERE : NOT_MADE, std::memory_order_release);
}

void let_go() {
    State& s = st();
    if (!s.up) return;
    temporal_later([old = std::move(s.up)] {});   // (its images freed once the GPU is done with them)
    s.up.reset();
    s.up_size.store(0, std::memory_order_relaxed);
}

/// Whether its images for this output fit now; when they do not, the plain stretch draws for the next kRoomFrames
bool room_for(uint32_t ow, uint32_t oh) {
    const uint64_t need = fsr4lite::bytes_for(ow, oh), room = hos_ps5_direct_room();
    if (room >= need + kRoomKept) return true;
    const uint64_t now = texture_frame_no();
    const bool soon = now < st().soon_until.load(std::memory_order_relaxed);
    st().wait_until.store(now + (soon ? kSoonStep : kRoomFrames), std::memory_order_relaxed);
    static std::atomic<int> told{0};
    if (!soon && told++ < 20) logf("vk: AMD FSR 4: %llu MB free, no room for its %llu MB now: the plain stretch draws, asked again in %llu frames",
                          (unsigned long long)(room >> 20), (unsigned long long)(need >> 20), (unsigned long long)kRoomFrames);
    return false;
}

bool start() { return runs_here(); }

int prepare(VkCommandBuffer, uint32_t rw, uint32_t rh, uint32_t ow, uint32_t oh, bool, uint32_t* in_w, uint32_t* in_h, const char** why) {
    State& s = st();
    *in_w = rw, *in_h = rh;
    const int k = fsr4lite::set_for(ow, oh);
    if (k < 0) return *why = "no FSR 4 for an output this large", 0;
    if (!fsr4_ready(ow, oh)) return *why = "its pipelines are being read", 0;
    if (s.up && s.up->out_w() == ow && s.up->out_h() == oh) return 1;
    let_go();
    std::shared_ptr<fsr4lite::Programs> programs;
    {
        std::lock_guard lk(s.mu);
        programs = s.programs[k];
    }
    s.up = std::make_shared<fsr4lite::Upscaler>(host(), programs, ow, oh);
    if (!s.up->ok()) {
        s.up.reset();   // (never recorded: nothing in flight uses it)
        s.wait_until.store(texture_frame_no() + kRoomFrames, std::memory_order_relaxed);
        logf("vk: AMD FSR 4: its images for %ux%u were not made: the plain stretch draws, asked again in %llu frames", ow, oh, (unsigned long long)kRoomFrames);
        return *why = "its images were not made", 0;
    }
    s.up_size.store((uint64_t)ow << 32 | oh, std::memory_order_relaxed);
    return 2;
}

const char* span_name(const char* pass) {   // (RX_VK_PASS_TIMING: each part by its name)
    if (!strcmp(pass, "spd")) return "fsr4 exposure";
    if (!strcmp(pass, "pass1")) return "fsr4 layer 1";
    if (!strcmp(pass, "pass2")) return "fsr4 layer 2";
    if (!strcmp(pass, "pass3")) return "fsr4 layer 3";
    return !strcmp(pass, "postpass") ? "fsr4 picture" : "fsr4 input";
}

bool evaluate(VkCommandBuffer cmd, const TemporalFrame& f) {
    State& s = st();
    if (!s.up || !f.color.view || !f.depth.view || !f.motion.view || !f.output.view) return false;
    fsr4lite::Frame k;
    k.color = {f.color.view, f.color.width, f.color.height}, k.depth = {f.depth.view, f.depth.width, f.depth.height};
    k.motion = {f.motion.view, f.motion.width, f.motion.height}, k.output = {f.output.view, f.output.width, f.output.height};
    k.render_w = f.render_w, k.render_h = f.render_h;
    k.jitter[0] = f.jitter[0], k.jitter[1] = f.jitter[1];
    k.reset = f.reset;
    std::optional<GprofSpan> span;
    const bool ok = s.up->record(cmd, k, [](VkCommandBuffer c, const char* next, void* u) {
        if (!gprof_on()) return;
        auto& open = *static_cast<std::optional<GprofSpan>*>(u);
        open.reset();
        open.emplace(c, span_name(next));
    }, &span);
    if (ok && !s.drawn++)
        logf("vk: AMD FSR 4 (4.1.2 Lite) on the chain: %ux%u -> %ux%u, jitter %+.3f %+.3f px of %u phases, %llu MB of its own", f.render_w, f.render_h,
             f.output.width, f.output.height, f.jitter[0], f.jitter[1], f.jitter_phases, (unsigned long long)(s.up->bytes() >> 20));
    return ok;
}

uint64_t memory() { return st().up ? st().up->bytes() : 0; }

// (hdr: the chain gives it linear light, not the square root FSR 3.1 is given: the network brings light to its own scale. retry: a frame without
// room for its constants is that frame's alone)
const TemporalEngine kEngine{.name = "AMD FSR 4", .short_name = "FSR 4", .start = start, .prepare = prepare, .evaluate = evaluate, .release = let_go,
                             .memory = memory, .hdr = [] { return true; }, .fsr_depth = true, .retry = true};

bool refused() {
    for (const auto& m : st().made)
        if (m.load(std::memory_order_relaxed) == NOT_MADE) return true;
    return false;
}

}  // namespace

bool fsr4_ready(uint32_t out_w, uint32_t out_h) {   // (asked many times a frame, on several threads)
    State& s = st();
    const int k = fsr4lite::set_for(out_w, out_h);
    if (k < 0 || !dev.device) return false;
    int made = s.made[k].load(std::memory_order_acquire);
    if (made == THERE)
        return s.up_size.load(std::memory_order_relaxed) == ((uint64_t)out_w << 32 | out_h) ||
               (texture_frame_no() >= s.wait_until.load(std::memory_order_relaxed) && room_for(out_w, out_h));
    if (made == NOT_ASKED && fsr4_why() == FSR_OK && s.made[k].compare_exchange_strong(made, BEING_MADE))
        jobs_push([k] { make_programs(k); }, false, nullptr, [k] { st().made[k].store(NOT_MADE); });
    return false;
}

bool fsr4_waits_for_room(uint32_t out_w, uint32_t out_h) {
    State& s = st();
    const int k = fsr4lite::set_for(out_w, out_h);
    return k >= 0 && s.made[k].load(std::memory_order_acquire) == THERE &&
           s.up_size.load(std::memory_order_relaxed) != ((uint64_t)out_w << 32 | out_h) &&
           texture_frame_no() < s.wait_until.load(std::memory_order_relaxed);
}

void fsr4_room_soon() {
    State& s = st();
    s.soon_until.store(texture_frame_no() + kSoonFrames, std::memory_order_relaxed);
    s.wait_until.store(0, std::memory_order_relaxed);
}

bool fsr4_built() { return true; }
FsrWhy fsr4_why() {
    if (env_off()) return FSR_ENV_OFF;
    if (!dev.device) return FSR_OK;   // (not known yet)
    return runs_here() && !refused() ? FSR_OK : FSR_NO_LIBRARY;
}
const TemporalEngine* fsr4_engine() { return &kEngine; }
void fsr4_probe() { (void)fsr4_why(); }
void fsr4_close() {}
bool fsr4_wants_descriptor_buffer() { return false; }

}  // namespace mkwvk

#endif
