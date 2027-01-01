/*
 * pssr_vulkan_bridge.cpp - PS5 Pro PSSR via system libScePsml (scePsmlMfsr2*).
 * Copyright (C) 2026 JohninNL
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifdef HOOKSHOT_QSSR
#include "pssr_vulkan_bridge.h"

#include <atomic>
#include <mutex>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <utility>
#include <vector>

extern "C" int64_t sceKernelGetDirectMemorySize(void);
extern "C" int32_t sceKernelAllocateDirectMemory(int64_t searchStart,
                                                 int64_t searchEnd,
                                                 size_t length,
                                                 size_t alignment, int type,
                                                 int64_t *physicalStart);
extern "C" int32_t sceKernelReleaseDirectMemory(int64_t start, size_t length);
extern "C" int sceKernelLoadStartModule(const char *path, size_t args,
                                        const void *argp, uint32_t flags,
                                        const void *option, int *result);
extern "C" int sceKernelDlsym(int handle, const char *name, void **addr);
extern "C" const char *sceKernelGetFsSandboxRandomWord(void);

/* System libScePsml MFSR2 exports, resolved on PS5 Pro at run time. The module is not a startup import:
 * older Base firmware copies do not ship libScePsml.sprx at all, so importing it would stop Base/Slim before QSSR.
 * Its exports are NID-only: resolve by plain name where firmware offers it, else by the stable NID. */
typedef int32_t (*Mfsr2InitFn)(void);
typedef int32_t (*Mfsr2SharedReqFn)(void *, const void *);
typedef int32_t (*Mfsr2CreateSharedFn)(void *, const void *);
typedef int32_t (*Mfsr2ReleaseSharedFn)(void *);
typedef int32_t (*Mfsr2ContextReqFn)(void *, const void *);
typedef int32_t (*Mfsr2CreateContextFn)(void *, const void *);
typedef int32_t (*Mfsr2ReleaseContextFn)(void *);
typedef int32_t (*Mfsr2PacketSizeFn)(void *, uint32_t *);
typedef int32_t (*Mfsr2PacketsFn)(void *, void *, const void *);

struct PsmlExports {
    Mfsr2InitFn init = nullptr;
    Mfsr2SharedReqFn getSharedResourcesInitRequirement = nullptr;
    Mfsr2CreateSharedFn createSharedResources = nullptr;
    Mfsr2ReleaseSharedFn releaseSharedResources = nullptr;
    Mfsr2ContextReqFn getContextInitRequirement = nullptr;
    Mfsr2CreateContextFn createContext = nullptr;
    Mfsr2ReleaseContextFn releaseContext = nullptr;
    Mfsr2PacketSizeFn getDispatchPacketsSizeInDwords = nullptr;
    Mfsr2PacketsFn getDispatchPackets = nullptr;
};
PsmlExports g_exports{};

constexpr const char *kModulePath = "/system/common/lib/libScePsml.sprx";
constexpr const char *kNidInit = "o+NM86gEwFE";
constexpr const char *kNidSharedReq = "1ic5q-kdOsc";
constexpr const char *kNidCreateShared = "gMduXCLYrNg";
constexpr const char *kNidReleaseShared = "0GAw7SmkwII";
constexpr const char *kNidContextReq = "5z2gBlqxJ+0";
constexpr const char *kNidCreateContext = "m9JLPc3wOQw";
constexpr const char *kNidReleaseContext = "Kyy1baXgaVU";
constexpr const char *kNidPacketSize = "ZLL31lzzxr4";
constexpr const char *kNidPackets = "lrJwpLjKXRc";

namespace {

inline void put16(void *base, size_t off, uint16_t v) {
    memcpy(static_cast<uint8_t *>(base) + off, &v, sizeof(v));
}
inline void put32(void *base, size_t off, uint32_t v) {
    memcpy(static_cast<uint8_t *>(base) + off, &v, sizeof(v));
}
inline void put64(void *base, size_t off, uint64_t v) {
    memcpy(static_cast<uint8_t *>(base) + off, &v, sizeof(v));
}
inline void putFloat(void *base, size_t off, float v) {
    memcpy(static_cast<uint8_t *>(base) + off, &v, sizeof(v));
}

struct BlockRecord {
    uint64_t start;
    uint64_t size;
};
struct ReleaseBlock {
    int64_t start;
    size_t size;
};
struct Allocation {
    std::vector<BlockRecord> blocks;
    std::vector<ReleaseBlock> release;
    uint64_t bytes = 0;
    uint64_t blockSize = 0;
};

void releaseAllocation(Allocation &allocation) {
    for (const auto &r : allocation.release)
        sceKernelReleaseDirectMemory(r.start, r.size);
    allocation.release.clear();
    allocation.blocks.clear();
    allocation.bytes = allocation.blockSize = 0;
}

/* Allocate count blocks of blockSize (2 MiB from the system requirement),
 * preferring one contiguous direct-memory range. The module maps each record
 * sequentially with sceKernelMapNamedDirectMemory. */
bool allocateBlocks(uint64_t blockSize, uint64_t blockCount, uint64_t alignment,
                    Allocation &out) {
    if (!blockSize || !blockCount || blockCount > 65536 ||
        blockSize > (1ull << 30) || alignment > (1ull << 30) ||
        blockCount > (UINT64_MAX / blockSize)) return false;
    const uint64_t total = blockSize * blockCount;
    const int64_t direct = sceKernelGetDirectMemorySize();
    if (direct <= 0 || total > static_cast<uint64_t>(direct)) return false;
    const size_t align = alignment >= 0x200000 ? static_cast<size_t>(alignment) : 0x200000;
    int64_t physical = -1;
    if (sceKernelAllocateDirectMemory(0, direct, static_cast<size_t>(total), align, 12,
                                      &physical) == 0 && physical >= 0) {
        out.blocks.reserve(static_cast<size_t>(blockCount));
        for (uint64_t i = 0; i < blockCount; ++i)
            out.blocks.push_back({static_cast<uint64_t>(physical) + i * blockSize, blockSize});
        out.release.push_back({physical, static_cast<size_t>(total)});
        out.bytes = total;
        out.blockSize = blockSize;
        return true;
    }
    for (uint64_t i = 0; i < blockCount; ++i) {
        int64_t start = -1;
        if (sceKernelAllocateDirectMemory(0, direct, static_cast<size_t>(blockSize), align, 12,
                                          &start) != 0 || start < 0) {
            releaseAllocation(out);
            return false;
        }
        out.blocks.push_back({static_cast<uint64_t>(start), blockSize});
        out.release.push_back({start, static_cast<size_t>(blockSize)});
    }
    out.bytes = total;
    out.blockSize = blockSize;
    return true;
}

struct SharedState {
    std::mutex lock;
    void *shared = nullptr;
    uint64_t bytes = 0;
    bool failed = false;
};

SharedState &sharedState() {
    static auto *state = new SharedState;
    return *state;
}

std::atomic<int32_t> g_nativeResult{0};
std::atomic<int> g_initState{0}; // 0 uninitialised, 1 ready, -1 failed
std::mutex g_initLock;

bool resolveExport(int handle, const char *name, const char *nid, void **out) {
    void *fn = nullptr;
    if (sceKernelDlsym(handle, name, &fn) == 0 && fn) {
        *out = fn;
        return true;
    }
    fn = nullptr;
    if (sceKernelDlsym(handle, nid, &fn) == 0 && fn) {
        *out = fn;
        return true;
    }
    return false;
}

int32_t loadPsml() {
    char path[192];
    const char *word = sceKernelGetFsSandboxRandomWord();
    if (word && *word)
        snprintf(path, sizeof(path), "/%s/common/lib/libScePsml.sprx", word);
    else
        snprintf(path, sizeof(path), "%s", kModulePath);
    int status = 0;
    int handle = sceKernelLoadStartModule(path, 0, nullptr, 0, nullptr, &status);
    if (handle < 0) {
        snprintf(path, sizeof(path), "%s", kModulePath);
        handle = sceKernelLoadStartModule(path, 0, nullptr, 0, nullptr, &status);
    }
    if (handle < 0)
        handle = sceKernelLoadStartModule("libScePsml.sprx", 0, nullptr, 0, nullptr, &status);
    if (handle < 0)
        return handle;
    PsmlExports e{};
    if (!resolveExport(handle, "scePsmlMfsr2Init", kNidInit, reinterpret_cast<void **>(&e.init)) ||
        !resolveExport(handle, "scePsmlMfsr2GetSharedResourcesInitRequirement", kNidSharedReq,
                       reinterpret_cast<void **>(&e.getSharedResourcesInitRequirement)) ||
        !resolveExport(handle, "scePsmlMfsr2CreateSharedResources", kNidCreateShared,
                       reinterpret_cast<void **>(&e.createSharedResources)) ||
        !resolveExport(handle, "scePsmlMfsr2ReleaseSharedResources", kNidReleaseShared,
                       reinterpret_cast<void **>(&e.releaseSharedResources)) ||
        !resolveExport(handle, "scePsmlMfsr2GetContextInitRequirement", kNidContextReq,
                       reinterpret_cast<void **>(&e.getContextInitRequirement)) ||
        !resolveExport(handle, "scePsmlMfsr2CreateContext", kNidCreateContext,
                       reinterpret_cast<void **>(&e.createContext)) ||
        !resolveExport(handle, "scePsmlMfsr2ReleaseContext", kNidReleaseContext,
                       reinterpret_cast<void **>(&e.releaseContext)) ||
        !resolveExport(handle, "scePsmlMfsr2GetDispatchPacketsSizeInDwords", kNidPacketSize,
                       reinterpret_cast<void **>(&e.getDispatchPacketsSizeInDwords)) ||
        !resolveExport(handle, "scePsmlMfsr2GetDispatchPackets", kNidPackets,
                       reinterpret_cast<void **>(&e.getDispatchPackets)))
        return PSSR_BRIDGE_ERR_MODULE_RESOLVE;
    g_exports = e;
    return 0;
}

int32_t requireModuleInit() {
    std::lock_guard<std::mutex> lock(g_initLock);
    int state = g_initState.load(std::memory_order_acquire);
    if (state == 1) return 0;
    if (state == -1) return g_nativeResult.load(std::memory_order_acquire);
    const int32_t loadRc = loadPsml();
    if (loadRc != 0) {
        g_nativeResult.store(loadRc, std::memory_order_relaxed);
        g_initState.store(-1, std::memory_order_release);
        return loadRc;
    }
    const int32_t rc = g_exports.init();
    if (rc == 0 || static_cast<uint32_t>(rc) == 0x8a8a0002u ||
        static_cast<uint32_t>(rc) == 0x8a810002u) {
        g_nativeResult.store(0, std::memory_order_relaxed);
        g_initState.store(1, std::memory_order_release);
        return 0;
    }
    g_nativeResult.store(rc, std::memory_order_relaxed);
    g_initState.store(-1, std::memory_order_release);
    return rc;
}

int32_t createSharedOnce() {
    SharedState &state = sharedState();
    std::lock_guard<std::mutex> lock(state.lock);
    if (state.shared) return 0;
    if (state.failed) return PSSR_BRIDGE_ERR_CONTEXT_REQUIREMENT;

    constexpr uint32_t kMaxWidth = 3840, kMaxHeight = 2160;
    alignas(8) uint8_t params[0x40]{};
    put32(params, 0x00, 0);          // m_profile = 0
    put32(params, 0x04, 0);          // m_optionFlags = 0
    put16(params, 0x18, kMaxWidth);  // m_maxOutputColorWidth
    put16(params, 0x1a, kMaxHeight); // m_maxOutputColorHeight
    put32(params, 0x1c, 0);          // m_reserved0

    alignas(8) uint64_t req[3]{};
    int32_t rc = g_exports.getSharedResourcesInitRequirement(req, params);
    if (rc != 0 || !req[0] || !req[1] || !req[2]) {
        state.failed = true;
        return PSSR_BRIDGE_ERR_CONTEXT_REQUIREMENT;
    }
    const uint64_t blockSize = req[0];
    const uint64_t alignment = req[1];
    const uint64_t blockCount = req[2];
    Allocation allocation{};
    if (!allocateBlocks(blockSize, blockCount, alignment, allocation)) {
        state.failed = true;
        return PSSR_BRIDGE_ERR_DIRECT_MEMORY;
    }
    put64(params, 0x08, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(allocation.blocks.data())));
    put64(params, 0x10, blockCount);
    void *shared = nullptr;
    rc = g_exports.createSharedResources(&shared, params);
    if (rc != 0 || !shared) {
        releaseAllocation(allocation);
        state.failed = true;
        return PSSR_BRIDGE_ERR_CONTEXT_CREATE;
    }
    state.shared = shared;
    state.bytes = allocation.bytes;
    /* The module mapped the physical blocks immediately; release our records
     * but keep the physical allocation alive until process exit. */
    allocation.release.clear();
    allocation.blocks.clear();
    return 0;
}

} // namespace

struct PssrBridge {
    uint32_t width = 0, height = 0, colorSpace = 0;
    void *context = nullptr;
    Allocation allocation;
    uint32_t packetWords = 0;
    uint64_t bytes = 0;
};

int32_t pssrBridgeNativeResult(void) { return g_nativeResult.load(std::memory_order_relaxed); }

int32_t pssrBridgeModuleInit(void) {
    const int32_t rc = requireModuleInit();
    if (rc != 0) g_nativeResult.store(rc, std::memory_order_relaxed);
    return rc;
}

int32_t pssrBridgeCreate(uint32_t width, uint32_t height, uint32_t colorSpace,
                         PssrBridge **bridgeOut) {
    if (bridgeOut) *bridgeOut = nullptr;
    if (!bridgeOut || !width || !height || width > 3840 || height > 2160 || colorSpace != 0)
        return PSSR_BRIDGE_ERR_INVALID_ARGUMENT;
    const int32_t initRc = requireModuleInit();
    if (initRc != 0) return PSSR_BRIDGE_ERR_MODULE_INIT;
    const int32_t sharedRc = createSharedOnce();
    if (sharedRc != 0) return sharedRc;

    auto *bridge = static_cast<PssrBridge *>(calloc(1, sizeof(PssrBridge)));
    if (!bridge) return PSSR_BRIDGE_ERR_OUT_OF_MEMORY;
    bridge->width = width;
    bridge->height = height;
    bridge->colorSpace = colorSpace;

    alignas(8) uint8_t params[0x60]{};
    put32(params, 0x00, 0);          // m_profile = 0
    put32(params, 0x04, 0);          // m_reserved0 = 0
    put64(params, 0x08, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(sharedState().shared)));
    put16(params, 0x28, static_cast<uint16_t>(width));
    put16(params, 0x2a, static_cast<uint16_t>(height));
    put32(params, 0x2c, colorSpace);

    alignas(8) uint64_t req[3]{};
    int32_t rc = g_exports.getContextInitRequirement(req, params);
    if (rc != 0 || !req[0] || !req[1] || !req[2]) {
        g_nativeResult.store(rc, std::memory_order_relaxed);
        free(bridge);
        return PSSR_BRIDGE_ERR_CONTEXT_REQUIREMENT;
    }
    Allocation allocation{};
    if (!allocateBlocks(req[0], req[2], req[1], allocation)) {
        free(bridge);
        return PSSR_BRIDGE_ERR_DIRECT_MEMORY;
    }
    put64(params, 0x10, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(allocation.blocks.data())));
    put64(params, 0x18, req[2]);
    void *context = nullptr;
    rc = g_exports.createContext(&context, params);
    if (rc != 0 || !context) {
        g_nativeResult.store(rc, std::memory_order_relaxed);
        releaseAllocation(allocation);
        free(bridge);
        return PSSR_BRIDGE_ERR_CONTEXT_CREATE;
    }
    bridge->context = context;
    bridge->allocation = std::move(allocation);
    uint32_t words = 0;
    const int32_t sizeRc = g_exports.getDispatchPacketsSizeInDwords(context, &words);
    if (sizeRc != 0 || !words) {
        g_nativeResult.store(sizeRc ? sizeRc : PSSR_BRIDGE_ERR_DISPATCH_FAILED, std::memory_order_relaxed);
        g_exports.releaseContext(context);
        releaseAllocation(bridge->allocation);
        free(bridge);
        return PSSR_BRIDGE_ERR_CONTEXT_CREATE;
    }
    bridge->packetWords = words;
    bridge->bytes = sharedState().bytes + bridge->allocation.bytes;
    *bridgeOut = bridge;
    return 0;
}

void pssrBridgeDestroy(PssrBridge *bridge) {
    if (!bridge) return;
    if (bridge->context) g_exports.releaseContext(bridge->context);
    releaseAllocation(bridge->allocation);
    free(bridge);
}

uint64_t pssrBridgeBytes(const PssrBridge *bridge) { return bridge ? bridge->bytes : 0; }
uint32_t pssrBridgePacketWords(const PssrBridge *bridge) { return bridge ? bridge->packetWords : 0; }

int32_t pssrBridgeDispatch(PssrBridge *bridge, const QssrBridgeFrame *frame,
                           int reset, uint32_t *words, uint32_t capacityWords,
                           uint32_t *emittedWords) {
    if (emittedWords) *emittedWords = 0;
    if (!bridge || !frame || !frame->output || !frame->color || !frame->motion ||
        !frame->depth || !words)
        return PSSR_BRIDGE_ERR_INVALID_ARGUMENT;
    if (frame->mask) return PSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT;
    const uint32_t packet = bridge->packetWords;
    if (!packet || capacityWords < packet) return PSSR_BRIDGE_ERR_INVALID_ARGUMENT;

    alignas(64) uint32_t descOutput[16]{}, descColor[16]{}, descMotion[16]{}, descDepth[16]{};
    alignas(64) uint32_t descExposure[16]{};
    memcpy(descOutput, frame->output->descriptor, sizeof descOutput);
    memcpy(descColor, frame->color->descriptor, sizeof descColor);
    memcpy(descMotion, frame->motion->descriptor, sizeof descMotion);
    memcpy(descDepth, frame->depth->descriptor, sizeof descDepth);
    const bool haveExposure = frame->exposure != nullptr;
    if (haveExposure) memcpy(descExposure, frame->exposure->descriptor, sizeof descExposure);

    alignas(64) uint8_t dp[0x80]{};
    put64(dp, 0x00, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(descOutput)));
    put64(dp, 0x08, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(descColor)));
    put64(dp, 0x10, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(descMotion)));
    put64(dp, 0x18, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(descDepth)));
    put64(dp, 0x20, haveExposure ? static_cast<uint64_t>(reinterpret_cast<uintptr_t>(descExposure)) : 0);
    put64(dp, 0x28, 0);
    putFloat(dp, 0x30, frame->preExposure);
    put32(dp, 0x34, frame->renderRect.x);
    put32(dp, 0x38, frame->renderRect.y);
    put32(dp, 0x3c, frame->renderRect.width);
    put32(dp, 0x40, frame->renderRect.height);
    putFloat(dp, 0x44, frame->jitterX);
    putFloat(dp, 0x48, frame->jitterY);
    putFloat(dp, 0x4c, frame->motionVectorScaleX);
    putFloat(dp, 0x50, frame->motionVectorScaleY);
    putFloat(dp, 0x54, frame->motionVectorOffsetX);
    putFloat(dp, 0x58, frame->motionVectorOffsetY);
    putFloat(dp, 0x5c, frame->nearZ);
    putFloat(dp, 0x60, frame->farZ);
    dp[0x64] = reset ? 1 : 0;
    dp[0x65] = 0;
    dp[0x66] = static_cast<uint8_t>(frame->perceptualEncoding);
    dp[0x67] = static_cast<uint8_t>(frame->smallParticleMaskBitMask);
    put32(dp, 0x68, frame->optionFlags);
    putFloat(dp, 0x6c, frame->sharpness);

    memset(words, 0, static_cast<size_t>(packet) * sizeof(uint32_t));
    struct DrawCommandBuffer {
        void *data;
        uint32_t sizeInDwords;
        uint32_t reserved;
    } cb{words, packet, 0};
    const int32_t rc = g_exports.getDispatchPackets(bridge->context, &cb, dp);
    if (rc != 0) {
        g_nativeResult.store(rc, std::memory_order_relaxed);
        return rc;
    }
    if (emittedWords) *emittedWords = packet;
    return 0;
}
#endif
