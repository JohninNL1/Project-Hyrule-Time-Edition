/* (hyrule) The settings menu's Picture mode: the picture's size, its rate and what fills it, chosen together. The game reads
   its size once, at the start, so the host sets the mode's switches then (host/ps5/picture_mode.c, over hyrule_env.txt) and the
   menu shows the row and holds the rows the mode decides (gpu/vk/vk_menu.cpp). Only with HOS_PICTURE_MODE=menu, as in
   PREMADE-PROFILES/PS5.txt; the other profiles set the same switches by hand. The saved numbers (picture_mode= in the options
   file) keep their meaning: new modes go at the end. tests/test_picture_modes.py */
#pragma once

enum { HOS_PICTURE_1080P60 = 0, HOS_PICTURE_1440P30 = 1, HOS_PICTURE_1440P60_FG = 2, HOS_PICTURE_4K30 = 3, HOS_PICTURE_4K60 = 4, HOS_PICTURE_4K60_FG = 5, HOS_PICTURE_N = 6 };
/* 4K at 60 only with the console's own upscaler in the title (gpu/vk/vk_qssr_ps5.h): from one spot at 4K the GPU took 13.3 ms a frame with it and 18.8
   with FSR 4 (a console, 2026-12-30), and a frame has 16.7. Without it the start takes 4K at 30, and the menu's row ends there.
   With made frames the game has 25 ms for a frame (2026-12-31: 19.5 in open country at 900p, 4,040 draws) and the GPU's time for the made ones comes out of the rest */
#define HOS_PICTURE_DEFAULT HOS_PICTURE_4K60_FG

struct hos_picture_mode {
    const char *name, *hint;
    const char *output, *display;   /* (HOS_OUTPUT_RES, HOS_PS5_DISPLAY) */
    int held;      /* (the game at an even 30 or 40; 0: up to 60) */
    int made;      /* (1: a frame made between each two, by AMD FSR 3.1; 2: one for each refresh the game leaves, at 40 two for each two of its own) */
    int native;    /* (the 3D at the picture's full size, less only while the GPU does not keep up: gpu/vk/drs.h) */
    int share;     /* (the Render resolution row's value: gpu/vk/upscaler_rows.h kPercent; 1: 100 %) */
    const char *vram_mb;
};
static const struct hos_picture_mode hos_picture_modes[HOS_PICTURE_N] = {
    {"1080p 60 fps upscaled", "The smoothest: drawn at 900p and upscaled to 1080p.",
     "1920x1080", "1920x1080", 0, 0, 0, 8, "1536"},   /* (1080P-FSR4-60, which showed 60 on a console; at the full size it was 40 to 60) */
    {"1440p 30 fps native", "Drawn at the picture's full size, at an even 30. In heavy places the 3D gets a little less sharp for a moment.", "2560x1440", "auto", 30, 0, 1, 1, "1280"},
    {"1440p 60 fps framegen", "The game runs at 30, and AMD FSR makes a frame between each two. Fast motion can show small faults.",
     "2560x1440", "auto", 30, 1, 0, 3, "1280"},
    {"4K 30 fps upscaled", "The sharpest: drawn at 1080p and upscaled to 4K, at an even 30.",
     "3840x2160", "auto", 30, 0, 0, 4, "1280"},
    {"4K 60 fps upscaled", "Sharp and smooth: drawn at 1080p and upscaled to 4K. If heavy places stutter, take 4K 30 fps.",
     "3840x2160", "auto", 0, 0, 0, 4, "1280"},
    {"4K 60 fps framegen", "The game runs at 40, and the frames between are made up to 60. Drawn at 1080p. Fast motion can show small faults.",
     "3840x2160", "auto", 40, 2, 0, 4, "1280"},
};

/* Each switch the mode sets, handed to set */
static inline void hos_picture_mode_switches(int mode, void (*set)(const char *name, const char *value)) {
    const struct hos_picture_mode *m = &hos_picture_modes[mode >= 0 && mode < HOS_PICTURE_N ? mode : HOS_PICTURE_DEFAULT];
    set("HOS_OUTPUT_RES", m->output);
    set("HOS_PS5_DISPLAY", m->display);
    set("HOS_PERF_30", m->held == 30 ? "1" : "0");   /* (the display itself at two refreshes a frame) */
    if (m->held) set("HOS_FPS_MAX", m->held == 40 ? "40" : "30");
    set("RX_VK_FRAMEGEN", m->made ? "1" : "0");
    set("RX_VK_VRAM_MB", m->vram_mb);
    set("RX_VK_UPSCALE", "1");   /* (to a display larger than the picture: Catmull-Rom. Not FSR1, whose 8-bit linear output coarsens dark colours) */
    if (m->native) {
        set("RX_VK_DRS", "1");
        set("RX_VK_DRS_MIN", "66");   /* (never under two thirds of the picture's width) */
    }
    if (m->held != 30) {   /* (fewer waits, as 1080P-FSR4-60 had them on the console) */
        set("RX_VK_RECORDER_SPIN_US", "50");
        set("RX_VK_DISPATCH_WAIT", "0");
        set("RX_VK_BARRIER_LEAN", "1");
    }
}
