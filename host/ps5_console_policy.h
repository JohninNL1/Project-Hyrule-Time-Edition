// Console model and upscaler routing shared by the runtime, the renderer and host tests.
// Thresholds and routes match VIVR-QSSR's qssr_profile.h.
#pragma once

enum {
    HOS_CONSOLE_MODEL_UNKNOWN = 0,
    HOS_CONSOLE_MODEL_BASE = 1,
    HOS_CONSOLE_MODEL_PRO = 2
};

enum {
    HOS_CONSOLE_ROUTE_2D = 0,
    HOS_CONSOLE_ROUTE_QSSR = 1,
    HOS_CONSOLE_ROUTE_PSSR = 2
};

static inline int hos_console_model_for_memory(long long bytes) {
    if (bytes < (8LL << 30) || bytes > (16LL << 30))
        return HOS_CONSOLE_MODEL_UNKNOWN;
    return bytes < (13056LL << 20) ? HOS_CONSOLE_MODEL_BASE : HOS_CONSOLE_MODEL_PRO;
}

// PS5 Pro uses system PSSR exclusively. Base/Slim need the QSSR module for
// native reconstruction; without it the title stays in 2D/TV.
static inline int hos_console_route_for_model(int model, int has_qssr) {
    if (model == HOS_CONSOLE_MODEL_PRO)
        return HOS_CONSOLE_ROUTE_PSSR;
    return model == HOS_CONSOLE_MODEL_BASE && has_qssr ? HOS_CONSOLE_ROUTE_QSSR : HOS_CONSOLE_ROUTE_2D;
}

static inline int hos_console_route_matches_model(int model, int route) {
    return (model == HOS_CONSOLE_MODEL_PRO && route == HOS_CONSOLE_ROUTE_PSSR) ||
           (model == HOS_CONSOLE_MODEL_BASE && route == HOS_CONSOLE_ROUTE_QSSR);
}

// The PSSR scale row's steps, percent of the picture's width and height: from a third to two thirds of it, the sizes that the game draws exactly (twelfths
// of the picture, gpu/vk/upscaler_rows.h kPercent; at 4K 720, 900, 1080, 1260 and 1440 lines). Half is the 4K Picture modes' own size. An earlier test build
// saved 35, 40, 45, 52 or 60, which the game drew as the nearest of these.
#define HOS_PSSR_SCALE_DEFAULT 50
enum { HOS_PSSR_SCALE_N = 5 };
static const int hos_pssr_scales[HOS_PSSR_SCALE_N] = {33, 42, 50, 58, 67};

static inline int hos_pssr_scale_for_saved(int saved) {
    switch (saved) {
    case 33: case 35: return 33;
    case 42: case 40: case 45: return 42;
    case 58: case 60: return 58;
    case 67: return 67;
    default: return HOS_PSSR_SCALE_DEFAULT;
    }
}

static inline int hos_pssr_scale_at(int index) {
    return index >= 0 && index < HOS_PSSR_SCALE_N ? hos_pssr_scales[index] : HOS_PSSR_SCALE_DEFAULT;
}

static inline int hos_pssr_scale_index(int value) {
    const int scale = hos_pssr_scale_for_saved(value);
    int i = 0;
    while (hos_pssr_scales[i] != scale) i++;
    return i;
}
