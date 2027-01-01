"""PS5 Pro PSSR: console policy, the size each mode is drawn at, system Psml bridge calls (argument order and return paths), packet splitter, dynamic
loader and VR gate; that the prepared shaders still fit, and that every text says it is not tested."""
from pathlib import Path
import base64
import hashlib
import os
import re
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def compute_nid(name):
    suffix = bytes([0x51, 0x8d, 0x64, 0xa6, 0x35, 0xde, 0xd8, 0xc1,
                    0xe6, 0xb0, 0x39, 0xb1, 0xc3, 0xe5, 0x52, 0x30])
    digest = hashlib.sha1(name.encode() + suffix).digest()[:8][::-1]
    out = base64.b64encode(digest + b"\0\0\0\0\0").decode()[:11]
    return out.replace("/", "-")


POLICY = r'''
#include "host/ps5_console_policy.h"
#include <cassert>
#include <initializer_list>
int main() {
    assert(hos_console_model_for_memory((8LL << 30) - 1) == HOS_CONSOLE_MODEL_UNKNOWN);
    assert(hos_console_model_for_memory(8LL << 30) == HOS_CONSOLE_MODEL_BASE);
    assert(hos_console_model_for_memory(12438LL << 20) == HOS_CONSOLE_MODEL_BASE);
    assert(hos_console_model_for_memory((13056LL << 20) - 1) == HOS_CONSOLE_MODEL_BASE);
    assert(hos_console_model_for_memory(13056LL << 20) == HOS_CONSOLE_MODEL_PRO);
    assert(hos_console_model_for_memory(13654LL << 20) == HOS_CONSOLE_MODEL_PRO);
    assert(hos_console_model_for_memory(16LL << 30) == HOS_CONSOLE_MODEL_PRO);
    assert(hos_console_model_for_memory((16LL << 30) + 1) == HOS_CONSOLE_MODEL_UNKNOWN);
    for (int module : {0, 1}) {
        assert(hos_console_route_for_model(HOS_CONSOLE_MODEL_UNKNOWN, module) == HOS_CONSOLE_ROUTE_2D);
        assert(hos_console_route_for_model(HOS_CONSOLE_MODEL_BASE, module) == (module ? HOS_CONSOLE_ROUTE_QSSR : HOS_CONSOLE_ROUTE_2D));
        assert(hos_console_route_for_model(HOS_CONSOLE_MODEL_PRO, module) == HOS_CONSOLE_ROUTE_PSSR);
    }
    assert(!hos_console_route_matches_model(HOS_CONSOLE_MODEL_UNKNOWN, HOS_CONSOLE_ROUTE_2D));
    assert(hos_console_route_matches_model(HOS_CONSOLE_MODEL_PRO, HOS_CONSOLE_ROUTE_PSSR));
    assert(hos_console_route_matches_model(HOS_CONSOLE_MODEL_BASE, HOS_CONSOLE_ROUTE_QSSR));
    // the PSSR scale row: the five sizes from a third to two thirds that the game draws exactly, the 4K modes' own half in the middle
    const int steps[] = {33, 42, 50, 58, 67};
    for (int i = 0; i < 5; i++) {
        assert(hos_pssr_scale_at(i) == steps[i] && hos_pssr_scale_index(steps[i]) == i);
        assert(hos_pssr_scale_for_saved(steps[i]) == steps[i]);
    }
    // what an earlier test build saved is the size it was drawn at then
    assert(hos_pssr_scale_for_saved(35) == 33 && hos_pssr_scale_for_saved(40) == 42 && hos_pssr_scale_for_saved(45) == 42);
    assert(hos_pssr_scale_for_saved(52) == 50 && hos_pssr_scale_for_saved(60) == 58);
    for (int p : {-1, 0, 30, 44, 720}) assert(hos_pssr_scale_for_saved(p) == 50);
    return 0;
}
'''

BRIDGE = r'''
#include "pssr_vulkan_bridge.h"
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <vector>

static int init_calls, shared_req_calls, shared_create_calls, ctx_req_calls, ctx_create_calls;
static int release_ctx_calls, dispatch_calls, release_mem_calls;
static int load_calls;
static char load_path[192];
static int64_t next_phys = 0x100000000LL;
static int64_t last_end;
static uint64_t shared_blocks_ptr, shared_blocks_start;
static uint32_t shared_blocks_count;
static uint64_t ctx_blocks_ptr;
static uint32_t ctx_blocks_count;
static uint32_t ctx_width, ctx_height;

static uint32_t u32(const void* p, size_t off) { uint32_t v; memcpy(&v, (const uint8_t*)p + off, 4); return v; }
static uint64_t u64(const void* p, size_t off) { uint64_t v; memcpy(&v, (const uint8_t*)p + off, 8); return v; }
static uint16_t u16(const void* p, size_t off) { uint16_t v; memcpy(&v, (const uint8_t*)p + off, 2); return v; }
static float flt(const void* p, size_t off) { float v; memcpy(&v, (const uint8_t*)p + off, 4); return v; }

extern "C" int32_t scePsmlMfsr2Init(void);
extern "C" int32_t scePsmlMfsr2GetSharedResourcesInitRequirement(void*, const void*);
extern "C" int32_t scePsmlMfsr2CreateSharedResources(void*, const void*);
extern "C" int32_t scePsmlMfsr2ReleaseSharedResources(void*);
extern "C" int32_t scePsmlMfsr2GetContextInitRequirement(void*, const void*);
extern "C" int32_t scePsmlMfsr2CreateContext(void*, const void*);
extern "C" int32_t scePsmlMfsr2ReleaseContext(void*);
extern "C" int32_t scePsmlMfsr2GetDispatchPacketsSizeInDwords(void*, uint32_t*);
extern "C" int32_t scePsmlMfsr2GetDispatchPackets(void*, void*, const void*);
extern "C" {
const char* sceKernelGetFsSandboxRandomWord(void) { return "system"; }
int sceKernelLoadStartModule(const char* path, size_t args, const void* argp, uint32_t flags, const void* option, int* result) {
    assert(args == 0 && !argp && flags == 0 && !option && result);
    load_calls++;
    snprintf(load_path, sizeof load_path, "%s", path);
    if (getenv("FAIL_LOAD")) return -2147352562;
    return 0x42;
}
int sceKernelDlsym(int handle, const char* name, void** addr) {
    assert(handle == 0x42 && name && addr);
    struct Entry { const char* nid; void* fn; };
    static const Entry entries[] = {
        {"o+NM86gEwFE", (void*)&scePsmlMfsr2Init},
        {"1ic5q-kdOsc", (void*)&scePsmlMfsr2GetSharedResourcesInitRequirement},
        {"gMduXCLYrNg", (void*)&scePsmlMfsr2CreateSharedResources},
        {"0GAw7SmkwII", (void*)&scePsmlMfsr2ReleaseSharedResources},
        {"5z2gBlqxJ+0", (void*)&scePsmlMfsr2GetContextInitRequirement},
        {"m9JLPc3wOQw", (void*)&scePsmlMfsr2CreateContext},
        {"Kyy1baXgaVU", (void*)&scePsmlMfsr2ReleaseContext},
        {"ZLL31lzzxr4", (void*)&scePsmlMfsr2GetDispatchPacketsSizeInDwords},
        {"lrJwpLjKXRc", (void*)&scePsmlMfsr2GetDispatchPackets},
    };
    for (const Entry& e : entries) if (!strcmp(name, e.nid)) { *addr = e.fn; return 0; }
    *addr = nullptr;
    return (int)0x80020003;   // (plain names are NID-only on firmware: the NID fallback must resolve them)
}
int64_t sceKernelGetDirectMemorySize(void) { return 13LL << 30; }   // > 32 bits: must stay 64-bit
int32_t sceKernelAllocateDirectMemory(int64_t start, int64_t end, size_t len, size_t align, int type, int64_t* at) {
    assert(start == 0 && end == (13LL << 30));   // catches a 32-bit truncation of the direct pool size
    assert(type == 12 && (align & (align - 1)) == 0 && align >= 0x200000);
    assert(len > 0 && (len % align) == 0);
    *at = next_phys;
    next_phys += (int64_t)len;
    last_end = *at + (int64_t)len;
    return 0;
}
int32_t sceKernelReleaseDirectMemory(int64_t start, size_t len) {
    assert(start >= 0x100000000LL && len > 0 && start + (int64_t)len <= last_end);
    release_mem_calls++;
    return 0;
}
int32_t scePsmlMfsr2Init(void) {
    init_calls++;
    if (getenv("FAIL_INIT")) return 0x8a8a0012;
    return 0;
}
int32_t scePsmlMfsr2GetSharedResourcesInitRequirement(void* req, const void* params) {
    shared_req_calls++;
    assert(u32(params, 0x00) == 0 && u32(params, 0x04) == 0);
    assert(u16(params, 0x18) == 3840 && u16(params, 0x1a) == 2160 && u32(params, 0x1c) == 0);
    uint64_t* r = (uint64_t*)req;
    r[0] = 0x200000; r[1] = 0x200000; r[2] = 2;
    return 0;
}
int32_t scePsmlMfsr2CreateSharedResources(void* out, const void* params) {
    shared_create_calls++;
    shared_blocks_ptr = u64(params, 0x08);
    shared_blocks_count = u32(params, 0x10);
    assert(shared_blocks_ptr && shared_blocks_count == 2 && u32(params, 0x1c) == 0);
    const uint64_t* blocks = (const uint64_t*)(uintptr_t)shared_blocks_ptr;
    shared_blocks_start = blocks[0];
    assert(blocks[2] == blocks[0] + 0x200000 && blocks[3] == 0x200000);
    *(void**)out = (void*)0x1234;
    return 0;
}
int32_t scePsmlMfsr2ReleaseSharedResources(void*) { assert(!"the shared resources last for the process"); return 0; }
int32_t scePsmlMfsr2GetContextInitRequirement(void* req, const void* params) {
    ctx_req_calls++;
    assert(u32(params, 0x00) == 0 && u32(params, 0x04) == 0);
    assert(u64(params, 0x08) == 0x1234);
    ctx_width = u16(params, 0x28), ctx_height = u16(params, 0x2a);
    assert(u32(params, 0x2c) == 0);
    uint64_t* r = (uint64_t*)req;
    r[0] = 0x200000; r[1] = 0x200000; r[2] = 1;
    return 0;
}
int32_t scePsmlMfsr2CreateContext(void* out, const void* params) {
    ctx_create_calls++;
    ctx_blocks_ptr = u64(params, 0x10);
    ctx_blocks_count = u32(params, 0x18);
    assert(ctx_blocks_ptr && ctx_blocks_count == 1);
    *(void**)out = (void*)0x5678;
    return 0;
}
int32_t scePsmlMfsr2ReleaseContext(void* ctx) { assert(ctx == (void*)0x5678); release_ctx_calls++; return 0; }
int32_t scePsmlMfsr2GetDispatchPacketsSizeInDwords(void* ctx, uint32_t* out) {
    assert(ctx == (void*)0x5678 && out);
    *out = 0x800;
    return 0;
}
int32_t scePsmlMfsr2GetDispatchPackets(void* ctx, void* buffer, const void* params) {
    dispatch_calls++;
    assert(ctx == (void*)0x5678 && buffer && params);
    struct DrawCommandBuffer { void* data; uint32_t sizeInDwords; uint32_t reserved; };
    DrawCommandBuffer* cb = (DrawCommandBuffer*)buffer;
    assert(cb->data && cb->sizeInDwords == 0x800);
    const uint64_t out_desc = u64(params, 0x00), col_desc = u64(params, 0x08);
    const uint64_t mom_desc = u64(params, 0x10), dep_desc = u64(params, 0x18);
    assert(out_desc && col_desc && mom_desc && dep_desc && u64(params, 0x20) == 0 && u64(params, 0x28) == 0);
    assert((((const uint32_t*)(uintptr_t)out_desc)[0]) == 0xa1 && ((const uint32_t*)(uintptr_t)col_desc)[0] == 0xb2);
    assert((((const uint32_t*)(uintptr_t)mom_desc)[0]) == 0xc3 && ((const uint32_t*)(uintptr_t)dep_desc)[0] == 0xd4);
    assert(flt(params, 0x30) == 1.0f);
    assert(u32(params, 0x34) == 3 && u32(params, 0x38) == 4 && u32(params, 0x3c) == 1920 && u32(params, 0x40) == 1080);
    assert(flt(params, 0x44) == 0.25f && flt(params, 0x48) == -0.5f);
    assert(flt(params, 0x4c) == 1.0f && flt(params, 0x50) == 1.0f && flt(params, 0x54) == 0.0f && flt(params, 0x58) == 0.0f);
    assert(flt(params, 0x5c) == 10.0f && flt(params, 0x60) == 12000.0f);
    assert(((const uint8_t*)params)[0x64] == 1 && ((const uint8_t*)params)[0x65] == 0);
    assert(((const uint8_t*)params)[0x66] == 0 && ((const uint8_t*)params)[0x67] == 0);
    assert(u32(params, 0x68) == 10 && flt(params, 0x6c) == 0.15f);
    ((uint32_t*)cb->data)[0] = 0xc0001000u;
    ((uint32_t*)cb->data)[1] = 0xdeadbeefu;
    return 0;
}
}
#include "pssr_stream.h"

int main() {
    if (getenv("FAIL_LOAD")) {
        assert(pssrBridgeModuleInit() == (int32_t)-2147352562 && load_calls == 3 && init_calls == 0);
        assert(pssrBridgeModuleInit() == (int32_t)-2147352562 && load_calls == 3);   // cached failure
        assert(pssrBridgeNativeResult() == (int32_t)-2147352562);
        PssrBridge* b = nullptr;
        assert(pssrBridgeCreate(1920, 1080, 0, &b) == PSSR_BRIDGE_ERR_MODULE_INIT && !b);
        return puts("OK"), 0;
    }
    if (getenv("FAIL_INIT")) {
        assert(pssrBridgeModuleInit() == (int32_t)0x8a8a0012 && init_calls == 1);
        assert(pssrBridgeModuleInit() == (int32_t)0x8a8a0012 && init_calls == 1);   // cached failure
        assert(pssrBridgeNativeResult() == (int32_t)0x8a8a0012);
        PssrBridge* b = nullptr;
        assert(pssrBridgeCreate(1920, 1080, 0, &b) == PSSR_BRIDGE_ERR_MODULE_INIT && !b);
        return puts("OK"), 0;
    }
    assert(pssrBridgeModuleInit() == 0 && init_calls == 1 && load_calls == 1);
    assert(!strcmp(load_path, "/system/common/lib/libScePsml.sprx"));
    assert(pssrBridgeModuleInit() == 0 && init_calls == 1 && load_calls == 1);   // cached success
    PssrBridge* bridge = nullptr;
    assert(pssrBridgeCreate(3840, 2160, 0, &bridge) == 0 && bridge);
    assert(init_calls == 1 && shared_req_calls == 1 && shared_create_calls == 1 && ctx_req_calls == 1 && ctx_create_calls == 1);
    assert(ctx_width == 3840 && ctx_height == 2160);
    assert(pssrBridgePacketWords(bridge) == 0x800);
    assert(pssrBridgeBytes(bridge) == (2ull * 0x200000) + 0x200000);
    // a second context reuses the one system shared-resource object (the module permits only one)
    ctx_width = ctx_height = 0;
    PssrBridge* second = nullptr;
    assert(pssrBridgeCreate(1920, 1080, 0, &second) == 0 && second);
    assert(shared_req_calls == 1 && shared_create_calls == 1 && ctx_req_calls == 2 && ctx_create_calls == 2);
    // that context passed its own output size
    assert(ctx_width == 1920 && ctx_height == 1080);

    QssrBridgeImage out{}, col{}, mom{}, depth{};
    out.descriptor[0] = 0xa1; col.descriptor[0] = 0xb2; mom.descriptor[0] = 0xc3; depth.descriptor[0] = 0xd4;
    QssrBridgeFrame f{};
    f.output = &out, f.color = &col, f.motion = &mom, f.depth = &depth;
    f.preExposure = 1.0f;
    f.renderRect = {3, 4, 1920, 1080};
    f.jitterX = 0.25f, f.jitterY = -0.5f;
    f.motionVectorScaleX = f.motionVectorScaleY = 1.0f;
    f.nearZ = 10.0f, f.farZ = 12000.0f;
    f.optionFlags = 10, f.sharpness = 0.15f;
    uint32_t words[0x800]{}, emitted = 0;
    assert(pssrBridgeDispatch(bridge, &f, 1, words, 0x800, &emitted) == 0 && emitted == 0x800 && dispatch_calls == 1);
    assert(words[0] == 0xc0001000u && words[1] == 0xdeadbeefu);
    assert(pssrBridgeDispatch(bridge, &f, 0, words, 0x7ff, &emitted) == PSSR_BRIDGE_ERR_INVALID_ARGUMENT);
    f.mask = &out;
    assert(pssrBridgeDispatch(bridge, &f, 0, words, 0x800, &emitted) == PSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT);
    f.mask = nullptr;
    assert(pssrBridgeDispatch(nullptr, &f, 0, words, 0x800, &emitted) == PSSR_BRIDGE_ERR_INVALID_ARGUMENT);

    // packet splitter: skip NOP data and filler words, keep command packets whole and ordered
    uint32_t cmd_words[5] = {0xc0017600u, 0x11u, 0x22u, 0xc0001500u, 0x33u};
    pssr_stream::Frame pf{cmd_words, 5};
    std::vector<uint32_t> pieces;
    assert(pssr_stream::pieces(pf, [&](const uint32_t* p, uint32_t n) { pieces.insert(pieces.end(), p, p + n); }));
    assert(pieces.size() == 5 && pieces[0] == 0xc0017600u && pieces[4] == 0x33u);
    uint32_t with_data[8] = {0xc0017600u, 0x11u, 0x22u, 0xc0021000u, 0xaau, 0xbbu, 0xccu, 0xffff1000u};
    pssr_stream::Frame df{with_data, 8};
    pieces.clear();
    assert(pssr_stream::pieces(df, [&](const uint32_t* p, uint32_t n) { pieces.insert(pieces.end(), p, p + n); }));
    assert(pieces.size() == 3 && pieces[0] == 0xc0017600u);
    uint32_t data[5] = {0xc0017600u, 1, 2, 0xc0021000u, 3};
    pssr_stream::Frame bad{data, 5};
    assert(!pssr_stream::known(bad));   // truncated NOP data packet

    // the driver takes 255 words in line: a longer command is refused before anything is recorded. Data stays in the block, of any size
    for (uint32_t n : {255u, 256u, 301u}) {
        std::vector<uint32_t> big(n + 700, 0);
        big[0] = 0xc0000000u | (n - 2) << 16 | 0x76u << 8;                 // (one command of n words)
        big[n] = 0xc0000000u | (700u - 5 - 2) << 16 | 0x10u << 8;          // (695 words of data)
        big[n + 695] = 0xc0031500u;                                        // (a dispatch, 5 words)
        const pssr_stream::Frame frame{big.data(), (uint32_t)big.size()};
        uint32_t sent = 0, largest = 0;
        const bool took = pssr_stream::pieces(frame, [&](const uint32_t*, uint32_t count) { sent += count, largest = count > largest ? count : largest; });
        assert(took == (n <= 255) && pssr_stream::known(frame) == took);
        assert(took ? sent == n + 5 && largest <= 255 : sent == 0);
    }
    // and never more than a block holds
    std::vector<uint32_t> full(qssr_stream::kBlockWords + 1, 0xffff1000u);
    full[0] = 0xc0031500u;
    assert(pssr_stream::known({full.data(), qssr_stream::kBlockWords}) && !pssr_stream::known({full.data(), qssr_stream::kBlockWords + 1}));

    pssrBridgeDestroy(second);
    assert(release_ctx_calls == 1);
    pssrBridgeDestroy(bridge);
    assert(release_ctx_calls == 2 && release_mem_calls == 2);
    return puts("OK"), 0;
}
'''


# The sizes the 3D is drawn at, from the menu's own functions: <model> <picture mode> <lines of the whole picture> <VR picture or -1> <PSSR scale>
SIZES = r'''
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "gpu/vk/upscaler_rows.h"
#include "gpu/vk/ps5_menu_rows.h"
#include "host/ps5_picture_mode.h"
#include "host/ps5_vr_picture.h"
#include "host/ps5_console_policy.h"
using namespace mkwvk;
namespace ur = mkwvk::upscaler_rows;
namespace drs { std::atomic<int> g_size{0}; }
static int model, run, lines, worn;
struct Out { uint32_t w, h; };
static Out shown_output() { return {(uint32_t)lines * 16 / 9, (uint32_t)lines}; }
static struct { int resolution; } opts;
static int picture_mode_run() { return run; }
static int whole_height() { return lines; }
static bool vr_worn() { return worn >= 0; }
static int vr_picture_now() { return worn; }
static int upscaler() { return ur::FSR4; }
static bool console_pro() { return model == HOS_CONSOLE_MODEL_PRO; }
//MENU
int main(int, char** v) {
    model = atoi(v[1]), run = atoi(v[2]), lines = atoi(v[3]), worn = atoi(v[4]), pssr_scale = atoi(v[5]);
    opts.resolution = mode_share(hos_picture_modes[run], hos_picture_modes[run].share);   // (menu_init)
    uint32_t w, h;
    game_size(resolution_scale() / 10000.0f, w, h);
    std::printf("%u %d %s\n", h, (int)pssr_scales(), pssr_scales() ? tx_pssr_scale(pssr_scale) : "-");
}
'''


def function(text, head):
    """One function of the source, from its head to its closing brace"""
    at = text.index("\n" + head) + 1
    line = text[at:text.index("\n", at)]
    return line + "\n" if line.endswith("}") else text[at:text.index("\n}\n", at) + 3]


def sizes(d, cxx):
    """Every Picture mode and VR picture keeps its own size on a PS5 Pro; the PSSR scale is the 4K modes', and no two of its steps draw the same"""
    menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text()
    heads = ("int twelfths(float scale) {", "void game_size(float scale, uint32_t& w, uint32_t& h) {", "int share_of(int drawn, int height) {", "int vr_share() {",
             "bool mode_resized(", "int mode_share(", "int pssr_scale = ", "bool pssr_scales() {", "int pssr_value(int percent) {", "const char* tx_pssr_scale(int v) {",
             "int render_value() {", "int resolution_scale() {")
    parts = []
    for head in heads:
        part = function(menu, head) if "{" in head or "(" in head else menu[menu.index("\n" + head) + 1:menu.index("\n", menu.index("\n" + head) + 1)] + "\n"
        parts.append("static " + part)
    (d / "sizes.cpp").write_text(SIZES.replace("//MENU", "\n".join(parts)))
    subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wno-unused-function", "-iquote", str(ROOT), str(d / "sizes.cpp"), "-o", str(d / "sizes")], check=True)

    def drawn(model, mode, lines, vr=-1, scale=50):
        h, row, text = subprocess.run([str(d / "sizes"), *map(str, (model, mode, lines, vr, scale))], check=True, capture_output=True, text=True).stdout.strip().split(" ", 2)
        return int(h), row == "1", text

    base, pro = 1, 2
    own = {0: (1080, 900), 1: (1440, 1440), 2: (1440, 960), 3: (2160, 1080), 4: (2160, 1080), 5: (2160, 1080)}
    for mode, (lines, want) in own.items():
        for model in (base, pro):
            h, row, _ = drawn(model, mode, lines)
            assert h == want and row == (model == pro and lines == 2160), (model, mode, h, row)
    steps = {33: 720, 42: 900, 50: 1080, 58: 1260, 67: 1440}
    for scale, want in steps.items():
        for mode, (lines, size) in own.items():
            assert drawn(base, mode, lines, scale=scale)[0] == size, (mode, scale)
            h, row, text = drawn(pro, mode, lines, scale=scale)
            assert h == (want if lines == 2160 else size), (mode, scale, h)
            if row:
                assert text == "%d%% (%dx%d)" % (scale, want * 16 // 9, want), text   # (what the row says is what is drawn)
    for vr, (lines, want) in enumerate(((1440, 720), (1440, 720), (2160, 720), (2160, 1080))):
        for scale in steps:
            for mode in own:
                assert drawn(pro, mode, lines, vr, scale)[0] == drawn(base, mode, lines, vr, scale)[0] == want, (vr, scale, mode)
    # the TV with the whole picture of a 1440p VR picture: as many lines as the step has at 4K, or the nearest size there is
    assert [drawn(pro, 5, 1440, scale=s)[0] for s in steps] == [720, 960, 1080, 1200, 1440]


def prepared_data():
    """Nothing of PSSR in a file the prepared shaders are bound to: a finished package would no longer fit the source"""
    names = runpy.run_path(str(ROOT / "nx2/fsr4_sets.py"))
    bound = [*names["RECIPE"], *names["RENDERER"], "gpu/renderer_kernels.h", "gpu/offline_program_bank.cpp", "host/nvn_depth_mode.h"]
    bound += [p.relative_to(ROOT).as_posix() for folder, kind in (("gpu/vk", "*.h"), ("gpu", "offline*.h")) for p in sorted((ROOT / folder).glob(kind))]
    bound += ["gpu/vk/" + n for n in ("vk_progcache.cpp", "vk_shader.cpp", "vk_bank.cpp")]
    for name in bound:
        assert not re.search("pssr", (ROOT / name).read_text(errors="replace"), re.I), name


def texts():
    """Nobody has played this on a PS5 Pro: every text that offers it says so"""
    for name in ("README.md", "docs/building.md", "docs/configuration.md", "docs/headset.md", "docs/menu-settings.md", "builder/guide.go", "builder/build.go", "builder/main.go"):
        text = (ROOT / name).read_text()
        assert "PS5 Pro" in text and re.search(r"experimental[^.|\n]*not (?:been )?tested", text), name
    for name in ("README.md", "builder/guide.go"):
        assert not re.search(r"PS5 Pro (?:runs|offers)|and on PS5 Pro with", (ROOT / name).read_text()), name


def main():
    prepared_data()
    texts()
    bridge = ROOT / "gpu/pssr"
    clangxx = os.environ.get("CXX", "clang++")
    headers = os.environ.get("VULKAN_HEADERS", "")
    if not headers:
        for candidate in ("/opt/homebrew/Cellar/vulkan-headers/1.4.370.0/include",
                          str(ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"),
                          "/usr/include"):
            if (Path(candidate) / "vulkan/vulkan.h").is_file():
                headers = candidate
                break
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "policy.cpp").write_text(POLICY)
        (d / "bridge.cpp").write_text(BRIDGE)
        subprocess.run([clangxx, "-std=c++20", "-O1", "-Wall", "-iquote", str(ROOT), str(d / "policy.cpp"), "-o", str(d / "policy")], check=True)
        subprocess.run([str(d / "policy")], check=True)
        sizes(d, clangxx)
        cmd = [clangxx, "-std=c++20", "-O1", "-Wall", "-DHOOKSHOT_QSSR", "-I", str(bridge), "-I", str(ROOT / "gpu/vk"),
               "-I", str(ROOT / "third_party/qssr")] + (["-I", headers] if headers else []) + \
              [str(d / "bridge.cpp"), str(bridge / "pssr_vulkan_bridge.cpp"), "-o", str(d / "bridge")]
        subprocess.run(cmd, check=True)
        for env in ({}, {"FAIL_INIT": "1"}, {"FAIL_LOAD": "1"}):
            r = subprocess.run([str(d / "bridge")], env=dict(os.environ, **env), check=True, capture_output=True, text=True)
            assert r.stdout.strip() == "OK", (env, r.stdout, r.stderr)

    # module-level Mfsr2 NID-only exports named by the provider stub and the bridge
    expected = {
        "scePsmlMfsr2Init": "o+NM86gEwFE",
        "scePsmlMfsr2GetSharedResourcesInitRequirement": "1ic5q-kdOsc",
        "scePsmlMfsr2CreateSharedResources": "gMduXCLYrNg",
        "scePsmlMfsr2ReleaseSharedResources": "0GAw7SmkwII",
        "scePsmlMfsr2GetContextInitRequirement": "5z2gBlqxJ+0",
        "scePsmlMfsr2CreateContext": "m9JLPc3wOQw",
        "scePsmlMfsr2ReleaseContext": "Kyy1baXgaVU",
        "scePsmlMfsr2GetDispatchPacketsSizeInDwords": "ZLL31lzzxr4",
        "scePsmlMfsr2GetDispatchPackets": "lrJwpLjKXRc",
    }
    src = (ROOT / "gpu/pssr/pssr_vulkan_bridge.cpp").read_text()
    for name, nid in expected.items():
        assert compute_nid(name) == nid
        assert name in src and f'"{nid}"' in src
    # the direct-memory size API returns 64 bits on the console; never read it into int
    assert 'extern "C" int64_t sceKernelGetDirectMemorySize(void);' in src
    # no mandatory libScePsml import: loaded through libkernel only on PS5 Pro, resolved by NID via sceKernelDlsym
    assert 'extern "C" int32_t scePsmlMfsr2' not in src
    assert "sceKernelLoadStartModule" in src and "sceKernelDlsym" in src and "sceKernelGetFsSandboxRandomWord" in src
    assert not (ROOT / "ps5/stubs/libScePsml_link_stub.c").exists()
    sh = (ROOT / "ps5/tools/link.sh").read_text()
    py = (ROOT / "ps5/tools/link.py").read_text()
    assert "libScePsml" not in sh and "libScePsml" not in py
    assert "libScePsml.so" not in sh and "libScePsml.so" not in py

    # VR can start only after a native-upscaled frame succeeded; startup availability alone is not enough
    qssr = (ROOT / "gpu/vk/vk_qssr_ps5.cpp").read_text()
    ready = qssr[qssr.index("bool qssr_vr_ready() {"):]
    ready = ready[:ready.index("\n}") + 2]
    assert "qssr_vr_available()" in ready and "st().drew.load" in ready and "st().gone.load" in ready
    assert "s.drew.store(true" in qssr[qssr.index("bool evaluate("):]
    assert "s.drew.store(false" in qssr[qssr.index("void give_up("):]
    session = (ROOT / "gpu/headset/session.cpp").read_text()
    start = session[session.index("void start() {"):]
    start = start[:start.index("\n}\n")]
    assert start.index("upscaler_ready()") < start.index("started.exchange(true)")
    assert "upscaler_available()" in session[session.index("extern \"C\" int hos_headset_connected"):]
    # the PS VR2 eye passes take the scene's actual sizes (no fixed 960x1080 eye input assumption)
    world = (ROOT / "gpu/headset/world.cpp").read_text()
    assert "960" not in world and "1080" not in world
    assert "s.scene.w" in world and "s.nearness.w" in world
    print("PASS: PS5 Pro PSSR bridge, policy, sizes, packet stream, dynamic loader and VR gate")


if __name__ == "__main__":
    main()
