/* PS5: the title's writable data folder (host/ps5/win32_ps5.h hos_ps5_data_dir).

   The title never writes in its own folder. /app0 is read-only in an installed package (fpkg), so everything made at run time
   goes to the folder the console gives this title alone, /download0: saves, the menu's settings, language.txt, the caches, the
   swap file, crash records. sce_sys/param.json's downloadDataSize (in MiB) makes it and sets its size. A folder install has it
   too, so both kinds of install work the same way. Saves from before are copied once: host/ps5/import_saves.c.
   HOS_PS5_DATA names another folder (a developer's test), never one in /app0. Without /download0 a folder of the homebrew
   environment outside the title is tried; without that one nothing can be saved, and the player is told on the screen.

   This file is separate from win32_ps5.c so the choice can be tested on a PC: tests/test_ps5_private_data.py. */
#include <windows.h>
#include "file_permissions.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

void hos_ps5_klog_now(const char *fmt, ...);
const char *hos_ps5_data_dir(void);
void hos_ps5_notice(const char *text);

/* Only the title's private folder or an explicitly configured homebrew
   subfolder can be selected. Never chmod /data, /mnt, /tmp or a caller's
   arbitrary HOS_PS5_DATA path. prepare() also rejects .. and every symlink. */
static int ps5_owned_data_path(const char *path) {
    static const char *const roots[] = {HOS_PS5_PRIVATE_ROOT, "/data/hyrule", "/tmp/hyrule",
                                        "/mnt/ext0/PPSA93339", "/mnt/ext1/PPSA93339"};
    if (!path || !*path) return 0;
    /* Registration must never broaden this allowlist during normalization.
       Require canonical components (a trailing slash is harmless), rejecting
       aliases such as /data/homebrew/. and /data/homebrew// before any chmod. */
    if (strstr(path, "//") || strchr(path, '\\')) return 0;
    for (const char *p = path; *p; ++p)
        if (p[0] == '/' && p[1] == '.' &&
            (!p[2] || p[2] == '/' || (p[2] == '.' && (!p[3] || p[3] == '/')))) return 0;
    if (!strncmp(path, "/data/homebrew/", 15) && path[15]) return 1;
    for (size_t i = 0; i < sizeof roots / sizeof *roots; ++i) {
        const size_t n = strlen(roots[i]);
        if (!strncmp(path, roots[i], n) && (!path[n] || path[n] == '/')) return 1;
    }
    return 0;
}
static int ps5_dir_writable(const char *dir, int make) {
    if (!dir || !*dir || strlen(dir) >= MAX_PATH || !ps5_owned_data_path(dir)) {
        errno = EPERM;
        return 0;
    }
    if (hos_ps5_permissions_prepare(dir, make) != 0) {
        const int error = errno;
        hos_ps5_klog_now("[ps5] data: cannot guarantee public permissions in %s (errno %d); "
                         "choose a writable homebrew data folder before starting the title", dir, error);
        errno = error;
        return 0;
    }
    char probe[MAX_PATH + 32];
    snprintf(probe, sizeof probe, "%s/.hyrule-write-XXXXXX", dir);
    const int fd = mkstemp(probe);
    if (fd < 0) {
        const int error = errno;
        hos_ps5_klog_now("[ps5] data: write probe mkstemp failed for %s (errno %d)", probe, error);
        errno = error;
        return 0;
    }
    const int closed = close(fd);
    const int close_error = errno;
    const int removed = unlink(probe);
    const int remove_error = errno;
    if (closed) hos_ps5_klog_now("[ps5] data: write probe close failed for %s (errno %d)", probe, close_error);
    if (removed) hos_ps5_klog_now("[ps5] data: write probe unlink failed for %s (errno %d)", probe, remove_error);
    if (closed || removed) errno = closed ? close_error : remove_error;
    return closed == 0 && removed == 0;
}

static char ps5_data[MAX_PATH];
static int ps5_data_ready;

const char *hos_ps5_data_dir(void) {
    if (ps5_data_ready) return ps5_data;
    ps5_data_ready = 1;
    const char *chosen = NULL;
    const char *env = getenv("HOS_PS5_DATA");
    char env_dir[MAX_PATH];
    if (env && *env) {
        if (env[0] == '/' || env[0] == '\\') snprintf(env_dir, sizeof env_dir, "%s", env);
        else snprintf(env_dir, sizeof env_dir, "/data/homebrew/%s", env);
        if (ps5_dir_writable(env_dir, 1)) chosen = env_dir;
        else hos_ps5_klog_now("[ps5] data: HOS_PS5_DATA=%s is not writable; using a default", env);
    }
    static const char *const defaults[] = {HOS_PS5_PRIVATE_ROOT, "/data/hyrule/PPSA93339", "/data/hyrule"};
    for (size_t i = 0; !chosen && i < sizeof defaults / sizeof *defaults; i++)
        if (ps5_dir_writable(defaults[i], i != 0)) chosen = defaults[i];   /* (the console makes the private one) */
    if (!chosen) hos_ps5_notice("This game cannot save: its data folder (/download0) is missing. Install the game again.");
    snprintf(ps5_data, sizeof ps5_data, "%s", chosen ? chosen : HOS_PS5_PRIVATE_ROOT);
    size_t n = strlen(ps5_data);
    while (n > 1 && (ps5_data[n - 1] == '/' || ps5_data[n - 1] == '\\')) ps5_data[--n] = 0;
    hos_ps5_klog_now("[ps5] runtime data: %s%s", ps5_data,
                     chosen ? "" : " (nothing writable was found: caches and saves may not persist)");
    return ps5_data;
}
