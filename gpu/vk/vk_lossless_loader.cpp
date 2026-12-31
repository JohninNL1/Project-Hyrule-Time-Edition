#include "vk_lossless_loader.h"
namespace mkwvk::lossless::vk {
#define PS5_LOSSLESS_DEFINE(name) PFN_##name name = nullptr;
PS5_LOSSLESS_INSTANCE_FUNCTIONS(PS5_LOSSLESS_DEFINE)
PS5_LOSSLESS_DEVICE_FUNCTIONS(PS5_LOSSLESS_DEFINE)
#undef PS5_LOSSLESS_DEFINE
bool load(VkInstance instance, VkDevice device, PFN_vkGetInstanceProcAddr gipa,
          PFN_vkGetDeviceProcAddr gdpa, const char** missing) {
    if (missing) *missing = nullptr;
    if (!gipa || !gdpa) {
        if (missing) *missing = !gipa ? "vkGetInstanceProcAddr" : "vkGetDeviceProcAddr";
        return false;
    }
#define PS5_LOSSLESS_LOAD_INSTANCE(name) \
    name = reinterpret_cast<PFN_##name>(gipa(instance, #name)); \
    if (!name) { if (missing) *missing = #name; return false; }
#define PS5_LOSSLESS_LOAD_DEVICE(name) \
    name = reinterpret_cast<PFN_##name>(gdpa(device, #name)); \
    if (!name) { if (missing) *missing = #name; return false; }
    PS5_LOSSLESS_INSTANCE_FUNCTIONS(PS5_LOSSLESS_LOAD_INSTANCE)
    PS5_LOSSLESS_DEVICE_FUNCTIONS(PS5_LOSSLESS_LOAD_DEVICE)
#undef PS5_LOSSLESS_LOAD_INSTANCE
#undef PS5_LOSSLESS_LOAD_DEVICE
    return true;
}
}
