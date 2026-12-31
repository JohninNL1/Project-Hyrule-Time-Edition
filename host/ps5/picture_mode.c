/* (PS5) The settings menu's Picture mode, read at the start: host/ps5_picture_mode.h */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include "../hos.h"
#include "../hos_paths.h"
#include "../options_path.h"
#include "../ps5_picture_mode.h"

static int saved_in(const char *path) {   /* (picture_mode='s number, -1 for none) */
    FILE *f = path && *path ? fopen(path, "r") : NULL;
    if (!f) return -1;
    char line[256];
    int mode = -1;
    while (fgets(line, sizeof line, f))
        if (!strncmp(line, "picture_mode=", 13) && line[13] >= '0' && line[13] < '0' + HOS_PICTURE_N) mode = line[13] - '0';
    fclose(f);
    return mode;
}
static void put(const char *name, const char *value) { setenv(name, value, 1); }
static int qssr_in_title(void) {   /* (as gpu/vk/vk_qssr_ps5.cpp qssr_here, which there is no renderer to ask yet) */
    const char *e = getenv("RX_VK_QSSR");
    if (e && *e && !atoi(e)) return 0;
    char path[MAX_PATH + 32];
    DWORD n = hos_game_path_a(path, MAX_PATH);
    while (n && path[n - 1] != '/') n--;
    snprintf(path + n, sizeof path - n, "psml/libScePsmlMfsr2b.prx");
    FILE *f = fopen(path, "rb");
    if (f) fclose(f);
    return f != NULL;
}

/* After hyrule_env.txt and before the console's defaults, which fill only what is not set. The mode is read once: the menu may
   have saved another by the time the file is read again, and that one is the next start's */
void hos_ps5_picture_mode(void) {
    static int mode = -1;
    const char *asked = getenv("HOS_PICTURE_MODE");
    if (!asked || strcmp(asked, "menu")) return;
    if (mode < 0) {
        hos_options_choose(0, NULL);
        mode = saved_in(hos_options_file());
        if (mode < 0) {   /* (a first start: the title's own settings file, which hos_options_carry copies later) */
            char path[MAX_PATH + 32];
            DWORD n = hos_game_path_a(path, MAX_PATH);
            while (n && path[n - 1] != '/') n--;
            snprintf(path + n, sizeof path - n, "hyrule_options.ini");
            mode = saved_in(path);
        }
        if (mode < 0) mode = HOS_PICTURE_DEFAULT;
        if (mode >= HOS_PICTURE_4K60 && !qssr_in_title()) mode = HOS_PICTURE_4K30;
        hos_log("ps5: Picture mode: %s", hos_picture_modes[mode].name);
    }
    hos_picture_mode_switches(mode, put);
    const char run[2] = {(char)('0' + mode), 0};
    setenv("HOS_PICTURE_MODE_RUN", run, 1);   /* (what this run started with: the menu's part) */
}
