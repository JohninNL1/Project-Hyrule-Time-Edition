"""A QSSR frame recorded into the game's own command stream (gpu/vk/qssr_stream.cpp): the real file around the real, unchanged bridge source, with a
stand-in for the console's module, its memory and the driver's stream. What is asked of it: a frame's commands come out without a submit and without a
wait; each frame has a block of its own; what the commands point at stays in that block; the pieces are whole packets of a size the driver writes in
line, in order, and hold every command; a command this was not tested with refuses the frame before anything is recorded; a new history is asked for
with the module's own parameter; the driver's update of the one marked address becomes commands, every other one stays what it was; the module stays loaded while a context may use
it; and the two registers in which the driver keeps its compute scratch memory, which a frame overwrites, have the driver's values again after it.

python -I -B tests/test_ps5_qssr_stream.py [--cxx g++] [--bridge third_party/qssr] [--mesa PS5_Mesa]     (x86-64 Linux: the bridge has clflush)
"""
import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = r"""
#include "qssr_stream.h"
#include "pssr_stream.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <vector>
#include <sys/mman.h>
#ifdef MESA
#include "ac_cmdbuf_base.h"
#endif
#define CHECK(x) ((x) ? void() : (std::printf("line %d: %s\n", __LINE__, #x), std::exit(1)))

#ifdef FLUSHES
static std::set<uintptr_t> flushed;   // (the cache lines written back to memory)
extern "C" void test_flushed(uintptr_t line) { flushed.insert(line); }
#endif
// ---- the console: direct memory, a module with its functions at fixed places, no submit and no wait allowed
static int maps, frees, dispatches, loads, unloads;
static uint32_t odd_packet, exposure_header = 0xc0055000;
static int exposures = 1, exposure_late;   // (what the module sends for its own exposure: that often, and after the first dispatch instead of before it)
extern "C" {
int64_t sceKernelGetDirectMemorySize(void) { return 1ll << 33; }
int32_t sceKernelAllocateDirectMemory(int64_t, int64_t, size_t, size_t, int, int64_t* at) { *at = 0x1000 * ++maps; return 0; }
int32_t sceKernelMapDirectMemory(void** at, size_t n, int prot, int, int64_t, size_t align) {
    CHECK(prot == 0x33);
    *at = aligned_alloc(align < 64 ? 64 : align, (n + align - 1) / align * align);
    return 0;
}
int32_t sceKernelReleaseDirectMemory(int64_t, size_t) { frees++; return 0; }
int32_t sceKernelMprotect(const void*, size_t, int) { return 0; }
int32_t sceKernelUsleep(uint32_t) { CHECK(!"a wait"); return 0; }
int32_t sceAgcDriverSubmitDcb(void*) { CHECK(!"a submit"); return 0; }
int32_t sceAgcSuspendPoint(void) { CHECK(!"a suspend point"); return 0; }
int sceKernelStopUnloadModule(int, size_t, const void*, uint32_t, const void*, int*) { unloads++; return 0; }
}
struct AgcBuffer { uint32_t *bottom, *top, *up, *down; };
static int32_t ok1() { return 0; }
static int32_t need(void* out, const void*, const void*, const void*) {
    uint64_t v[2] = {0x10000, 0x10000};
    std::memcpy(out, v, sizeof v);
    return 0;
}
static int32_t make(void** out, const void*, const void*, const void*) { static int c; *out = &c; return 0; }
static void put(uint32_t*& at, uint32_t op, std::vector<uint32_t> body) {
    *at++ = 3u << 30 | (uint32_t)(body.size() - 1) << 16 | op << 8;
    for (uint32_t v : body) *at++ = v;
}
constexpr int kDispatches = 200;
static int32_t dispatch(const void*, void* buffer, const void* dp) {
    AgcBuffer& b = *(AgcBuffer*)buffer;
    float jitter; std::memcpy(&jitter, (const char*)dp + 0x44, 4);
    uint32_t bits; std::memcpy(&bits, &jitter, 4);
    uint32_t* const data = b.up;
    std::vector<uint32_t> constants(587);
    constants[15] = bits;
    CHECK(((const uint8_t*)dp)[0x65] == 0 && ((const uint8_t*)dp)[0x64] <= 1);
    constants[39] = 0x2c | ((const uint8_t*)dp)[0x64];                       // (the shaders' flags: bit 0, the history is not to be used)
    constants[586] = dispatches == 0 || ((const uint8_t*)dp)[0x64];
    put(b.up, 0x10, constants);
    uint32_t options; std::memcpy(&options, (const char*)dp + 0x68, 4);
    const auto exposure = [&] {   // (DMA_DATA, seven words: as the module's frames have it on a console with automatic exposure)
        for (int i = 0; (options & 2) && i < exposures; i++) { *b.up++ = exposure_header; for (uint32_t k = 0; k < (exposure_header >> 16 & 0x3fff) + 1; k++) *b.up++ = 0xa0 + k; }
    };
    if (!exposure_late) exposure();
    const uint64_t at = (uint64_t)(uintptr_t)(data + 1);
    for (int i = 0; i < kDispatches; i++) {
        put(b.up, 0x76, {0x240, (uint32_t)at, (uint32_t)(at >> 32), (uint32_t)i});
        put(b.up, 0x15, {1, 1, 1, 0x41});
        if (i == 0 && exposure_late) exposure();
        if (i == 50) put(b.up, 0x10, std::vector<uint32_t>(1755, 7));
        if (i == 60) *b.up++ = 0xffff1000;
    }
    if (odd_packet) put(b.up, odd_packet, {0, 0, 0});
    put(b.up, 0x10, std::vector<uint32_t>(5449, 9));
    dispatches++;
    return 0;
}
extern "C" int32_t sceKernelGetModuleInfo(int32_t, void* info) {
    static uint8_t* page;
    if (!page) {
        page = (uint8_t*)mmap(nullptr, 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        void* const f[8] = {(void*)ok1, (void*)need, (void*)make, (void*)ok1, (void*)need, (void*)make, (void*)ok1, (void*)dispatch};
        for (int i = 0; i < 8; i++) {   // (movabs rax, f; jmp rax)
            uint8_t* p = page + 0xd0 + 16 * i;
            p[0] = 0x48, p[1] = 0xb8, std::memcpy(p + 2, &f[i], 8), p[10] = 0xff, p[11] = 0xe0;
        }
    }
    struct Info { size_t size; char name[256]; struct { void* at; uint32_t size; int32_t prot; } seg[4]; uint32_t count; uint8_t print[20]; }* i = (Info*)info;
    i->count = 1, i->seg[0].at = page;
    return 0;
}
extern "C" int sceKernelLoadStartModule(const char*, size_t, const void*, uint32_t, const void*, int*) { return ++loads == 1 ? -2147352568 : 5; }
VKAPI_ATTR VkResult VKAPI_CALL vkQueueWaitIdle(VkQueue) { CHECK(!"a wait for the queue"); return VK_SUCCESS; }

// ---- the driver
struct Cs { uint32_t cdw, max_dw, reserved_dw; uint32_t* buf; bool roll; };
static int written;
extern "C" void __real_ac_emit_cp_write_data(void*, uint32_t, uint32_t, uint64_t, uint32_t, const uint32_t*, bool) { written++; }
extern "C" void __wrap_ac_emit_cp_write_data(void*, uint32_t, uint32_t, uint64_t, uint32_t, const uint32_t*, bool);
extern "C" void qssrStreamSubmitting(const void* description);
/// One submit, as the console's driver sends it: its own start (with where its scratch memory is, once a shader needs any), then the game's commands
static void submit(std::vector<uint32_t> w) {
    struct { const uint32_t* words; uint32_t count; } d{w.data(), (uint32_t)w.size()};
    qssrStreamSubmitting(&d);
}
static std::vector<uint32_t> start_of(uint32_t lo, uint32_t hi) {
    std::vector<uint32_t> w = {0xc0004600, 0x407, 0xc0027600, 0x216, ~0u, ~0u, 0xffff1000, 0x80000000, 0xc0017900, 0x100, 0};
    if (hi) w.insert(w.end(), {0xc0027600, 0x240, lo, hi, 0xc0017600, 0x218, 0x3000});
    return w;
}

int main() {
#ifdef MESA
    static_assert(offsetof(ac_cmdbuf, cdw) == offsetof(Cs, cdw) && offsetof(ac_cmdbuf, max_dw) == offsetof(Cs, max_dw) &&
                  offsetof(ac_cmdbuf, buf) == offsetof(Cs, buf));
#endif
    namespace qs = qssr_stream;
    const QssrBridgeParams params{3840, 2160, 0, nullptr, 0, 0};
    QssrBridge* bridge = nullptr;
    CHECK(qs::create((VkPhysicalDevice)1, (VkDevice)2, (VkQueue)3, 0, params, &bridge) == QSSR_BRIDGE_ERR_MODULE_LOAD && !bridge);   // (the loader refuses it)
    CHECK(qs::create((VkPhysicalDevice)1, (VkDevice)2, (VkQueue)3, 0, params, &bridge) == 0 && bridge && loads == 2);
    // (a second context while the first is under way, and the first let go: the module both run in stays where it is)
    QssrBridge* other = nullptr;
    CHECK(qs::create((VkPhysicalDevice)1, (VkDevice)2, (VkQueue)3, 0, params, &other) == 0 && other && loads == 2);
    qs::destroy(other);
    CHECK(unloads == 0);
    qs::Block a, b;
    CHECK(qs::make_block(a) && qs::make_block(b) && a.words != b.words);
    QssrBridgeImage image{};
    image.image = (VkImage)9;
    QssrBridgeFrame f;
    qs::defaults(f, 3840, 2160);
    f.output = f.color = f.motion = f.depth = &image;

    submit(start_of(1, 2));                                                  // (before the first frame: nothing is kept yet, and nothing breaks)

    // a frame: made in its own block, nothing sent, nothing waited for
    qs::Frame one, two;
    f.jitterX = 0.25f;
    CHECK(qs::emit(bridge, f, a, false, one) == 0 && dispatches == 1);
    CHECK(one.words == a.words && one.count == 588 + kDispatches * 10 + 1756 + 1 + 5450 + 5);
    const std::vector<uint32_t> kept(a.words, a.words + one.count);
    f.jitterX = 0.5f;
    CHECK(qs::emit(bridge, f, b, false, two) == 0 && two.words == b.words && two.count == one.count);
    CHECK(!std::memcmp(kept.data(), a.words, kept.size() * 4));              // (the first frame's, still in flight, is untouched)
    float x; std::memcpy(&x, a.words + 16, 4); CHECK(x == 0.25f);
    std::memcpy(&x, b.words + 16, 4); CHECK(x == 0.5f);
    CHECK((uint32_t)(uintptr_t)(b.words + 1) == b.words[590]);               // (and each points into its own block)

    // a new history: the module's own parameter, for that one frame, whichever thread and context
    CHECK(a.words[40] == 0x2c && b.words[40] == 0x2c && a.words[587] == 1 && b.words[587] == 0);
    CHECK(qs::emit(bridge, f, b, true, two) == 0 && b.words[40] == 0x2d && b.words[587] == 1);
    CHECK(qs::emit(bridge, f, b, false, two) == 0 && b.words[40] == 0x2c && b.words[587] == 0);

    // the pieces: every command once and in order, whole packets, no data, each of a size written in line
    std::vector<uint32_t> sent, wanted;
    int n = 0;
    CHECK(qs::pieces(one, [&](const uint32_t* w, uint32_t count) {
        CHECK(count && count * 4 < 1024 && w[0] >> 30 == 3 && (w[0] >> 8 & 0xff) != 0x10);
        uint32_t at = 0;
        while (at < count) at += (w[at] >> 16 & 0x3fff) + 2;
        CHECK(at == count);
        sent.insert(sent.end(), w, w + count), n++;
    }));
    for (uint32_t at = 0; at < one.count;) {
        const uint32_t h = one.words[at], len = h == 0xffff1000 ? 1 : (h >> 16 & 0x3fff) + 2;
        if ((h >> 8 & 0xff) != 0x10) wanted.insert(wanted.end(), one.words + at, one.words + at + len);
        at += len;
    }
    CHECK(sent == wanted && sent.size() == kDispatches * 10 + 5 && n >= 8 && n <= 13);

    // the frame wrote over COMPUTE_USER_DATA_0 and _1, where the driver has its scratch memory: its last command loads them back, from a place the
    // driver's own values are copied to at each submit. (LOAD_SH_REG_INDEX as the module's own: pairs of a register and its value. Its count is in words or in
    // pairs: right either way)
    {
        const uint32_t* const l = &sent[sent.size() - 5];
        CHECK(l[0] == 0xc0036300 && (l[1] & 3) == 0 && l[3] == 0x80000000 && l[4] == 4);
        const uint32_t* const at = (const uint32_t*)(uintptr_t)(l[1] | (uint64_t)l[2] << 32);
        const auto holds = [&](uint32_t lo, uint32_t hi) {
            for (int i = 0; i < 8; i += 4) if (at[i] != 0x240 || at[i + 1] != lo || at[i + 2] != 0x241 || at[i + 3] != hi) return false;
            return true;
        };
        CHECK(qs::emit(bridge, f, b, false, two) == 0 && !std::memcmp(&two.words[two.count - 5], l, 20) && holds(0, 0));   // (the same place for every frame; no scratch memory yet)
        auto w = start_of(0x111000, 0x80000002);
        w.insert(w.end(), sent.begin(), sent.end());
        submit(w); CHECK(holds(0x111000, 0x80000002));
        w = start_of(0, 0);                                                  // (a submit without: what follows is not the driver's start)
        w.insert(w.end(), sent.begin(), sent.end());
        w.insert(w.end(), {0xc0027600, 0x240, 7, 0x80000007, 0xc0017600, 0x218, 1});
        submit(w); CHECK(holds(0x111000, 0x80000002));
        submit(start_of(0x222000, 0x80000003)); CHECK(holds(0x222000, 0x80000003));   // (more scratch memory: another place)
        w = start_of(0x333000, 0x80000003), w.insert(w.begin(), {0xc0017600, 0x212, 5});
        submit(w); CHECK(holds(0x333000, 0x80000003));                       // (and another start than the last one's)
        submit({0xc0027600, 0x240, 5}); submit({0x12345678}); submit({});     // (cut short, or not commands)
        CHECK(holds(0x333000, 0x80000003));
    }

    // its own exposure measured (option 2) puts one DMA_DATA before the first dispatch: a command like the others, kept as it is. It is not expected from a frame
    // that did not ask for it, and another one, or one somewhere else, is not known
    {
        const auto sends = [&](uint32_t options, int& found) {
            f.optionFlags = options, f.sharpness = options & 8 ? .2f : 0, found = 0;
            const int32_t rc = qs::emit(bridge, f, b, false, two);
            if (!rc) CHECK(qs::pieces(two, [&](const uint32_t* w, uint32_t count) {
                for (uint32_t at = 0; at < count; at += (w[at] >> 16 & 0x3fff) + 2)
                    if ((w[at] >> 8 & 0xff) == 0x50) { found++; for (uint32_t k = 0; k < 6; k++) CHECK(w[at] == 0xc0055000 && w[at + 1 + k] == 0xa0 + k); }
            }));
            return rc;
        };
        int found;
        CHECK(sends(0, found) == 0 && found == 0); CHECK(sends(8, found) == 0 && found == 0);
        CHECK(sends(2, found) == 0 && found == 1); CHECK(sends(10, found) == 0 && found == 1);
        exposures = 2; CHECK(sends(10, found) == qs::ERR_LAYOUT); exposures = 1;
        exposure_late = 1; CHECK(sends(10, found) == qs::ERR_LAYOUT); exposure_late = 0;
        for (uint32_t h : {0xc0055001u, 0xc0045000u}) { exposure_header = h; CHECK(sends(10, found) == qs::ERR_LAYOUT); }
        exposure_header = 0xc0055000, odd_packet = 0x50; CHECK(sends(8, found) == qs::ERR_LAYOUT); odd_packet = 0;
        f.optionFlags = 0, f.sharpness = 0;
    }

    // a command it was not tested with (an indirect buffer, which the console faults): nothing at all is recorded
    for (uint32_t op : {0x3fu, 0x22u, 0x2du}) {
        odd_packet = op;
        CHECK(qs::emit(bridge, f, b, false, two) == qs::ERR_LAYOUT);
    }
    odd_packet = 0;
    qs::Frame cut = one;
    cut.count -= 3;
    CHECK(!qs::pieces(cut, [](const uint32_t*, uint32_t) { CHECK(!"recorded"); }));

    // Only a valid, covering R8 mask should reach the module.
    QssrBridgeImage mask = image;
    f.mask = &mask;
    mask.role = QSSR_BRIDGE_ROLE_MASK;
    mask.width = 3840, mask.height = 2160;
    f.smallParticleMaskBitMask = 128;
    CHECK(qs::emit(bridge, f, b, false, two) == QSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT);
    mask.rawFormat = 1;
    mask.width = 1;
    CHECK(qs::emit(bridge, f, b, false, two) == QSSR_BRIDGE_ERR_INVALID_ARGUMENT);
    f.mask = nullptr;
    f.smallParticleMaskBitMask = 0;

    // the driver's side
    uint32_t stream[600]{};
    Cs cs{10, 600, 600, stream, false};
    const uint32_t data[3] = {0xc0001000, 5, 6};
    __wrap_ac_emit_cp_write_data(&cs, 0, 0, 0, 3, data, false);              // (no address marked yet: 0 is no mark)
    CHECK(written == 1 && cs.cdw == 10 && qs::taken() == 0);
    qs::mark(0x1234500);
    __wrap_ac_emit_cp_write_data(&cs, 0, 0, 0x1234504, 3, data, false);
    CHECK(written == 2 && cs.cdw == 10);
    __wrap_ac_emit_cp_write_data(&cs, 0, 0, 0x1234500, 3, data, false);
    CHECK(written == 2 && cs.cdw == 13 && !std::memcmp(stream + 10, data, 12) && qs::taken() == 3);

#ifdef FLUSHES
    {   // PSSR's frame (PS5 Pro), made by the module in the block: its commands end as QSSR's do, and all of the block is in memory before the GPU reads the
        // data that stays there. The processor's cache does not do that by itself
        qs::Block p;
        CHECK(qs::make_block(p));
        constexpr uint32_t n = 0x800;
        for (uint32_t i = 0; i < n; i++) p.words[i] = 0xffff1000;
        flushed.clear();
        CHECK(qs::append_scratch(p.words, qs::kBlockWords, n) == n + 5 && p.words[n] == 0xc0036300 && p.words[n + 4] == 4);
        for (uintptr_t at = (uintptr_t)p.words & ~(uintptr_t)63; at < (uintptr_t)(p.words + n + 5); at += 64) CHECK(flushed.count(at));
        CHECK(qs::append_scratch(p.words, n + 4, n) == 0);
        qs::free_block(p);
    }
#endif
    const int before = frees;
    qs::free_block(a), qs::free_block(b);
    CHECK(frees == before + 2 && !a.words);   // (the place of the two registers stays)
    qs::destroy(bridge);
    CHECK(loads == 2 && unloads == 0);
    std::puts("OK");
}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    ap.add_argument("--bridge", default=os.environ.get("PS5_QSSR_BRIDGE") or str(ROOT / "third_party/qssr"))
    ap.add_argument("--mesa", default=str(ROOT.parent / "PS5_Mesa"))
    ap.add_argument("--vulkan", default=os.environ.get("VULKAN_HEADERS", ""))
    a = ap.parse_args()
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "AMD64") or not shutil.which(a.cxx):
        print("SKIP: x86-64 Linux with a C++ compiler only (the shared bridge has x86 instructions)")
        return 0
    if not (Path(a.bridge) / "qssr_vulkan_bridge.cpp").is_file():
        print("SKIP: no shared bridge at", a.bridge)
        return 0
    with tempfile.TemporaryDirectory() as t:
        source = Path(t) / "t.cpp"
        source.write_text(PROGRAM)
        # (the second time around a copy of the bridge that also tells which cache lines it writes back)
        told = Path(t) / "bridge"
        shutil.copytree(a.bridge, told)
        text, line = (told / "qssr_vulkan_bridge.cpp").read_text(), 'asm volatile("clflush (%0)" ::"r"(at) : "memory");'
        assert text.count(line) == 1
        (told / "qssr_vulkan_bridge.cpp").write_text('#include <stdint.h>\nextern "C" void test_flushed(uintptr_t line);\n' + text.replace(line, line + " test_flushed(at);"))
        includes = ["-I" + str(ROOT / "gpu/vk"), "-I" + str(ROOT / "gpu/pssr")] + (["-I" + a.vulkan] if a.vulkan else [])
        common = Path(a.mesa) / "src/amd/common"
        if (common / "ac_cmdbuf_base.h").is_file():
            includes += ["-DMESA", "-I" + str(common)]
        # (the bridge's image and smoke functions call Vulkan too: nothing here does, so what they need may stay unresolved)
        for more in (["-I" + a.bridge], ["-I" + str(told), "-DFLUSHES"]):
            run = subprocess.run([a.cxx, "-std=c++20", "-DHOOKSHOT_QSSR", "-O1", "-Wall", "-Wextra", "-Wno-missing-field-initializers", "-ffunction-sections", "-Wl,--gc-sections",
                                  "-Wl,--unresolved-symbols=ignore-all", "-no-pie", *includes, *more, str(source), str(ROOT / "gpu/vk/qssr_stream.cpp"), "-o",
                                  t + "/t"], capture_output=True, text=True)
            if run.returncode:
                print(run.stderr[-4000:])
                return 1
            out = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
            print(out.stdout.strip() or out.returncode)
            if out.stdout.strip() != "OK":
                return 1
    text = (ROOT / "gpu/vk/qssr_stream.cpp").read_text()
    assert re.search(r'#include "qssr_vulkan_bridge\.cpp"', text), "it must run the shared bridge's own source"
    # Compare every line of the probe exporter except the local R8 particle mask addition.
    probe = Path(a.bridge).resolve().parents[2] / "PS5_QSSRProbe/examples/qssrprobe"
    for name in ("qssr_vulkan_export.cpp", "qssr_vulkan_export.h"):
        if not (probe / name).is_file():
            print("not compared, no probe beside the bridge:", name)
            continue
        ours = (ROOT / "gpu/vk" / name).read_text().split("\n", 2)[2]
        if name.endswith(".cpp"):
            assert ours.startswith("#ifdef HOOKSHOT_QSSR\n") and ours.endswith("#endif\n"), name
            ours = ours[len("#ifdef HOOKSHOT_QSSR\n"):-len("#endif\n")]
            mask = "    {VK_FORMAT_R8_UNORM, 0x01, 0x204, bit(QSSR_BRIDGE_ROLE_MASK)},\n"
            assert ours.count(mask) == 1
            ours = ours.replace(mask, "").replace("    if (source->layout != VK_IMAGE_LAYOUT_GENERAL) {",
                '    if (source->role == QSSR_BRIDGE_ROLE_MASK) {\n        return unsupported("the bridge takes no mask");\n    }\n    if (source->layout != VK_IMAGE_LAYOUT_GENERAL) {')
        assert ours == (probe / name).read_text(), name + " differs from the probe's, which is the one tested on the console"
    return 0


if __name__ == "__main__":
    sys.exit(main())
