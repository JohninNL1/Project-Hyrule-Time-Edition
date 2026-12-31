/* (hyrule) the game's textures with the PlayStation 5's buttons in them, finished at the build (nx2/prompt_assets.py --fixed):
   prompts/<face>/Common.bntx.zs, read as it is, for the controls prompts/<face>/fixed.bin names ("HPFX", the face, each Switch
   button's pad input). So the console writes no 244 MB file of its own at its first start. tests/test_fixed_prompts.py */
#pragma once
#include <stdio.h>
#include <string.h>

/* 1 with the file's path in out, 0 when there is none for this face and these controls (bind: n of them) */
static inline int prompts_fixed_textures(const char *dir, const char *name, int face, const int *bind, int n, char *out, size_t cap) {
    unsigned char b[5 + 64];
    char path[1024];
    if (n > 64 || snprintf(path, sizeof path, "%sprompts/%s/fixed.bin", dir, name) >= (int)sizeof path) return 0;
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    const size_t got = fread(b, 1, sizeof b, f);
    fclose(f);
    if (got != 5 + (size_t)n || memcmp(b, "HPFX", 4) || b[4] != face) return 0;
    for (int i = 0; i < n; i++)
        if (b[5 + i] != bind[i]) return 0;
    if (snprintf(out, cap, "%sprompts/%s/Common.bntx.zs", dir, name) >= (int)cap) return 0;
    if (!(f = fopen(out, "rb"))) return 0;
    fclose(f);
    return 1;
}
