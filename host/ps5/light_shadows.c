/* (PS5) The settings menu's Lighter shadows (after Longshot Oberon's PerfCombo): the sun's shadows reach 200 in place of 3000, in two
   passes over the world in place of three, and the characters' shadows fade out at 13 to 16 in place of 25 to 30. Fewer things to
   draw, for the CPU and the GPU. Four numbers in two of the game's parameter files, which it reads once, at its start: with the row
   on, it reads a copy of each with the numbers changed, made here from its own file. That file is only read, and only the one of
   version 1.1.1 is taken: its length, and the game's own numbers at their places. The same four as ps5/tools/perf_combo.py makes a
   mod of; a mod's own file wins (host/mods.c). HOS_LIGHT_SHADOWS=0 or 1: over the row. tests/test_ps5_light_shadows.py */
#ifdef __PROSPERO__
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <windows.h>
#include "../hos.h"
#include "../hos_paths.h"

extern const char *hos_romfs_dir;   /* nn_fs.c */
int hos_ini_option(const char *key, int otherwise);   /* nn_applet.c */

struct number { const char *name; long at; uint32_t game, light; };
/* (the paths as the game spells them: host/ps5/nup_romfs.c finds a file by its exact name) */
static const struct { const char *path; long size; struct number number[2]; } files[2] = {
    {"gsys/ModelSceneConfigParam/Main.gsys__ModelSceneConfigParam.bgyml", 9844,
     {{"DepthShadowCascadeNum0", 7940, 0x00000003u, 0x00000002u}, {"DepthShadowFar0", 8020, 0x453b8000u, 0x43480000u}}},
    {"System/GameGraphics/LocalDepthShadowParam/Default.game__gfx__LocalDepthShadowParam.bgyml", 392,
     {{"NPCFadeStart", 248, 0x41c80000u, 0x41500000u}, {"NPCFadeEnd", 240, 0x41f00000u, 0x41800000u}}},
};
enum { LARGEST = 9844 };

static int make(int i, char *out, size_t cap) {   /* (the copy, made anew at each start: 1 with one) */
    char path[MAX_PATH];
    static uint8_t data[2][LARGEST + 1];
    uint8_t *const b = data[i];
    DWORD got = 0;
    if (!hos_romfs_dir || (size_t)snprintf(path, sizeof path, "%s/%s", hos_romfs_dir, files[i].path) >= sizeof path) return 0;
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (f != INVALID_HANDLE_VALUE) {
        if (!ReadFile(f, b, LARGEST + 1, &got, NULL)) got = 0;
        CloseHandle(f);
    }
    int own = (long)got == files[i].size;
    for (int n = 0; n < 2 && own; n++) {
        const struct number *const v = &files[i].number[n];
        own = !memcmp(b + v->at, &v->game, 4);
        memcpy(b + v->at, &v->light, 4);
    }
    if (!own) {
        hos_log("shadows: %s is not the one of version 1.1.1: the game's own", files[i].path);
        return 0;
    }
    if ((size_t)snprintf(path, sizeof path, "%s/cache", hos_ps5_data_dir()) >= sizeof path) return 0;
    CreateDirectoryA(path, NULL);
    if ((size_t)snprintf(out, cap, "%s/shadows%d.bgyml", path, i) >= cap) return 0;
    FILE *w = fopen(out, "wb");
    int ok = w && fwrite(b, 1, got, w) == got;
    if (w && fclose(w)) ok = 0;
    if (!ok) hos_log("shadows: %s could not be written: the game's own", out);
    return ok;
}

/* mods.c: the file for a RomFS path (key: lower case, '/'), 1 with one */
int hos_light_shadows_romfs(const char *key, char *out, size_t cap) {
    static volatile LONG state[2];   /* (0 not asked, 1 being made, 2 there, 3 the game's own) */
    static char path[2][MAX_PATH];
    const int i = !strcasecmp(key, files[0].path) ? 0 : !strcasecmp(key, files[1].path) ? 1 : -1;
    if (i < 0) return 0;
    static volatile LONG on = -1;
    if (on < 0) {
        const char *const e = getenv("HOS_LIGHT_SHADOWS");
        const int v = (e && *e ? atoi(e) : hos_ini_option("lighter_shadows", 0)) != 0;
        if (InterlockedExchange(&on, v) < 0 && v) hos_log("shadows: lighter (the menu's Lighter shadows): the sun's reach 200, in two passes");
    }
    if (!on) return 0;
    if (InterlockedCompareExchange(&state[i], 1, 0) == 0) InterlockedExchange(&state[i], make(i, path[i], MAX_PATH) ? 2 : 3);
    while (state[i] == 1) Sleep(1);
    if (state[i] != 2) return 0;
    snprintf(out, cap, "%s", path[i]);
    return 1;
}
#endif
