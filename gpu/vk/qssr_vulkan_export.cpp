// PS5_QSSRProbe's exporter as it is there (examples/qssrprobe/qssr_vulkan_export.cpp, MIT), where it was tested against the driver and on the console:
// tests/test_ps5_qssr_stream.py compares the two.
#ifdef HOOKSHOT_QSSR
/*
 * qssr_vulkan_export.cpp - see qssr_vulkan_export.h.
 *
 * The words are the GFX10 image descriptor (PS5_Mesa src/amd/registers/
 * gfx10-rsrc.json, SQ_IMG_RSRC_WORD0 to 7; the driver fills it in
 * src/amd/common/ac_descriptors.c ac_build_gfx10_texture_descriptor).
 *
 * Copyright (C) 2026 Mihawk
 * SPDX-License-Identifier: MIT
 */
#include "qssr_vulkan_export.h"

#include <string.h>

namespace {

struct Format {
    VkFormat format;
    uint32_t raw;                /* word 1, FORMAT */
    uint32_t channels;           /* word 3, DST_SEL_X to W */
    uint32_t roles;              /* a bit for each QssrBridgeRole */
};

constexpr uint32_t bit(QssrBridgeRole role) { return 1u << role; }

/* Only what the renderer's upscaler chain uses. The numbers are the driver's
 * own (tests/qssr_p2/export_host_test.cpp reads them back from it). */
const Format kFormats[] = {
    {VK_FORMAT_R16G16B16A16_SFLOAT, 0x47, 0xfac, bit(QSSR_BRIDGE_ROLE_OUTPUT) | bit(QSSR_BRIDGE_ROLE_COLOR)},
    {VK_FORMAT_R8G8B8A8_UNORM, 0x38, 0xfac, bit(QSSR_BRIDGE_ROLE_OUTPUT) | bit(QSSR_BRIDGE_ROLE_COLOR)},
    {VK_FORMAT_R16G16_SFLOAT, 0x1d, 0x22c, bit(QSSR_BRIDGE_ROLE_MOTION)},
    {VK_FORMAT_R32_SFLOAT, 0x16, 0x204, bit(QSSR_BRIDGE_ROLE_DEPTH) | bit(QSSR_BRIDGE_ROLE_EXPOSURE)},
};

const Format *find(QssrBridgeRole role, VkFormat format)
{
    if (static_cast<uint32_t>(role) > QSSR_BRIDGE_ROLE_MASK) {
        return nullptr;
    }
    for (const Format &entry : kFormats) {
        if (entry.format == format && (entry.roles & bit(role)) != 0) {
            return &entry;
        }
    }
    return nullptr;
}

constexpr uint32_t kLinear = 0;          /* SW_MODE */
constexpr uint32_t kTiled64KRX = 27;

uint32_t swizzleMode(const uint32_t *words) { return (words[3] >> 20) & 0x1fu; }

} // namespace

uint32_t qssrExportRawFormat(QssrBridgeRole role, VkFormat format)
{
    const Format *entry = find(role, format);
    return entry != nullptr ? entry->raw : 0;
}

int32_t qssrExportCheckWords(const QssrExportImage *source,
                             const uint32_t words[8], const char **why)
{
    const char *reason = "";
    const Format *entry = find(source->role, source->format);
    const uint32_t wm1 = source->width - 1u;
    const uint32_t hm1 = source->height - 1u;
    const uint32_t mode = swizzleMode(words);
    if (entry == nullptr) {
        reason = "no format number is known for this format in this role";
    } else if ((words[1] & 0x3fffff00u) != entry->raw << 20) {
        reason = "the driver's format number is another one";
    } else if (words[1] >> 30 != (wm1 & 3u) ||
               words[2] != ((wm1 >> 2) | (hm1 << 14) | 0x80000000u)) {
        reason = "the driver's size is another one";
    } else if ((words[3] & 0xf00fffffu) != (0x90000000u | entry->channels)) {
        reason = "the view is not a plain 2D view of mip 0";
    } else if (mode != kTiled64KRX && mode != kLinear) {
        reason = "the image has a tiling that QSSR was not tested with";
    } else if (mode != kLinear && source->tiling == VK_IMAGE_TILING_LINEAR) {
        reason = "the driver's tiling is another one";
    } else if (words[6] != 0 || words[7] != 0) {
        reason = "the driver compresses this image (DCC); create it without compression";
    } else if (words[4] != 0 || words[5] != 0x00400000u) {
        reason = "the view has a layer, a pitch or options QSSR was not tested with";
    }
    if (why != nullptr) {
        *why = reason;
    }
    return *reason != '\0' ? QSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT : 0;
}

int32_t qssrExportImage(VkPhysicalDevice physicalDevice, VkDevice device,
                        const QssrExportImage *source, QssrBridgeImage *out,
                        const char **why)
{
    const char *unused = nullptr;
    const char *&reason = why != nullptr ? *why : unused;
    reason = "";
    if (out != nullptr) {
        memset(out, 0, sizeof(*out));
    }
    const auto invalid = [&](const char *text) {
        reason = text;
        return static_cast<int32_t>(QSSR_BRIDGE_ERR_INVALID_ARGUMENT);
    };
    const auto unsupported = [&](const char *text) {
        reason = text;
        return static_cast<int32_t>(QSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT);
    };
    if (physicalDevice == VK_NULL_HANDLE || device == VK_NULL_HANDLE ||
        source == nullptr || out == nullptr) {
        return invalid("no device, image or result");
    }
    if (source->image == VK_NULL_HANDLE || source->view == VK_NULL_HANDLE) {
        return invalid("no image or view handle");
    }
    if (static_cast<uint32_t>(source->role) > QSSR_BRIDGE_ROLE_MASK) {
        return invalid("no such role");
    }
    if (source->role == QSSR_BRIDGE_ROLE_MASK) {
        return unsupported("the bridge takes no mask");
    }
    if (source->layout != VK_IMAGE_LAYOUT_GENERAL) {
        return invalid("the image is not in the GENERAL layout");
    }
    if (source->coverWidth == 0 || source->coverHeight == 0 ||
        source->width < source->coverWidth ||
        source->height < source->coverHeight) {
        return invalid("the image does not cover what its role needs");
    }
    if (source->samples != VK_SAMPLE_COUNT_1_BIT || source->mipLevels != 1 ||
        source->arrayLayers != 1) {
        return unsupported("only one sample, one mip and one layer");
    }
    if (find(source->role, source->format) == nullptr) {
        return unsupported("no format number is known for this format in this role");
    }
    const bool output = source->role == QSSR_BRIDGE_ROLE_OUTPUT;
    if ((source->usage & (output ? VK_IMAGE_USAGE_STORAGE_BIT
                                 : VK_IMAGE_USAGE_SAMPLED_BIT)) == 0) {
        return invalid(output ? "the output has no STORAGE use"
                              : "the input has no SAMPLED use");
    }
    if (vkGetDescriptorEXT == nullptr) {
        reason = "the device was made without VK_EXT_descriptor_buffer";
        return QSSR_BRIDGE_ERR_VULKAN;
    }
    /* How much the driver writes: 32 bytes for a storage image, but 64 for a
     * sampled one where it keeps room for multisampling's second descriptor. */
    VkPhysicalDeviceDescriptorBufferPropertiesEXT sizes{};
    sizes.sType =
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DESCRIPTOR_BUFFER_PROPERTIES_EXT;
    VkPhysicalDeviceProperties2 properties{};
    properties.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
    properties.pNext = &sizes;
    vkGetPhysicalDeviceProperties2(physicalDevice, &properties);
    const size_t size = output ? sizes.storageImageDescriptorSize
                               : sizes.sampledImageDescriptorSize;
    alignas(64) uint32_t words[32]{};
    if (size < 8 * sizeof(uint32_t) || size > sizeof(words)) {
        reason = "the driver's image descriptor has a size this does not know";
        return QSSR_BRIDGE_ERR_VULKAN;
    }
    VkDescriptorImageInfo info{};
    info.imageView = source->view;
    info.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
    VkDescriptorGetInfoEXT get{};
    get.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_GET_INFO_EXT;
    get.type = output ? VK_DESCRIPTOR_TYPE_STORAGE_IMAGE
                      : VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
    if (output) {
        get.data.pStorageImage = &info;
    } else {
        get.data.pSampledImage = &info;
    }
    vkGetDescriptorEXT(device, &get, size, words);
    const char *text = "";
    const int32_t rc = qssrExportCheckWords(source, words, &text);
    reason = text;
    if (rc != 0) {
        return rc;
    }
    out->image = source->image;
    out->width = source->width;
    out->height = source->height;
    out->role = static_cast<uint32_t>(source->role);
    out->tiling = swizzleMode(words) == kLinear ? QSSR_BRIDGE_TILING_LINEAR
                                                : QSSR_BRIDGE_TILING_OPTIMAL;
    out->rawFormat = (words[1] >> 20) & 0x1ffu;
    memcpy(out->descriptor, words, 8 * sizeof(uint32_t));
    return 0;
}
#endif
