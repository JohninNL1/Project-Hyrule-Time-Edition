/* (PS5) The settings menu's Picture mode, read at the start: host/ps5_picture_mode.h */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include "../hos.h"
#include "../hos_paths.h"
#include "../options_path.h"
#include "../ps5_console_policy.h"
#include "../ps5_picture_mode.h"
#include "../ps5_vr_picture.h"

static int saved_number(const char *path, const char *key, int n) {   /* (key's number, under n; -1 for none) */
    FILE *f = path && *path ? fopen(path, "r") : NULL;
    if (!f) return -1;
    char line[256];
    int mode = -1;
    while (fgets(line, sizeof line, f))
        if (!strncmp(line, key, strlen(key)) && line[strlen(key)] >= '0' && line[strlen(key)] < '0' + n) mode = line[strlen(key)] - '0';
    fclose(f);
    return mode;
}
static int saved_in(const char *path) { return saved_number(path, "picture_mode=", HOS_PICTURE_N); }
static void put(const char *name, const char *value) { setenv(name, value, 1); }
int hos_ps5_console_model(void);
static int qssr_in_title(void) {   /* (as gpu/vk/vk_qssr_ps5.cpp qssr_here, which there is no renderer to ask yet) */
    const int model = hos_ps5_console_model();
    if (model == HOS_CONSOLE_MODEL_PRO)   /* (system PSSR; the QSSR module and its switches are ignored) */
        return 1;
    if (model != HOS_CONSOLE_MODEL_BASE)  /* (unknown console: no native upscaler route) */
        return 0;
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

/* (gpu/headset) 1: a PS VR2 is connected, 0: none, -1: the USB devices cannot be read */
extern int hos_headset_connected(void) __attribute__((weak));
/* The game's whole picture as the VR picture has it (host/ps5_vr_picture.h; HOS_HEADSET_PICTURE=<0-3> for a run), NULL: the Picture mode's. The game
   reads its size once, at the start, so this one is for the TV as well then: without a headset the TV keeps its own */
static const char *vr_output(void) {
    static const char *size;
    static int read;
    if (read) return size;
    read = 1;
    const char *e = getenv("HOS_HEADSET_PICTURE");
    const int saved = e && *e >= '0' && *e < '0' + HOS_VR_PICTURE_N ? *e - '0' : saved_number(hos_options_file(), "vr_picture=", HOS_VR_PICTURE_N);
    const int there = hos_headset_connected ? hos_headset_connected() : 0;
    const struct hos_vr_picture *p = &hos_vr_pictures[saved < 0 ? HOS_VR_PICTURE_DEFAULT : saved];
    if (there > 0 || (there < 0 && saved >= 0)) size = p->output;
    if (there) hos_log("ps5: VR picture: %s; the whole picture is %s (headset %d)", p->name, size ? size : "the Picture mode's", there);
    return size;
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
    if (vr_output()) put("HOS_OUTPUT_RES", vr_output());
    const char run[2] = {(char)('0' + mode), 0};
    setenv("HOS_PICTURE_MODE_RUN", run, 1);   /* (what this run started with: the menu's part) */
}
