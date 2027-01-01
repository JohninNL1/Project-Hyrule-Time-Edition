/*
 * pssr_vulkan_bridge.h - Vulkan/RADV to system libScePsml MFSR2 bridge for
 * PS5 Pro PSSR (libScePsml.sprx, scePsmlMfsr2*).
 *
 * The bridge creates one system shared-resource object with 4K capacity and
 * per-output contexts. Command packets are emitted into a caller-supplied
 * block and recorded as Vulkan commands by the stream layer, like QSSR.
 *
 * Copyright (C) 2026 JohninNL
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef PSSR_VULKAN_BRIDGE_H
#define PSSR_VULKAN_BRIDGE_H

#include <stdint.h>
#include "qssr_vulkan_bridge.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct PssrBridge PssrBridge;
/* Images and frame descriptors share the validated QSSR/RADV descriptor layout. */
typedef QssrBridgeImage PssrBridgeImage;
typedef QssrBridgeFrame PssrBridgeFrame;

enum {
    PSSR_BRIDGE_ERR_INVALID_ARGUMENT = 0x7fff0001,
    PSSR_BRIDGE_ERR_MODULE_LOAD = 0x7fff0002,
    PSSR_BRIDGE_ERR_MODULE_RESOLVE = 0x7fff0003,
    PSSR_BRIDGE_ERR_MODULE_INIT = 0x7fff0004,
    PSSR_BRIDGE_ERR_CONTEXT_REQUIREMENT = 0x7fff0005,
    PSSR_BRIDGE_ERR_DIRECT_MEMORY = 0x7fff0006,
    PSSR_BRIDGE_ERR_CONTEXT_CREATE = 0x7fff0007,
    PSSR_BRIDGE_ERR_VULKAN = 0x7fff0008,
    PSSR_BRIDGE_ERR_UNSUPPORTED_FORMAT = 0x7fff0009,
    PSSR_BRIDGE_ERR_DISPATCH_FAILED = 0x7fff000a,
    PSSR_BRIDGE_ERR_SUBMIT_FAILED = 0x7fff000b,
    PSSR_BRIDGE_ERR_MARKER_TIMEOUT = 0x7fff000c,
    PSSR_BRIDGE_ERR_OUT_OF_MEMORY = 0x7fff000d
};

/* Initialise the system Psml MFSR2 module once. Returns 0 when the PSSR path
 * accepted this console/Trinity state, otherwise the native error code. */
int32_t pssrBridgeModuleInit(void);
int32_t pssrBridgeNativeResult(void);

/* Create one output context (shared resources are created once, globally). */
int32_t pssrBridgeCreate(uint32_t width, uint32_t height, uint32_t colorSpace,
                         PssrBridge **bridgeOut);
void pssrBridgeDestroy(PssrBridge *bridge);
uint64_t pssrBridgeBytes(const PssrBridge *bridge);
uint32_t pssrBridgePacketWords(const PssrBridge *bridge);

/* Emit one frame into words[0..capacityWords). The frame uses the same
 * validated descriptor words as QSSR; reset requests a fresh history. */
int32_t pssrBridgeDispatch(PssrBridge *bridge, const QssrBridgeFrame *frame,
                           int reset, uint32_t *words, uint32_t capacityWords,
                           uint32_t *emittedWords);

#ifdef __cplusplus
}
#endif
#endif
