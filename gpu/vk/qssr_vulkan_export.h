// PS5_QSSRProbe's exporter as it is there (examples/qssrprobe/qssr_vulkan_export.h, MIT), where it was tested against the driver and on the console:
// tests/test_ps5_qssr_stream.py compares the two.
/*
 * qssr_vulkan_export.h - hands an image that RADV owns to the QSSR bridge
 * (probe-local, version 1; bridge API v1 is used as it is).
 *
 * Bridge v1 only takes images it made itself, in raw RGBA8 (0x38). A renderer
 * has its own images in other formats. This asks the driver for the hardware
 * descriptor of such an image (vkGetDescriptorEXT, VK_EXT_descriptor_buffer),
 * checks every word of it, and fills a QssrBridgeImage for qssrBridgeDispatch.
 *
 * Ownership: the caller keeps the image, its view and its memory, and keeps
 * them alive until the dispatch has returned. Nothing is created here, so there
 * is nothing to release. Never give the result to qssrBridgeDestroyImage: that
 * would destroy the caller's image.
 *
 * Layout: the image is in VK_IMAGE_LAYOUT_GENERAL before the dispatch, and
 * still is after it.
 *
 * The device needs VK_EXT_descriptor_buffer with its descriptorBuffer feature.
 *
 * Copyright (C) 2026 Mihawk
 * SPDX-License-Identifier: MIT
 */
#ifndef QSSR_VULKAN_EXPORT_H
#define QSSR_VULKAN_EXPORT_H

#include "qssr_vulkan_bridge.h"

enum { QSSR_EXPORT_VERSION = 1 };

typedef struct QssrExportImage {
    VkImage image;
    VkImageView view;            /* 2D, mip 0, layer 0, no swizzle, in `format` */
    VkFormat format;
    uint32_t width, height;      /* the image's own size */
    uint32_t mipLevels, arrayLayers;
    VkSampleCountFlagBits samples;
    VkImageTiling tiling;
    VkImageUsageFlags usage;
    VkImageLayout layout;        /* the layout it is in now */
    QssrBridgeRole role;
    uint32_t coverWidth;         /* what the role needs from it: the output's size, */
    uint32_t coverHeight;        /* or for an input the render rect's right and bottom edge */
} QssrExportImage;

/* The hardware's number for a format in a role, 0 when that pair is refused. */
uint32_t qssrExportRawFormat(QssrBridgeRole role, VkFormat format);

/* Whether the driver's eight descriptor words are what the bridge would write
 * itself for this image. 0, or QSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT with *why. */
int32_t qssrExportCheckWords(const QssrExportImage *source,
                             const uint32_t words[8], const char **why);

/* Fills *out (zeroed on every failure). 0, or QSSR_BRIDGE_ERR_INVALID_ARGUMENT
 * (a missing handle, wrong size, layout or usage), _UNSUPPORTED_FORMAT (format,
 * role, samples, mips, compression) or _VULKAN (the driver has no export).
 * why: NULL, or receives a fixed text, "" on success. */
int32_t qssrExportImage(VkPhysicalDevice physicalDevice, VkDevice device,
                        const QssrExportImage *source, QssrBridgeImage *out,
                        const char **why);

#endif
