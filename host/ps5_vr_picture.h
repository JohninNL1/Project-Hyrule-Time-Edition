/* (hyrule) The settings menu's VR picture: what is drawn for the PS VR2, how large the console's own upscaler makes it, and how many pictures a second the game makes.
   With the headset on it goes over the Picture mode's own (gpu/vk/vk_menu.cpp, host/nn_vi.c), and at once. Only the size after it is the game's
   whole picture, which it reads once: with a headset connected the start takes that one (host/ps5/picture_mode.c), so a change between 1440p and 4K
   is the next start's. The saved numbers (vr_picture= in the options file) keep their meaning: new ones go at the end. tests/test_picture_modes.py */
#pragma once

enum { HOS_VR_1440P_40 = 0, HOS_VR_1440P_60 = 1, HOS_VR_4K_40 = 2, HOS_VR_4K_40_SHARP = 3, HOS_VR_PICTURE_N = 4 };
#define HOS_VR_PICTURE_DEFAULT HOS_VR_4K_40_SHARP

struct hos_vr_picture {
    const char *name, *hint, *output;   /* (HOS_OUTPUT_RES) */
    int drawn, height;   /* (the 3D's height, and the output's) */
    int held;            /* (the game's pictures a second: 40 with others made between them up to 60, or 60 and none made) */
};
static const struct hos_vr_picture hos_vr_pictures[HOS_VR_PICTURE_N] = {
    {"720p > 1440p framegen", "Drawn at 720p, scaled up to 1440p. The game runs at 40, and the pictures between are made up to 60.", "2560x1440", 720, 1440, 40},
    {"720p > 1440p 60 fps", "Drawn at 720p, scaled up to 1440p. The game runs at up to 60, and no pictures are made.", "2560x1440", 720, 1440, 60},
    {"720p > 4K framegen", "Drawn at 720p, scaled up to 4K. The game runs at 40, and the pictures between are made up to 60.", "3840x2160", 720, 2160, 40},
    {"1080p > 4K framegen", "The sharpest: drawn at 1080p, scaled up to 4K. The game runs at 40, and the pictures between are made up to 60.", "3840x2160", 1080, 2160, 40},
};
