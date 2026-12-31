// The renderer's own pipelines (AMD FSR 4 Lite, gpu/vk/vk_fsr4_lite.cpp, a record a network; and its modules' own, renderer_kernels.h,
// one record together) compiled on the PC by the console's driver, through the very code that makes them on the console:
// prepared/hyrule_kernels.pack (gpu/vk/prepared_kernels.h). A second process then asks for each of them again from that file alone, with
// compiling forbidden (offline_driver_cache.cpp's probe).
#include "vk/vk_internal.h"
#define FSR4_LITE_CHECK 1   // (the file's switch for a build off the console)
#include "vk/vk_fsr4_lite.cpp"
#include "vk/fsr4_kernels.h"
#include "vk/prepared_kernels.h"
#include "vk/host_kernel.h"
#include "vk/vk_builtin_spv.h"
#include "renderer_kernels.h"
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>
namespace mkwvk {
namespace {
VkPipelineCache kernel_cache = VK_NULL_HANDLE;
constexpr int kRecords = fsr4_kernels::kSets + 1;   // (the last one: the renderer's modules')
const char* record_name(int k) { return k < fsr4_kernels::kSets ? fsr4_kernels::kNames[k] : prepared_kernels::kRenderer; }
int renderer_kernels = 0;   // (how many its modules asked for)
VkResult make_kernel(const VkComputePipelineCreateInfo* ci, VkPipeline* out) {
    return vkCreateComputePipelines(dev.device, kernel_cache, 1, ci, nullptr, out);
}
bool make_set(int k, const std::vector<uint8_t>& sets, const std::vector<uint8_t>* from, std::vector<uint8_t>* into) {
    VkPhysicalDeviceSubgroupSizeControlProperties sc{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_PROPERTIES};
    VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &sc};
    vkGetPhysicalDeviceProperties2(dev.physical, &p2);
    fsr4lite::Host host;
    host.device = dev.device;
    host.wave_sizes = fsr4_kernels::wave_sizes(dev.vk13.subgroupSizeControl, sc);
    host.make_pipeline = make_kernel;
    VkPipelineCacheCreateInfo cc{VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
    if (from) cc.initialDataSize = from->size(), cc.pInitialData = from->data();
    if (vkCreatePipelineCache(dev.device, &cc, nullptr, &kernel_cache) != VK_SUCCESS) return false;
    bool ok = true;
    if (k < fsr4_kernels::kSets) {
        std::string why;
        ok = fsr4lite::Programs::make(host, k, sets.data(), sets.size(), why) != nullptr;
        if (!ok) fprintf(stderr, "kernels: %s: %s\n", fsr4_kernels::kNames[k], why.c_str());
    } else {
        renderer_kernels = 0;
        for (const OfflineKernels& m : kOfflineKernels) {
            const int before = renderer_kernels;
            if (!m.make()) return fprintf(stderr, "kernels: %s: not every pipeline of it was made\n", m.module), false;
            fprintf(stderr, "kernels: %s: %d\n", m.module, renderer_kernels - before);
        }
    }
    if (ok && into) {
        size_t n = 0;
        ok = vkGetPipelineCacheData(dev.device, kernel_cache, &n, nullptr) == VK_SUCCESS && n >= 32;
        into->resize(n);
        ok = ok && vkGetPipelineCacheData(dev.device, kernel_cache, &n, into->data()) == VK_SUCCESS;
        into->resize(n);
    }
    vkDestroyPipelineCache(dev.device, kernel_cache, nullptr);
    kernel_cache = VK_NULL_HANDLE;
    return ok;
}
}  // namespace

// What the modules call: host_kernel.h, with the record being made (or checked) as the cache
VkResult host_kernel(const VkComputePipelineCreateInfo* ci, VkPipeline* out, bool) { return renderer_kernels++, make_kernel(ci, out); }
VkResult host_kernel_graphics(const VkGraphicsPipelineCreateInfo* ci, VkPipeline* out, bool) {
    return renderer_kernels++, vkCreateGraphicsPipelines(dev.device, kernel_cache, 1, ci, nullptr, out);
}
bool host_kernels_prepared() { return true; }
/// (always the words compiled in: no shader from a folder gets into a pack)
BuiltinSpv builtin_spv(const char*, const uint32_t* words, size_t size) { return {words, size}; }

/// Writes the pack, or (verify) makes every pipeline from it. The number of pipelines, -1 when one was not made
int offline_driver_kernels(const char* pack, const char* packed_sets, const char* identity, bool verify) {
    std::ifstream in(packed_sets, std::ios::binary);
    const std::vector<char> packed((std::istreambuf_iterator<char>(in)), {});
    const std::vector<uint8_t> sets = fsr4_kernels::unpack(packed.data(), packed.size());
    if (sets.empty() || strlen(identity) != 64) return fprintf(stderr, "kernels: their programs or identity are not right\n"), -1;
    prepared_kernels::Identity id;
    id.vendor = dev.props.vendorID, id.device = dev.props.deviceID, id.kernels = identity;
    memcpy(id.uuid.data(), dev.props.pipelineCacheUUID, 16);
    if (verify) {
        for (int k = 0; k < kRecords; k++) {
            std::vector<uint8_t> data;
            std::string why;
            if (!prepared_kernels::read(pack, id, record_name(k), data, why)) return fprintf(stderr, "kernels: %s: %s\n", record_name(k), why.c_str()), -1;
            if (!make_set(k, sets, &data, nullptr)) return -1;
        }
        return fsr4_kernels::kSets * fsr4lite::Programs::kPasses + renderer_kernels;
    }
    prepared_kernels::Header h{};
    memcpy(h.magic, prepared_kernels::kMagic, 8);
    h.vendor = id.vendor, h.device = id.device, h.count = kRecords;
    memcpy(h.uuid, id.uuid.data(), 16), memcpy(h.kernels, identity, 64);
    std::vector<uint8_t> data[kRecords];
    prepared_kernels::Row rows[kRecords]{};
    uint64_t at = sizeof h + sizeof rows;
    for (int k = 0; k < kRecords; k++) {
        if (!make_set(k, sets, nullptr, &data[k])) return -1;
        snprintf(rows[k].name, sizeof rows[k].name, "%s", record_name(k));
        rows[k].offset = at, rows[k].size = data[k].size(), at += data[k].size();
        asset_hash::Sha256 hash;
        hash.update(data[k].data(), data[k].size());
        memcpy(rows[k].sha256, hash.finish().data(), 64);
    }
    asset_hash::Sha256 table;
    table.update(&h, sizeof h), table.update(rows, sizeof rows);
    const std::string digest = table.finish(), temp = std::string(pack) + ".tmp";
    FILE* f = fopen(temp.c_str(), "wb");
    if (!f) return -1;
    bool ok = fwrite(&h, sizeof h, 1, f) == 1 && fwrite(rows, sizeof rows, 1, f) == 1;
    for (const auto& d : data) ok = ok && fwrite(d.data(), 1, d.size(), f) == d.size();
    ok = ok && fwrite(digest.data(), 1, 64, f) == 64;
    ok = fclose(f) == 0 && ok && rename(temp.c_str(), pack) == 0;
    return ok ? fsr4_kernels::kSets * fsr4lite::Programs::kPasses + renderer_kernels : -1;
}
}  // namespace mkwvk
