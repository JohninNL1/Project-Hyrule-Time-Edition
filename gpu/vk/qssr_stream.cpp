// SPDX-License-Identifier: GPL-3.0-or-later
// See qssr_stream.h. The bridge below is PS5_Vulkan's file as it is (MIT): only the names of its functions differ here, so that a program can hold API
// v1 beside this, and the four calls with which v1 sends a frame and waits for it lead to this file. So do its load and unload of the module: a
// context is made while the one before it is still under way, and that one's end must not take the module from under it.
#ifdef HOOKSHOT_QSSR
#define qssrBridgeFrameDefaults qssrStreamBridgeFrameDefaults
#define qssrBridgeCreate qssrStreamBridgeCreate
#define qssrBridgeDestroy qssrStreamBridgeDestroy
#define qssrBridgeCreateImage qssrStreamBridgeCreateImage
#define qssrBridgeDestroyImage qssrStreamBridgeDestroyImage
#define qssrBridgeDispatch qssrStreamBridgeDispatch
#define qssrBridgeRunSolidSmoke qssrStreamBridgeRunSolidSmoke
#include "qssr_stream.h"
#include "../pssr/pssr_stream.h"   // (append_scratch)

#include <atomic>
#include <cstring>
#include <emmintrin.h>
#include <initializer_list>

#undef vkQueueWaitIdle
#define vkQueueWaitIdle(queue) ((void)(queue), VK_SUCCESS)
#define sceAgcDriverSubmitDcb qssrStreamTake
#define sceAgcSuspendPoint qssrStreamNoSuspendPoint
#define sceKernelUsleep qssrStreamNoSleep
#define sceKernelLoadStartModule qssrStreamLoadOnce
#define sceKernelStopUnloadModule qssrStreamKeepLoaded
#include "qssr_vulkan_bridge.cpp"
#undef sceAgcDriverSubmitDcb
#undef sceAgcSuspendPoint
#undef sceKernelUsleep
#undef sceKernelLoadStartModule
#undef sceKernelStopUnloadModule
#undef vkQueueWaitIdle

extern "C" int sceKernelLoadStartModule(const char* path, size_t args, const void* argp, uint32_t flags, const void* option, int* result);

namespace {

constexpr uint32_t kEnd = 16;               // (the bridge's own barrier and the packet that writes its marker, after the module's commands)
thread_local qssr_stream::Frame taken_frame;

// A frame without history is one of the module's own parameters, which the bridge leaves at 0: byte 0x64 of the dispatch's. (The module's dispatch: it goes
// to the shaders' flags, bit 0 of word 40 of the frame's constants, stops the slow change of the brightness, and starts what a new context starts.
// It also asks for it itself where another context has used the shared memory.) So the bridge's call passes through here for such a frame
constexpr uint32_t kResetByte = 0x64, kDispatchBytes = 0x80, kFlagsWord = 40;
thread_local decltype(PsmlExports::dispatch) module_dispatch;
int32_t dispatch_fresh(const void* context, void* commands, const void* parameters) {
    alignas(64) uint8_t p[kDispatchBytes];
    std::memcpy(p, parameters, sizeof p);
    p[kResetByte] = 1;
    return module_dispatch(context, commands, p);
}
std::atomic<uint64_t> marked{0}, words_taken{0};

// Its own exposure (option 2) puts this before the first dispatch: DMA_DATA, seven words, its data in the block. Seen with the module of 13.60 on a base
// PS5 (VIVR's QSSR, 2026-12-31), where it runs as it is. Without it known here every frame with automatic exposure was refused, and FSR 4 drew
constexpr uint32_t kMeasures = 0xc0055000u, kMeasureOption = 2;

// The driver's two registers after a frame (qssr_stream.h): pairs of a register and its value, as the module's own tables have them. Whether the
// command's count is in words or in pairs is not certain from the module's own: four, and the two pairs twice, are right either way
constexpr uint32_t kUserData0 = 0x240, kTmpringSize = 0x218, kSwizzle = 1u << 31, kTableCount = 4;
std::atomic<uint32_t*> scratch_table{nullptr};

void put_scratch(uint32_t* t, uint32_t lo, uint32_t hi) {
    // (the GPU may be reading it for the frame before: both registers change in one store)
    const __m128i pairs = _mm_set_epi32(static_cast<int>(hi), kUserData0 + 1, static_cast<int>(lo), kUserData0);
    for (int i = 0; i < 8; i += 4) _mm_store_si128(reinterpret_cast<__m128i*>(t + i), pairs);
    flushCache(t, 8 * sizeof(uint32_t));
}
bool make_scratch_table() {   // (once: frames are made by one thread at a time)
    if (scratch_table.load(std::memory_order_relaxed)) return true;
    qssr_stream::Block b;
    if (!qssr_stream::make_block(b)) return false;
    put_scratch(b.words, 0, 0);
    scratch_table.store(b.words, std::memory_order_release);
    return true;
}
/// Whether the driver sets its scratch memory at this place of its start: both registers, then the size (radv_queue.c radv_emit_compute_scratch)
bool sets_scratch(const uint32_t* w, uint32_t left) {
    return left >= 7 && w[0] == 0xc0027600u && w[1] == kUserData0 && (w[3] & kSwizzle) && w[4] == 0xc0017600u && w[5] == kTmpringSize;
}

struct Stream {                             // (the driver's struct ac_cmdbuf: PS5_Mesa src/amd/common/ac_cmdbuf_base.h)
    uint32_t cdw, max_dw, reserved_dw;
    uint32_t* buf;
};

}  // namespace

/// In place of the submit: what it would have sent, kept, and the marker written, for which the bridge would wait
extern "C" int32_t qssrStreamTake(void* description) {
    AgcSubmitDescription d;
    std::memcpy(&d, description, sizeof d);
    const uint32_t* const words = static_cast<const uint32_t*>(d.words);
    if (d.word_count <= kEnd) return -1;
    const uint32_t* const end = words + d.word_count - 8;   // (its marker's packet: the address in words 3 and 4, the value in 5)
    *reinterpret_cast<volatile uint32_t*>(static_cast<uintptr_t>(end[3] | static_cast<uint64_t>(end[4]) << 32)) = end[5];
    taken_frame = {words, d.word_count - kEnd};
    return 0;
}
extern "C" int32_t qssrStreamNoSuspendPoint(void) { return 0; }
/// (the queue's submits come one at a time. The start is the same from one submit to the next, so its place is tried first; else it is looked for up to
/// the first dispatch or draw, which the driver's start has none of)
extern "C" void qssrStreamSubmitting(const void* description) {
    uint32_t* const table = scratch_table.load(std::memory_order_acquire);
    if (!table) return;
    AgcSubmitDescription d;
    std::memcpy(&d, description, sizeof d);
    const uint32_t* const w = static_cast<const uint32_t*>(d.words);
    static uint32_t place = 0;
    uint32_t at = place;
    if (!w || at >= d.word_count || !sets_scratch(w + at, d.word_count - at)) {
        for (at = 0; w && at < d.word_count && at < 16384;) {
            if (sets_scratch(w + at, d.word_count - at)) break;
            const uint32_t header = w[at], op = header >> 8 & 0xffu;
            if (header >> 30 == 2) { at++; continue; }                            // (a filler word)
            if (header >> 30 != 3) return;
            for (const uint32_t work : {0x15u, 0x16u, 0x24u, 0x25u, 0x27u, 0x2cu, 0x2du, 0x30u, 0x35u, 0x38u})   // (DISPATCH_ and DRAW_)
                if (op == work) return;
            at += qssr_stream::packet_words(header);
        }
        if (!w || at >= d.word_count || at >= 16384) return;
        place = at;
    }
    if (table[1] != w[at + 2] || table[3] != w[at + 3]) put_scratch(table, w[at + 2], w[at + 3]);
}
/// The module once for the program's life (one path; create is called by one thread at a time). A refusal is not kept: the next context asks again
extern "C" int qssrStreamLoadOnce(const char* path, size_t args, const void* argp, uint32_t flags, const void* option, int* result) {
    static int loaded = -1;
    if (loaded < 0) loaded = sceKernelLoadStartModule(path, args, argp, flags, option, result);
    return loaded;
}
extern "C" int qssrStreamKeepLoaded(int, size_t, const void*, uint32_t, const void*, int*) { return 0; }
extern "C" int32_t qssrStreamNoSleep(uint32_t) { return 0; }

namespace {
/// Whether every command is one that is known, and whether the frame's exposure is measured by it
bool read_commands(const qssr_stream::Frame& f, bool& measures) {
    bool dispatched = false;
    measures = false;
    uint32_t at = 0;
    while (at < f.count) {
        const uint32_t header = f.words[at], n = qssr_stream::packet_words(header);
        if (header >> 30 != 3 || n > f.count - at) return false;
        switch (header >> 8 & 0xffu) {
        case qssr_stream::kNop: break;
        case 0x50:   // DMA_DATA
            if (header != kMeasures || dispatched || measures) return false;
            measures = true;
            break;
        case 0x15:   // DISPATCH_DIRECT
            dispatched = true;
            [[fallthrough]];
        case 0x37:   // WRITE_DATA
        case 0x46:   // EVENT_WRITE
        case 0x49:   // RELEASE_MEM
        case 0x58:   // ACQUIRE_MEM
        case 0x63:   // LOAD_SH_REG_INDEX
        case 0x76:   // SET_SH_REG
        case 0x79:   // SET_UCONFIG_REG
        case 0x93:   // WAIT_REG_MEM64
            if (n > qssr_stream::kPieceWords) return false;
            break;
        default: return false;
        }
        at += n;
    }
    return f.count != 0;
}
}  // namespace

namespace qssr_stream {

bool make_block(Block& b) {
    void* at = nullptr;
    int64_t physical = -1;
    if (sceKernelAllocateDirectMemory(0, sceKernelGetDirectMemorySize(), kCmdBlockSize, 0x10000, 0, &physical) != 0) return false;
    if (sceKernelMapDirectMemory(&at, kCmdBlockSize, 0x33, 0, physical, 0x10000) != 0 || !at) {   // (as the bridge maps its own)
        sceKernelReleaseDirectMemory(physical, kCmdBlockSize);
        return false;
    }
    b.words = static_cast<uint32_t*>(at), b.physical = physical;
    return true;
}
void free_block(Block& b) {
    if (b.words) sceKernelReleaseDirectMemory(b.physical, kCmdBlockSize);
    b = {};
}

int32_t create(VkPhysicalDevice physical, VkDevice device, VkQueue queue, uint32_t family, const QssrBridgeParams& params, QssrBridge** out) {
    return qssrBridgeCreate(physical, device, queue, family, &params, out);
}
void destroy(QssrBridge* bridge) { qssrBridgeDestroy(bridge); }
void defaults(QssrBridgeFrame& f, uint32_t out_w, uint32_t out_h) { qssrBridgeFrameDefaults(&f, out_w, out_h); }
uint64_t context_bytes(const QssrBridge* bridge) { return bridge ? bridge->contextBlockSize : 0; }

int32_t emit(QssrBridge* bridge, const QssrBridgeFrame& f, const Block& b, bool fresh, Frame& out) {
    out = {};
    if (!bridge || !b.words) return QSSR_BRIDGE_ERR_INVALID_ARGUMENT;
    if (!make_scratch_table()) return QSSR_BRIDGE_ERR_OUT_OF_MEMORY;
    uint32_t* const own = bridge->cmdWords;
    bridge->cmdWords = b.words;
    module_dispatch = bridge->psml.dispatch;
    if (fresh) bridge->psml.dispatch = dispatch_fresh;
    taken_frame = {};
    uint32_t emitted = 0;
    const int32_t rc = qssrBridgeDispatch(bridge, &f, &emitted);
    bridge->cmdWords = own, bridge->psml.dispatch = module_dispatch;
    if (rc != 0) return rc;
    bool measures;
    if (taken_frame.words != b.words || taken_frame.count != emitted || !read_commands(taken_frame, measures)) return ERR_LAYOUT;
    if (measures && !(f.optionFlags & kMeasureOption)) return ERR_LAYOUT;
    // (the frame's constants are the data the block starts with: the parameter has to be seen there)
    if ((b.words[0] >> 8 & 0xffu) != kNop || packet_words(b.words[0]) <= kFlagsWord || (b.words[kFlagsWord] & 1u) != (fresh ? 1u : 0u)) return ERR_LAYOUT;
    // (last, over the bridge's own barrier, which was left out: the driver's two registers)
    const uint64_t table = reinterpret_cast<uintptr_t>(scratch_table.load(std::memory_order_relaxed));
    const uint32_t load[5] = {0xc0036300u, static_cast<uint32_t>(table), static_cast<uint32_t>(table >> 32), 1u << 31, kTableCount};
    std::memcpy(b.words + taken_frame.count, load, sizeof load);
    out = {taken_frame.words, taken_frame.count + 5};
    return 0;
}

bool known(const Frame& f) {
    bool measures;
    return read_commands(f, measures);
}

uint32_t append_scratch(uint32_t* words, uint32_t capacity, uint32_t count) {
    if (!words || count > capacity || capacity - count < 5 || !make_scratch_table()) return 0;
    const uint64_t table = reinterpret_cast<uintptr_t>(scratch_table.load(std::memory_order_relaxed));
    const uint32_t load[5] = {0xc0036300u, static_cast<uint32_t>(table),
                              static_cast<uint32_t>(table >> 32), 1u << 31, kTableCount};
    std::memcpy(words + count, load, sizeof load);
    // (PSSR's shaders read the data of its commands where it was written, in this block: out of the processor's cache, before the GPU looks. QSSR's frames are
    // written back by the bridge's own submit)
    flushCache(words, size_t(count + 5) * sizeof(uint32_t));
    return count + 5;
}

void mark(uint64_t address) { marked.store(address, std::memory_order_release); }
uint64_t taken() { return words_taken.load(std::memory_order_acquire); }

}  // namespace qssr_stream

// (the title's link: --wrap=ac_emit_cp_write_data. The driver has made sure of the room for its own packet, four words more than the data)
extern "C" void __real_ac_emit_cp_write_data(void* cs, uint32_t engine, uint32_t dst, uint64_t va, uint32_t size, const uint32_t* data, bool predicate);
extern "C" void __wrap_ac_emit_cp_write_data(void* cs, uint32_t engine, uint32_t dst, uint64_t va, uint32_t size, const uint32_t* data, bool predicate) {
    if (!va || va != marked.load(std::memory_order_acquire)) return __real_ac_emit_cp_write_data(cs, engine, dst, va, size, data, predicate);
    Stream& s = *static_cast<Stream*>(cs);
    std::memcpy(s.buf + s.cdw, data, static_cast<size_t>(size) * sizeof(uint32_t));
    s.cdw += size;
    words_taken.fetch_add(size, std::memory_order_acq_rel);
}

#endif
