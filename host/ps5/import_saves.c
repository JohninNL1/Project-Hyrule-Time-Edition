/* PS5: the saves, the menu's settings and language.txt of an install from before, copied once into the title's data folder
   (host/ps5/data_dir.c). They were in the title's own folder, or in a homebrew folder. Copied when the data folder has no user/ yet,
   and only read there: the old ones stay as they are. So a user/ folder put into PPSA93339 before a package is made of it comes
   along with the package. The copy is made as user.new and renamed once it is whole. */
#include <windows.h>
#include "file_permissions.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>

void hos_log(const char *fmt, ...);
void hos_ps5_klog_now(const char *fmt, ...);
const char *hos_ps5_data_dir(void);

/* A notification of the console's, as the homebrew environments show them */
#ifdef __PROSPERO__
int sceKernelSendNotificationRequest(uint32_t device, void *request, size_t size, int blocking);
#endif
void hos_ps5_notice(const char *text) {
    hos_ps5_klog_now("[ps5] notice: %s", text);
#ifdef __PROSPERO__
    static struct { uint8_t reserved[45]; char message[3075]; } request;
    snprintf(request.message, sizeof request.message, "%s", text);
    sceKernelSendNotificationRequest(0, &request, sizeof request, 0);
#endif
}

static int there(const char *path) { return GetFileAttributesA(path) != INVALID_FILE_ATTRIBUTES; }
static int copied;
static int copy_folder(const char *from, const char *to, int top) {
    char a[MAX_PATH], b[MAX_PATH];
    if (snprintf(a, sizeof a, "%s/*", from) >= (int)sizeof a) return 0;
    if (!CreateDirectoryA(to, NULL) && !there(to)) return 0;
    WIN32_FIND_DATAA e;
    HANDLE h = FindFirstFileA(a, &e);
    if (h == INVALID_HANDLE_VALUE) return 0;   /* (a folder that is there lists itself at least) */
    int ok = 1;
    do {
        const char *n = e.cFileName;
        if (!strcmp(n, ".") || !strcmp(n, "..") || (top && !strcmp(n, "cache"))) continue;   /* (the game makes its cache again) */
        if (snprintf(a, sizeof a, "%s/%s", from, n) >= (int)sizeof a || snprintf(b, sizeof b, "%s/%s", to, n) >= (int)sizeof b) ok = 0;
        else if (e.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ok = copy_folder(a, b, 0);
        else ok = CopyFileA(a, b, FALSE) != 0, copied += ok;
    } while (ok && FindNextFileA(h, &e));
    FindClose(h);
    return ok;
}

/* An install from before 2026-12-31 has files that begin with the title's name of then, longshot_. The settings go on under the
   new name, unless there are some already; what the game makes again (cache/: the swap file alone was up to half of the data
   folder) is deleted, so it does not take the room of the new ones. Only files of that name, only in these two folders. */
static void new_names(const char *data, const char *folder, int settings) {
    char a[MAX_PATH], b[MAX_PATH];
    WIN32_FIND_DATAA e;
    const char *old = settings ? "longshot_options" : "longshot_";
    if (snprintf(a, sizeof a, "%s/%s/*", data, folder) >= (int)sizeof a) return;
    HANDLE h = FindFirstFileA(a, &e);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        const char *n = e.cFileName;
        if ((e.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || strncmp(n, old, strlen(old))) continue;
        if (snprintf(a, sizeof a, "%s/%s/%s", data, folder, n) >= (int)sizeof a) continue;
        if (!settings) { if (DeleteFileA(a)) hos_log("cache: %s, of an earlier version, deleted", a); continue; }
        if (snprintf(b, sizeof b, "%s/%s/hyrule_%s", data, folder, n + sizeof "longshot_" - 1) >= (int)sizeof b || there(b)) continue;
        if (MoveFileExA(a, b, 0)) hos_log("saves: the settings %s are now %s", a, b);
    } while (FindNextFileA(h, &e));
    FindClose(h);
}

static void import_saves(void) {
    static const char *const before[] = {HOS_PS5_TITLE_ROOT, "/data/homebrew/PPSA93339", "/data/hyrule/PPSA93339", "/data/hyrule",
                                         "/data/longshot/PPSA93339", "/data/longshot"}   /* (the last two: an earlier version's) */;
    const char *data = hos_ps5_data_dir();
    char user[MAX_PATH], part[MAX_PATH], from[MAX_PATH], to[MAX_PATH];
    snprintf(user, sizeof user, "%s/user", data), snprintf(part, sizeof part, "%s/user.new", data);
    if (there(user)) return;
    for (size_t i = 0; i < sizeof before / sizeof *before; i++) {
        snprintf(from, sizeof from, "%s/user", before[i]);
        if (!strcmp(before[i], data) || !there(from)) continue;
        if (!copy_folder(from, part, 1) || !MoveFileExA(part, user, 0)) {
            hos_log("saves: %s could not be copied to %s (error %lu): it stays as it is", from, user, (unsigned long)GetLastError());
            hos_ps5_notice("Your earlier saves could not be copied. They are still in the old folder.");
            return;
        }
        snprintf(from, sizeof from, "%s/language.txt", before[i]), snprintf(to, sizeof to, "%s/language.txt", data);
        if (there(from) && !there(to)) CopyFileA(from, to, TRUE);
        hos_log("saves: %d files copied from %s/user to %s (the old ones stay as they are)", copied, before[i], user);
        return;
    }
}

void hos_ps5_import_saves(void) {
    static int done;
    if (done) return;
    done = 1;
    import_saves();
    new_names(hos_ps5_data_dir(), "user", 1), new_names(hos_ps5_data_dir(), "cache", 0);
}
