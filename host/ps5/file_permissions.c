/* PS5-only link wraps: keep every title data creation and atomic publication
 * public (files 0666, directories 0777), including libc stdio, C++ filesystem
 * and the driver's caches.
 * Permission checks precede truncation. No symlink is followed for mutations.
 * SDK *at shims resolve paths in user space, so the console still requires other
 * applications not to rename its directories while the title is running. */
#define _GNU_SOURCE
#include "file_permissions.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifndef PATH_MAX
#define PATH_MAX 4096
#endif

extern int __real_open(const char *, int, ...);
#if defined(__PROSPERO__) || defined(HOS_PS5_SDK_AT_SHIMS)
/* --defsym original=ps5_original and --wrap=original cannot coexist: lld
 * can bind __real_original to zero. Call SDK shims directly instead. */
#define real_openat ps5_openat
#define real_mkdirat ps5_mkdirat
#define real_fchmodat ps5_fchmodat
#else
#define real_openat __real_openat
#define real_mkdirat __real_mkdirat
#define real_fchmodat __real_fchmodat
#endif
extern int real_openat(int, const char *, int, ...);
extern int __real_mkdir(const char *, mode_t);
extern int real_mkdirat(int, const char *, mode_t);
extern int __real_chmod(const char *, mode_t);
extern int __real_fchmod(int, mode_t);
extern int real_fchmodat(int, const char *, mode_t, int);
extern FILE *__real_fopen(const char *, const char *);
extern FILE *__real_freopen(const char *, const char *, FILE *);
extern int __real_rename(const char *, const char *);
extern int __real_unlink(const char *);
extern int __real_rmdir(const char *);
extern int __real_remove(const char *);
static char data_root[PATH_MAX];
/* The console's private folder for this title is the data root. No other application sees it, so it needs no public permissions and
 * no defence against other people's links; and what the console allows on that mount beyond plain reads and writes is not relied on. */
static int private_root;
/* Only bypass wrappers while an SDK *at shim calls its underlying libc API. */
static _Thread_local int internal;
static atomic_uint sequence;

void hos_ps5_permissions_init(void) {
#ifdef __PROSPERO__
    /* A title cannot import libc umask. The SDK documents that this kernel
     * applies no creation mask; its shim reports that fact. Every persistent
     * descriptor is still fchmod'ed and checked before any write below. */
    extern mode_t ps5_umask(mode_t);
    (void)ps5_umask(0);
#else
    umask(0);
#endif
}
/* Set the mask before C++ static initializers can create a cache. Data writes
 * themselves remain blocked until an owned root has been selected. */
__attribute__((constructor)) static void initial_permissions(void) { hos_ps5_permissions_init(); }

static int raw_openat(int dir, const char *path, int flags, mode_t mode) {
    ++internal; int fd = real_openat(dir, path, flags, mode); --internal; return fd;
}
static int raw_mkdirat(int dir, const char *path, mode_t mode) {
    ++internal; int r = real_mkdirat(dir, path, mode); --internal; return r;
}
static int fail(int e) { errno = e; return -1; }
static int close_error(int fd) { int e = errno; close(fd); errno = e; return -1; }

/* Resolve relative SDK descriptors using the SDK's own descriptor registry.
 * Native tests use procfs, which gives the same absolute identity. */
static int at_path(int dir, const char *path, char out[PATH_MAX]) {
    char base[PATH_MAX];
    if (!path || !*path) return fail(EINVAL);
    if (path[0] == '/') {
        if (strlen(path) >= PATH_MAX) return fail(ENAMETOOLONG);
        strcpy(out, path); return 0;
    }
    if (dir == AT_FDCWD) {
        if (!getcwd(base, sizeof base)) return -1;
    } else {
#ifdef __PROSPERO__
        int ps5p_resolve_at(int, const char *, char *, size_t);
        if (ps5p_resolve_at(dir, ".", base, sizeof base)) return -1;
        size_t n = strlen(base);
        if (n >= 2 && !strcmp(base + n - 2, "/.")) base[n - 2] = 0;
#else
        char proc[64]; snprintf(proc, sizeof proc, "/proc/self/fd/%d", dir);
        ssize_t n = readlink(proc, base, sizeof base - 1);
        if (n < 0) return -1;
        base[n] = 0;
#endif
    }
    int n = snprintf(out, PATH_MAX, "%s/%s", base, path);
    return n >= PATH_MAX ? fail(ENAMETOOLONG) : 0;
}
static int normalize(const char *path, char out[PATH_MAX]) {
    char absolute[PATH_MAX];
    if (at_path(AT_FDCWD, path, absolute)) return -1;
    size_t n = 0;
    for (char *p = absolute; *p;) {
        while (*p == '/') ++p;
        if (!*p) break;
        char *end = strchr(p, '/'); size_t len = end ? (size_t)(end - p) : strlen(p);
        if (len == 2 && p[0] == '.' && p[1] == '.') return fail(EPERM);
        if (!(len == 1 && *p == '.')) {
            if (n + len + 1 >= PATH_MAX) return fail(ENAMETOOLONG);
            out[n++] = '/'; memcpy(out + n, p, len); n += len;
        }
        p += len;
    }
    if (!n) out[n++] = '/';
    out[n] = 0; return 0;
}
static int inside(const char *path) {
    size_t n = strlen(data_root);
    return n && !strncmp(path, data_root, n) && (!path[n] || path[n] == '/');
}
static int permission_failure(const char *stage, const char *path, int fd, const struct stat *s) {
    const int error = errno;
#ifdef __PROSPERO__
    extern void hos_ps5_klog_now(const char *, ...);
    hos_ps5_klog_now("[ps5] permissions: %s failed: root=%s path=%s fd=%d mode=%o nlink=%llu errno=%d",
                     stage, data_root, path ? path : "(descriptor)", fd,
                     s ? (unsigned)s->st_mode : 0,
                     s ? (unsigned long long)s->st_nlink : 0, error);
#else
    (void)stage; (void)path; (void)fd; (void)s;
#endif
    errno = error;
    return -1;
}
static int public_fd(int fd) {
    struct stat s;
    if (fstat(fd, &s)) return permission_failure("fstat-before", NULL, fd, NULL);
    if (!S_ISREG(s.st_mode) && !S_ISDIR(s.st_mode)) {
        errno = EPERM; return permission_failure("inode-type", NULL, fd, &s);
    }
    /* A hard link can belong to another application. Never alter its inode.
     * The PS5 title ABI reports zero links even for newly created files. */
    if (S_ISREG(s.st_mode) && s.st_nlink != 1
#ifdef __PROSPERO__
        && s.st_nlink != 0
#endif
       ) {
        errno = EMLINK; return permission_failure("link-count", NULL, fd, &s);
    }
    const mode_t wanted = S_ISDIR(s.st_mode) ? 0777 : 0666;
    if ((s.st_mode & 07777) != wanted && __real_fchmod(fd, wanted))
        return permission_failure("fchmod", NULL, fd, &s);
    if (fstat(fd, &s)) return permission_failure("fstat-after", NULL, fd, NULL);
    if ((s.st_mode & 07777) != wanted) {
        errno = EACCES; return permission_failure("mode-after", NULL, fd, &s);
    }
    return 0;
}
/* Open every ancestor separately with NOFOLLOW. Never chmod ancestors outside
 * the chosen root. SDK openat also records descriptors needed by its *at API. */
static int parent_fd(const char *path, char leaf[PATH_MAX], int create) {
    char work[PATH_MAX]; strcpy(work, path);
    char *last = strrchr(work, '/');
    if (!last || !last[1]) return fail(EINVAL);
    strcpy(leaf, last + 1); *last = 0;
    int fd = raw_openat(AT_FDCWD, "/", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW, 0);
    if (fd < 0) return -1;
    char prefix[PATH_MAX] = "";
    /* A root-level leaf leaves work empty: work + 1 still contains the
     * removed leaf and must not be walked as another ancestor. */
    for (char *p = work + 1; *work && *p;) {
        char *end = strchr(p, '/'); if (end) *end = 0;
        size_t n = strlen(prefix); snprintf(prefix + n, sizeof prefix - n, "/%s", p);
        int next = raw_openat(fd, p, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW, 0);
        if (next < 0 && errno == ENOENT && create) {
            if (raw_mkdirat(fd, p, 0777) && errno != EEXIST) return close_error(fd);
            next = raw_openat(fd, p, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW, 0);
        }
        if (next < 0) return close_error(fd);
        close(fd); fd = next;
        if (inside(prefix) && public_fd(fd)) return close_error(fd);
        if (!end) break;
        p = end + 1;
    }
    return fd;
}
int hos_ps5_permissions_prepare(const char *root, int create) {
    char path[PATH_MAX], leaf[PATH_MAX];
    hos_ps5_permissions_init();
    if (normalize(root, path) || !strcmp(path, "/")) return fail(EINVAL);
    if (!strcmp(path, HOS_PS5_PRIVATE_ROOT)) {   /* (data_dir.c's write probe says whether it is there) */
        strcpy(data_root, path); private_root = 1; return 0;
    }
    /* Selection is an early, single-threaded startup operation. */
    const int previous_private = private_root; private_root = 0;
    char previous[PATH_MAX]; strcpy(previous, data_root); strcpy(data_root, path);
    int parent = parent_fd(path, leaf, create);
    if (parent < 0) { strcpy(data_root, previous); private_root = previous_private; return -1; }
    int fd = raw_openat(parent, leaf, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW, 0);
    if (fd < 0 && errno == ENOENT && create) {
        if (!raw_mkdirat(parent, leaf, 0777) || errno == EEXIST)
            fd = raw_openat(parent, leaf, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW, 0);
    }
    int e = errno; close(parent); errno = e;
    if (fd < 0) { strcpy(data_root, previous); private_root = previous_private; return -1; }
    int r = public_fd(fd);
    e = errno; close(fd); errno = e;
    if (r) strcpy(data_root, previous), private_root = previous_private;
    return r;
}
static int special(const char *path) {
    struct stat s;
    return lstat(path, &s) == 0 && !S_ISLNK(s.st_mode) && !S_ISREG(s.st_mode) && !S_ISDIR(s.st_mode);
}
int __wrap_open(const char *path, int flags, ...) {
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = (mode_t)va_arg(ap, int); va_end(ap); }
    if (internal) return __real_open(path, flags, mode);
    if (!(flags & (O_CREAT | O_TRUNC)) && (flags & O_ACCMODE) == O_RDONLY)
        return __real_open(path, flags, mode);
    char normalized[PATH_MAX], leaf[PATH_MAX];
    if (normalize(path, normalized)) return -1;
    if (special(normalized)) return __real_open(normalized, flags, mode);
    if (!inside(normalized)) {
        return fail(EPERM);
    }
    if (private_root) return raw_openat(AT_FDCWD, normalized, flags, 0666);
    int parent = parent_fd(normalized, leaf, 0);
    if (parent < 0) return permission_failure("write-parent", normalized, -1, NULL);
    /* Remove TRUNC until the descriptor is public and confirmed regular. */
    int fd = raw_openat(parent, leaf, (flags & ~O_TRUNC) | O_NOFOLLOW | O_NONBLOCK, 0666);
    int e = errno; close(parent); errno = e;
    if (fd < 0) return permission_failure("write-open", normalized, fd, NULL);
    if (public_fd(fd)) return close_error(fd);
    if ((flags & O_TRUNC) && ftruncate(fd, 0)) {
        permission_failure("ftruncate", normalized, fd, NULL); return close_error(fd);
    }
    if (!(flags & O_NONBLOCK)) {
        int fl = fcntl(fd, F_GETFL);
        if (fl < 0) {
            permission_failure("fcntl-getfl", normalized, fd, NULL); return close_error(fd);
        }
        if (fcntl(fd, F_SETFL, fl & ~O_NONBLOCK)) {
            permission_failure("fcntl-setfl", normalized, fd, NULL); return close_error(fd);
        }
    }
    return fd;
}
int __wrap_creat(const char *path, mode_t mode) {
    return __wrap_open(path, O_CREAT | O_WRONLY | O_TRUNC, mode);
}
int __wrap_openat(int dir, const char *path, int flags, ...) {
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = (mode_t)va_arg(ap, int); va_end(ap); }
    if (internal) return real_openat(dir, path, flags, mode);
    if (!(flags & (O_CREAT | O_TRUNC)) && (flags & O_ACCMODE) == O_RDONLY)
        return real_openat(dir, path, flags, mode);
    char absolute[PATH_MAX]; if (at_path(dir, path, absolute)) return -1;
    return __wrap_open(absolute, flags, mode);
}
static int stdio_flags(const char *mode) {
    if (!mode || !*mode) return fail(EINVAL);
    int flags;
    switch (*mode) {
        case 'r': flags = O_RDONLY; break;
        case 'w': flags = O_WRONLY | O_CREAT | O_TRUNC; break;
        case 'a': flags = O_WRONLY | O_CREAT | O_APPEND; break;
        default: return fail(EINVAL);
    }
    if (strchr(mode, '+')) flags = (flags & ~O_ACCMODE) | O_RDWR;
    if (strchr(mode, 'x')) flags |= O_EXCL;
    if (strchr(mode, 'e')) flags |= O_CLOEXEC;
    return flags;
}
FILE *__wrap_fopen(const char *path, const char *mode) {
    if (internal) return __real_fopen(path, mode);
    int flags = stdio_flags(mode); if (flags < 0) return NULL;
    if (flags == O_RDONLY) return __real_fopen(path, mode);
    int fd = __wrap_open(path, flags, 0666); if (fd < 0) return NULL;
    FILE *f = fdopen(fd, mode); if (!f) close_error(fd); return f;
}
FILE *__wrap_freopen(const char *path, const char *mode, FILE *stream) {
    int flags = stdio_flags(mode); if (flags < 0) return NULL;
    if (internal || flags == O_RDONLY) return __real_freopen(path, mode, stream);
    /* Obtain and permission-check the target before touching its contents.
     * freopen itself has to retain the original FILE object (stdout etc.). */
    if (!path) { errno = EINVAL; return NULL; }
    int fd = __wrap_open(path, flags & ~O_TRUNC, 0666); if (fd < 0) return NULL;
    close(fd);
    /* The SDK libc fopen/freopen dynamic implementation cannot be interposed
     * internally; permissions and every ancestor were checked above. */
    return __real_freopen(path, mode, stream);
}
int __wrap_mkdir(const char *path, mode_t mode) {
    if (internal) return __real_mkdir(path, mode);
    char normalized[PATH_MAX], leaf[PATH_MAX];
    if (normalize(path, normalized)) return -1;
    if (!inside(normalized)) return fail(EPERM);
    if (private_root) return raw_mkdirat(AT_FDCWD, normalized, 0777);
    int parent = parent_fd(normalized, leaf, 0); if (parent < 0) return -1;
    int r = raw_mkdirat(parent, leaf, 0777);
    if (!r) {
        int fd = raw_openat(parent, leaf, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC, 0);
        if (fd < 0) r = -1;
        else { r = public_fd(fd); int e = errno; close(fd); errno = e; }
    }
    int e = errno; close(parent); errno = e; return r;
}
int __wrap_mkdirat(int dir, const char *path, mode_t mode) {
    if (internal) return real_mkdirat(dir, path, mode);
    char absolute[PATH_MAX]; if (at_path(dir, path, absolute)) return -1;
    return __wrap_mkdir(absolute, mode);
}
int __wrap_chmod(const char *path, mode_t mode) {
    if (internal) return __real_chmod(path, mode);
    char normalized[PATH_MAX], leaf[PATH_MAX];
    if (normalize(path, normalized)) return -1;
    if (!inside(normalized)) {
        if (special(normalized)) return __real_chmod(normalized, mode);
        return fail(EPERM);
    }
    if (private_root) return 0;
    int parent = parent_fd(normalized, leaf, 0); if (parent < 0) return -1;
    int fd = raw_openat(parent, leaf, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0);
    int e = errno; close(parent); errno = e;
    if (fd < 0) return -1;
    int r = public_fd(fd); e = errno; close(fd); errno = e; return r;
}
int __wrap_fchmod(int fd, mode_t mode) {
    if (internal) return __real_fchmod(fd, mode);
    struct stat s;
    if (fstat(fd, &s)) return -1;
    if (!S_ISREG(s.st_mode) && !S_ISDIR(s.st_mode)) return __real_fchmod(fd, mode);
    if (private_root) return 0;
    char path[PATH_MAX];
    if (at_path(fd, ".", path)) return -1;
    size_t n = strlen(path); if (n >= 2 && !strcmp(path + n - 2, "/.")) path[n - 2] = 0;
    if (!inside(path)) return fail(EPERM);
    return public_fd(fd);
}
int __wrap_fchmodat(int dir, const char *path, mode_t mode, int flags) {
    if (internal) return real_fchmodat(dir, path, mode, flags);
    char absolute[PATH_MAX]; if (at_path(dir, path, absolute)) return -1;
    return __wrap_chmod(absolute, mode);
}
int __wrap_mkstemps(char *pattern, int suffix) {
    size_t n = pattern ? strlen(pattern) : 0;
    if (suffix < 0 || (size_t)suffix > n || n - (size_t)suffix < 6 ||
        strncmp(pattern + n - suffix - 6, "XXXXXX", 6)) return fail(EINVAL);
    char *xs = pattern + n - suffix - 6;
    static const char alphabet[] = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    for (unsigned attempt = 0; attempt < 256; ++attempt) {
        uint64_t v = ((uint64_t)(unsigned)getpid() << 32) ^ (uint64_t)time(NULL) ^
                     ((uint64_t)atomic_fetch_add(&sequence, 1) * UINT64_C(0x9e3779b97f4a7c15));
        for (int i = 0; i < 6; ++i) { xs[i] = alphabet[v % 62]; v /= 62; }
        int fd = __wrap_open(pattern, O_RDWR | O_CREAT | O_EXCL, 0666);
        if (fd >= 0 || errno != EEXIST) return fd;
    }
    return fail(EEXIST);
}
int __wrap_mkstemp(char *pattern) { return __wrap_mkstemps(pattern, 0); }

/* The title's own folder is only read. The calls above write in the data root alone; these are the ones that change a folder without
 * opening a file. */
static int in_title(const char *path) {
    char at[PATH_MAX];
    const size_t n = sizeof HOS_PS5_TITLE_ROOT - 1;
    if (!path || normalize(path, at)) return 1;   /* (one with .. in it is not followed, as for a write above) */
    return !strncmp(at, HOS_PS5_TITLE_ROOT, n) && (!at[n] || at[n] == '/');
}
int __wrap_rename(const char *from, const char *to) {
    return in_title(from) || in_title(to) ? fail(EROFS) : __real_rename(from, to);
}
int __wrap_unlink(const char *path) { return in_title(path) ? fail(EROFS) : __real_unlink(path); }
int __wrap_rmdir(const char *path) { return in_title(path) ? fail(EROFS) : __real_rmdir(path); }
int __wrap_remove(const char *path) { return in_title(path) ? fail(EROFS) : __real_remove(path); }
