"""FSR 3.1 frame interpolation's images (gpu/vk/vk_fsr3fi.cpp prepare, run from the real source with stand-ins for Vulkan): the optical
flow at half resolution (its sizes, its levels, the switch), and a refused image asked again after a wait, not every frame nor never.
Also that the shaders round the flow's size as prepare does (gpu/vk/shaders/fsr3_fi_guards.patch)."""
import argparse
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include "framegen_rules.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
struct VmaAllocation_T; using VmaAllocation = VmaAllocation_T*;
enum PassId { P_COUNT = 1 };
struct { VkPhysicalDevice physical = VK_NULL_HANDLE; VkPhysicalDeviceProperties props{}; } dev;
void logf(const char*, ...) {}
bool capable() { return true; }
void make_uniform_layout() {}
bool make_sampler() { return true; }
bool make_pipelines() { return true; }
bool storage = true;
void vkGetPhysicalDeviceFormatProperties(VkPhysicalDevice, VkFormat, VkFormatProperties* p) {
    p->optimalTilingFeatures = VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | (storage ? VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT : 0);
}
@STATE@
bool buffers = true;
bool create_buffer(VkDeviceSize, VkBufferUsageFlags, bool, VkBuffer& b, VmaAllocation&, void**) {
    if (buffers) b = (VkBuffer)(uintptr_t)1;
    return buffers;
}
int live = 0, tries = 0, refuse_after = -1;   // (refuse_after: that many more images can be made; -1: any number)
void drop_image(Image& t) { live -= t.image != VK_NULL_HANDLE; t = {}; }
bool make_image(Image& t, VkFormat format, uint32_t w, uint32_t h, uint32_t levels = 1) {
    drop_image(t);
    tries++;
    if (refuse_after == 0) return false;
    if (refuse_after > 0) refuse_after--;
    static uintptr_t id = 0;
    t.image = (VkImage)++id, t.view = (VkImageView)id, t.width = w, t.height = h, t.level_count = levels, t.format = format;
    return live++, true;
}
'''

MAIN = r'''
int main(int argc, char**) {
    const auto ask = [](uint32_t w, uint32_t h, bool room = true) {
        return prepare(w, h, w * 2 / 3, h * 2 / 3, VK_FORMAT_R8G8B8A8_UNORM, room, true, true);
    };
    if (argc > 1) {   // (the switch, read once: at every size, or at none)
        const bool every = atoi(getenv("RX_VK_FSR3FI_HALF_OF")) != 0;
        CHECK(ask(1280, 720) && g.of_half_res == every && ask(3840, 2160) && g.of_half_res == every);
        CHECK(!optical_flow_half_res(15, 4000));
        return 0;
    }
    dev.props.deviceType = VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU;
    // The counters' buffer refused at the first use: no more the end of it than an image
    buffers = false;
    CHECK(!ask(640, 360) && waiting() && g.ok && !g.failed && !g.counters && tries == 0);
    buffers = true;
    CHECK(ask(1280, 720) && !waiting() && g.counters && !g.of_half_res && g.of_levels == 7 && g.of_width == 1280 && g.of_height == 720);
    CHECK(g.flow_width[0] == 160 && g.flow_height[0] == 90 && g.of_flow[1][6].image);
    const int full = live;
    CHECK(ask(1920, 1080) && g.of_half_res && g.of_levels == 6 && g.of_width == 960 && g.of_height == 540);
    CHECK(g.flow_width[0] == 120 && g.flow_height[0] == 68 && g.of_vector.width == 120 && g.of_vector.height == 68);
    CHECK(!g.of_flow[0][6].image && !g.of_flow[1][6].image && live == full - 2);
    CHECK(g.of_luma[0].width == 1920 && g.of_luma[0].height == 1080 && g.of_luma[0].level_count == 7);
    CHECK(ask(3840, 2160) && g.of_half_res && g.flow_width[0] == 240 && g.flow_height[0] == 135);
    dev.props.deviceType = VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU;
    CHECK(ask(1920, 1080) && !g.of_half_res && g.of_flow[0][6].image && ask(2560, 1440) && g.of_half_res);

    // Refused part way: nothing kept, not tried again for 120 presents that ask, then for 240 ... at most 3600
    CHECK(!waiting());
    refuse_after = 5;
    CHECK(!ask(1920, 1080) && live == 0 && waiting() && !g.failed);
    refuse_after = 0;
    uint32_t wait = 120;
    for (int round = 0; round < 7; round++) {
        tries = 0;
        for (uint32_t i = 1; i < wait; i++) CHECK(!ask(1920, 1080) && tries == 0);
        CHECK(!ask(1920, 1080) && tries == 1 && waiting());
        wait = std::min(wait * 2, 3600u);
    }
    CHECK(wait == 3600);
    // Another size: at once. Made: the wait forgotten
    refuse_after = -1;
    CHECK(ask(1280, 720) && !waiting() && !g.retry_in && !g.retry_wait);
    // No room on the console: what there is let go, asked again at each present without a wait, no image tried
    tries = 0;
    CHECK(!ask(1920, 1080, false) && tries == 0 && live == 0 && waiting() && ask(1920, 1080) && !waiting());
    // The presented format no storage image: the end of it for the run
    storage = false;
    CHECK(!ask(1280, 720) && g.failed);
    puts("PASS: FSR 3.1's frame interpolation: half resolution flow, a refused image asked again later");
}
'''


def rounded(size):
    """GetOpticalFlowSize()'s arithmetic, in 32-bit floats, for a flow `size` luma pixels wide or high"""
    f = lambda x: struct.unpack("f", struct.pack("f", x))[0]
    return math.ceil(f(f(f(1.0 / f(1.0 / size)) / 8.0) - f(1e-4)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headers", required=True)
    args = parser.parse_args()
    source = (ROOT / "gpu/vk/vk_fsr3fi.cpp").read_text(encoding="utf-8")
    state = "\n".join(re.findall(r"^constexpr uint32_t k\w+ = [^;]+;", source, re.M)
                      + [block(source, "struct %s {" % s) + ";" for s in ("Pipeline", "Image", "State")]
                      + ["State g;"])
    waits = re.findall(r"^static std::atomic<bool> without_images\{false\};", source, re.M)
    parts = "\n".join(waits + ["bool prepare(uint32_t, uint32_t, uint32_t, uint32_t, VkFormat, bool, bool, bool);"]
                      + ["std::vector<std::pair<uint64_t, Image>> dead; void free_dead() {}"]
                      + [block(source, s) for s in ("std::vector<Image*> all_images()", "void release()", "bool waiting()",
                                                     "void start_wait(", "bool optical_flow_half_res(", "bool prepare(")])
    with tempfile.TemporaryDirectory(prefix="fsr3fi-images-") as d:
        cpp, exe = Path(d) / "images.cpp", Path(d) / "images"
        cpp.write_text(FIXTURE.replace("@STATE@", state) + parts + MAIN, encoding="utf-8")
        subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", args.headers, "-I", str(ROOT / "gpu/vk"), str(cpp), "-o", str(exe)], check=True)
        env = {k: v for k, v in os.environ.items() if k != "RX_VK_FSR3FI_HALF_OF"}
        subprocess.run([str(exe)], check=True, env=env)
        for value in "01":
            subprocess.run([str(exe), "switch"], check=True, env={**env, "RX_VK_FSR3FI_HALF_OF": value})
    generate = block(source, "bool generate(VkCommandBuffer cmd, const Inputs& in)")
    for part in ("k.optical_flow_scale[0] = 1.0f / (float)g.of_width, k.optical_flow_scale[1] = 1.0f / (float)g.of_height;",
                 "k.optical_flow_half_res_mode = g.of_half_res ? 1 : 0;", "level.input_luma_resolution[0] = (int32_t)g.of_width",
                 "level.pyramid_level_count = g.of_levels;", "for (int32_t l = (int32_t)g.of_levels - 1; l >= 0; l--)"):
        assert part in generate, "fsr3fi::generate: " + part
    assert generate.count("(uint32_t)l + first_mip)") == 4, "fsr3fi::generate: the search and the scale read the luma mips of the flow's size"
    # The shaders: the flow's last block counted, as the images are sized
    for size in (540, 960, 720, 1280, 1080, 1920, 1440, 2160, 900, 450, 2560, 3840):
        assert rounded(size) == (size + 7) // 8, "the flow's size at %d" % size
    patch = (ROOT / "gpu/vk/shaders/fsr3_fi_guards.patch").read_text(encoding="utf-8")
    assert "+        FfxInt32x2 iOpticalFlowSize = FfxInt32x2(ceil((1.0 / cbFI.opticalFlowScale)" in patch
    for name in ("interpolate", "optical_flow_vector_field"):
        header = (ROOT / ("gpu/vk/shaders/fsr3_fi_%s_comp_spv.h" % name)).read_text(encoding="utf-8")
        words = [int(w, 16) for w in re.findall(r"0x([0-9a-fA-F]{8})\b", header)]
        at, ceils = 5, 0
        while at < len(words):   # (OpExtInst 12, GLSL.std.450's Ceil 9)
            ceils += words[at] & 0xffff == 12 and words[at + 4] == 9
            at += words[at] >> 16
        assert ceils, "fsr3_fi_%s: made without fsr3_fi_guards.patch's rounding" % name


if __name__ == "__main__":
    main()
