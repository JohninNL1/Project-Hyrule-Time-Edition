/* The folder with the game's files (image.bin, the prepared shaders, the settings a build ships). The title's own; a second title without
 * them, the one for the headset, uses those of the game installed in /data/homebrew: 42 GB that need not be there twice. */
#ifndef HOS_PS5_GAME_FOLDER_H
#define HOS_PS5_GAME_FOLDER_H
#define HOS_PS5_GAME_BESIDE "/data/homebrew/PPSA93339/"
static inline const char *hos_ps5_pick_exe(int (*there)(const char *path)) {
    if (!there("/app0/image.bin") && there(HOS_PS5_GAME_BESIDE "image.bin")) return HOS_PS5_GAME_BESIDE "eboot.bin";
    return "/app0/eboot.bin";
}
#endif
