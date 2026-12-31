#include "vk_fsr1_loader.h"
namespace mkwvk::fsr1::vk {
#define PS5_FSR1_DEFINE(name) PFN_##name name = nullptr;
PS5_FSR1_INSTANCE_FUNCTIONS(PS5_FSR1_DEFINE)
PS5_FSR1_DEVICE_FUNCTIONS(PS5_FSR1_DEFINE)
#undef PS5_FSR1_DEFINE
// Includes mutable-format image support queries used by the sRGB input path.
bool load(VkInstance instance, VkDevice device, PFN_vkGetInstanceProcAddr gipa,
          PFN_vkGetDeviceProcAddr gdpa, const char** missing) {
    if (missing) *missing = nullptr;
    if (!gipa || !gdpa) return false;
#define PS5_FSR1_LOAD_INSTANCE(name) \
    name = reinterpret_cast<PFN_##name>(gipa(instance, #name)); \
    if (!name) { if (missing) *missing = #name; return false; }
#define PS5_FSR1_LOAD_DEVICE(name) \
    name = reinterpret_cast<PFN_##name>(gdpa(device, #name)); \
    if (!name) { if (missing) *missing = #name; return false; }
    PS5_FSR1_INSTANCE_FUNCTIONS(PS5_FSR1_LOAD_INSTANCE)
    PS5_FSR1_DEVICE_FUNCTIONS(PS5_FSR1_LOAD_DEVICE)
#undef PS5_FSR1_LOAD_INSTANCE
#undef PS5_FSR1_LOAD_DEVICE
    return true;
}
}
