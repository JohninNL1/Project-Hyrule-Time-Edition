"""A save file kept until its new content is whole (host/nn_fs.c, Longshot #4553): the save functions cut from their source and run
over a real folder, with stand-ins for the Windows file calls that can fail a write or end the program in the middle of one.

python -I -B tests/test_save_kept.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
from srccut import between, block  # noqa: E402

UID = "00000000000000010000000000000002"

SHIM = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../gpu/vk/compat/hyrule_env.h"
typedef unsigned DWORD;
typedef int BOOL, SRWLOCK;
typedef long long LONGLONG;
typedef struct { LONGLONG QuadPart; } LARGE_INTEGER;
typedef struct { DWORD Offset, OffsetHigh; } OVERLAPPED;
typedef void *HANDLE;
typedef struct { int unused; } WIN32_FIND_DATAA;
#define SRWLOCK_INIT 0
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define INVALID_FILE_ATTRIBUTES 0xffffffffu
#define GENERIC_READ 1
#define GENERIC_WRITE 2
#define FILE_SHARE_READ 1
#define FILE_SHARE_WRITE 2
#define FILE_ATTRIBUTE_NORMAL 0
#define FILE_BEGIN 0
#define OPEN_EXISTING 0
#define CREATE_ALWAYS 1
#define MOVEFILE_REPLACE_EXISTING 1
#define MOVEFILE_WRITE_THROUGH 8
#define _strdup strdup
#define HOS_FS_PATH 1024
#define R_OUT_OF_MEMORY 0xCA01
static int fail_writes, fail_copies, fail_deletes, fail_flushes, fail_moves, fail_closes, lookups;   /* (what fails; the look-ups made) */
/* a power cut to come: a deletion does not reach the disk, nor does the emptying of a file that is not flushed after it */
static int power_cut, emptied_fd = -1;
static char emptied_path[4096], emptied_was[4096];
static size_t emptied_size;
static void power_goes(void) {
    if (emptied_fd >= 0) { FILE *f = fopen(emptied_path, "wb"); fwrite(emptied_was, 1, emptied_size, f); fclose(f); }
    _exit(0);
}
static void AcquireSRWLockExclusive(SRWLOCK *l) { if (*l) abort(); *l = 1; }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { if (!*l) abort(); *l = 0; }
static void AcquireSRWLockShared(SRWLOCK *l) { AcquireSRWLockExclusive(l); }
static void ReleaseSRWLockShared(SRWLOCK *l) { ReleaseSRWLockExclusive(l); }
static const char *unix_path(const char *p) {
    static char b[4][4096];
    static int n;
    char *o = b[n++ & 3];
    snprintf(o, 4096, "%s", p);
    for (char *q = o; *q; q++) if (*q == '\\') *q = '/';
    return o;
}
static HANDLE CreateFileA(const char *p, DWORD access, DWORD share, void *sa, DWORD how, DWORD flags, HANDLE t) {
    (void)share, (void)sa, (void)flags, (void)t;
    if (how == CREATE_ALWAYS && fail_copies) return INVALID_HANDLE_VALUE;
    FILE *was = power_cut && how == CREATE_ALWAYS ? fopen(unix_path(p), "rb") : NULL;
    if (was) emptied_size = fread(emptied_was, 1, sizeof emptied_was, was), fclose(was), snprintf(emptied_path, sizeof emptied_path, "%s", unix_path(p));
    const int fd = open(unix_path(p), (access & GENERIC_WRITE ? O_RDWR : O_RDONLY) | (how == CREATE_ALWAYS ? O_CREAT | O_TRUNC : 0), 0666);
    if (was) emptied_fd = fd;
    return (HANDLE)(intptr_t)fd;
}
static BOOL CloseHandle(HANDLE h) { return !close((int)(intptr_t)h) && !fail_closes; }
static BOOL ReadFile(HANDLE h, void *to, DWORD n, DWORD *got, OVERLAPPED *ov) {
    (void)ov;
    const ssize_t r = read((int)(intptr_t)h, to, n);
    *got = r < 0 ? 0 : (DWORD)r;
    return r >= 0;
}
static BOOL WriteFile(HANDLE h, const void *from, DWORD n, DWORD *put, OVERLAPPED *ov) {
    *put = 0;
    if (ov && fail_writes) return 0;
    const ssize_t r = ov ? pwrite((int)(intptr_t)h, from, n, ov->Offset) : write((int)(intptr_t)h, from, n);
    *put = r < 0 ? 0 : (DWORD)r;
    return r >= 0;
}
static BOOL GetFileSizeEx(HANDLE h, LARGE_INTEGER *s) { struct stat st; if (fstat((int)(intptr_t)h, &st)) return 0; s->QuadPart = st.st_size; return 1; }
static BOOL SetFilePointerEx(HANDLE h, LARGE_INTEGER at, void *now, DWORD from) { (void)now, (void)from; return lseek((int)(intptr_t)h, at.QuadPart, SEEK_SET) >= 0; }
static BOOL SetEndOfFile(HANDLE h) { return !ftruncate((int)(intptr_t)h, lseek((int)(intptr_t)h, 0, SEEK_CUR)); }
static BOOL FlushFileBuffers(HANDLE h) {
    if (fail_flushes || fsync((int)(intptr_t)h)) return 0;
    if (emptied_fd == (int)(intptr_t)h) emptied_fd = -1;
    return 1;
}
static DWORD GetFileAttributesA(const char *p) { struct stat st; lookups++; return stat(unix_path(p), &st) ? INVALID_FILE_ATTRIBUTES : 0; }
static BOOL CreateDirectoryA(const char *p, void *sa) { (void)sa; return !mkdir(unix_path(p), 0777); }
static BOOL RemoveDirectoryA(const char *p) { return !rmdir(unix_path(p)); }
static BOOL DeleteFileA(const char *p) { return power_cut ? 1 : !fail_deletes && !unlink(unix_path(p)); }
static BOOL MoveFileExA(const char *a, const char *b, DWORD f) {
    if (fail_moves) return 0;
    if (!(f & MOVEFILE_REPLACE_EXISTING) && !access(unix_path(b), F_OK)) return 0;
    return !rename(unix_path(a), unix_path(b));
}
typedef struct { uint64_t x[8]; } Ctx;
#define HLE(sym) static void sym(Ctx *c)
#define ARG(i) (c->x[i])
#define RET(v) (c->x[0] = (uint64_t)(v))
#define GP(a) ((void *)(uintptr_t)(a))
#define hos_log(...) (printf(__VA_ARGS__), putchar('\n'))
static int hos_vcore_away(void) { return 0; }
static void hos_vcore_back(void) {}
static int hos_guest_range(uint64_t a, uint64_t n) { (void)a, (void)n; return 1; }
static int hos_commit(uint64_t a, uint64_t n) { (void)a, (void)n; return 1; }
static int writes_open;
static void wrote_now(void) {}
static const char *hos_user_dir;
static SRWLOCK mount_lock;
static int mount(const char *name, const char *root, int writable) { (void)name, (void)writable; CreateDirectoryA(root, NULL); return 1; }
typedef struct { HANDLE h; int writable; int kept, changed; } Handle;
static Handle *open_files[8];
static Handle *get_handle(Ctx *c, uint64_t id) { (void)c; return open_files[id]; }
static void free_handle(uint64_t id) { open_files[id] = NULL; }
"""

MAIN = r"""
/* the game's OpenFile for writing, WriteFile, SetFileSize, FlushFile and CloseFile on file f */
static void game_open(int f, const char *rel) {
    char path[HOS_FS_PATH];
    snprintf(path, sizeof path, "%s/%s", save_root, rel);
    for (char *p = path; *p; p++) if (*p == '/') *p = '\\';   /* (host_path) */
    Handle *fh = calloc(1, sizeof *fh);
    fh->h = CreateFileA(path, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    if (fh->h == INVALID_HANDLE_VALUE) printf("no %s\n", rel), exit(1);
    fh->writable = 1, fh->kept = kept_open(path), open_files[f] = fh;
}
static int game_size(int f, uint64_t n) { Ctx c = {{(uint64_t)f, n}}; SETSIZE(&c); return !c.x[0]; }
static int game_write(int f, uint64_t at, const char *s) { Ctx c = {{(uint64_t)f, at, (uint64_t)(uintptr_t)s, strlen(s)}}; WRITE(&c); return !c.x[0]; }
static int game_flush(int f) { Ctx c = {{(uint64_t)f}}; FLUSH(&c); return !c.x[0]; }
static void game_close(int f) { Ctx c = {{(uint64_t)f}}; CLOSE(&c); }
int main(int argc, char **argv) {
    (void)argc;
    setvbuf(stdout, NULL, _IONBF, 0);
    hos_user_dir = argv[1];
    user_mount("save", "save\\UID_HERE");
    printf("mounted: %d look-ups\n", lookups);
    int ok = 1;
    for (char **a = argv + 2; *a; a++) {
        char *v = strchr(*a, '=');
        if (v) *v++ = 0;
        const int f = strlen(*a) > 1 ? (*a)[1] - '0' : 0;
        switch ((*a)[0]) {
        case 'o': game_open(f, v); break;
        case 's': ok = game_size(f, (uint64_t)atoi(v)); printf("size %s\n", ok ? "ok" : "failed"); break;
        case 'w': ok = game_write(f, 0, v); printf("write %s\n", ok ? "ok" : "failed"); break;
        case 'f': ok = game_flush(f); printf("flush %s\n", ok ? "ok" : "failed"); break;
        case 'c': game_close(f); break;
        case 'F': fail_writes = atoi(v); break;
        case 'N': fail_copies = atoi(v); break;
        case 'D': fail_deletes = atoi(v); break;
        case 'L': fail_flushes = atoi(v); break;
        case 'R': fail_moves = atoi(v); break;
        case 'K': fail_closes = atoi(v); break;
        case 'P': power_cut = 1; break;
        case 'Q': power_goes();
        case 'M': user_mount("save", "save\\UID_HERE"); break;
        case 'X': _exit(0);   /* (the title closed in the middle) */
        }
    }
    return 0;
}
""".replace("UID_HERE", UID)


class SaveKept(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("clang") or shutil.which("gcc")
        if not cc or os.name == "nt":
            raise unittest.SkipTest("no C compiler with POSIX files")
        text = (ROOT / "host/nn_fs.c").read_text(encoding="utf-8")
        cut = {"WRITE": "HLE(_ZN2nn2fs9WriteFileENS0_10FileHandleElPKvmRKNS0_11WriteOptionE) {",
               "SETSIZE": "HLE(_ZN2nn2fs11SetFileSizeENS0_10FileHandleEl) {",
               "FLUSH": "HLE(_ZN2nn2fs9FlushFileENS0_10FileHandleE) {",
               "CLOSE": "HLE(_ZN2nn2fs9CloseFileENS0_10FileHandleE) {"}
        parts = [SHIM, block(text, "static void make_dirs(const char *path) {"),
                 between(text, "static char save_root[HOS_FS_PATH];", "/* nn::fs::IsSaveDataExisting(")]
        for name, head in cut.items():
            parts += ["#define %s %s" % (name, head[4:head.index(")")]), block(text, head)]
        cls.tmp = tempfile.TemporaryDirectory(prefix="hyrule-kept-")
        src, cls.binary = Path(cls.tmp.name) / "kept.c", Path(cls.tmp.name) / "kept.exe"
        src.write_text("\n".join(parts) + MAIN, encoding="utf-8")
        build = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wno-unused-function", "-O1", "-I", str(ROOT / "host"), str(src), "-o",
                                str(cls.binary)], text=True, capture_output=True)
        if build.returncode:
            raise AssertionError(build.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix="hyrule-user-")
        self.addCleanup(self.home.cleanup)
        self.user = Path(self.home.name) / "user"
        self.save = self.user / "save" / UID
        (self.save / "slot_03").mkdir(parents=True)
        self.progress = self.save / "slot_03" / "progress.sav"
        self.progress.write_text("earlier")
        self.kept = self.user / "save-kept" / UID
        self.cut = self.user / "save-cut" / UID

    def play(self, *steps, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
        full.update(env)
        run = subprocess.run([str(self.binary), str(self.user), *steps], text=True, capture_output=True, timeout=30, env=full)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def test_a_good_save(self):
        out = self.play("o=slot_03/progress.sav", "s=0", "w=new save", "c")
        self.assertEqual(self.progress.read_text(), "new save")
        self.assertFalse(self.kept.exists(), "the copy's folder stays only while a copy is in it")
        self.assertFalse(self.cut.exists())
        self.assertEqual(out, "mounted: 1 look-ups\nsize ok\nwrite ok\n", "one look-up at a usual start, nothing logged")

    def test_a_failed_write_puts_the_earlier_file_back(self):
        out = self.play("o=slot_03/progress.sav", "s=0", "F=1", "w=new save", "c")
        self.assertIn("write failed", out)
        self.assertIn("the file from before it is back", out)
        self.assertEqual(self.progress.read_text(), "earlier")
        self.assertFalse(self.kept.exists())

    def test_the_title_closed_in_the_middle(self):
        self.play("o=slot_03/progress.sav", "s=0", "X")
        self.assertEqual(self.progress.read_text(), "")
        self.assertEqual((self.kept / "slot_03-progress.sav").read_text(), "earlier")
        out = self.play()
        self.assertIn("never ended: the file from before it is back", out)
        self.assertEqual(self.progress.read_text(), "earlier")
        self.assertEqual((self.cut / "slot_03-progress.sav").read_text(), "", "what the write had left is kept aside")
        self.assertFalse(self.kept.exists())
        self.assertEqual(self.play(), "mounted: 1 look-ups\n", "and the start after that is a usual one")

    def test_closed_before_the_copy_was_whole(self):
        self.kept.mkdir(parents=True)
        (self.kept / "slot_03-progress.sav.new").write_text("ear")
        self.play()
        self.assertEqual(self.progress.read_text(), "earlier")
        self.assertFalse(self.kept.exists())

    def test_mounted_again_during_a_write(self):
        self.play("o=slot_03/progress.sav", "s=0", "M", "w=new save", "c")
        self.assertEqual(self.progress.read_text(), "new save")
        self.assertFalse(self.kept.exists())

    def test_two_handles_and_two_files(self):
        (self.save / "option.sav").write_text("options")
        self.play("o0=slot_03/progress.sav", "o1=slot_03/progress.sav", "o2=option.sav", "s0=0", "w0=new save", "c0",
                  "F=1", "w1=x", "F=0", "s2=0", "w2=new options", "c2", "c1")
        self.assertEqual(self.progress.read_text(), "earlier", "the last handle's close puts it back")
        self.assertEqual((self.save / "option.sav").read_text(), "new options")
        self.assertFalse(self.kept.exists())

    def test_a_copy_that_cannot_be_deleted(self):
        out = self.play("o=slot_03/progress.sav", "s=0", "w=new save", "D=1", "c")
        self.assertIn("could not remove", out)
        self.assertEqual(self.progress.read_text(), "new save")
        for _ in range(2):   # (the second start: the one that lost the new save for good)
            self.play()
            self.assertEqual(self.progress.read_text(), "new save", "the next start keeps the save that went through")
        self.assertFalse(self.cut.exists(), "nothing was put aside")
        self.assertFalse(self.kept.exists(), "and the copy left over is gone")

    def test_a_copy_that_cannot_be_deleted_then_a_save_cut_short(self):
        for between_saves in ((), ("D=0",)):
            with self.subTest(between_saves):
                self.progress.write_text("earlier")
                self.play("o=slot_03/progress.sav", "s=0", "w=first new save", "D=1", "c", *between_saves,
                          "o=slot_03/progress.sav", "s=0", "w=sec", "X")
                self.assertEqual(self.progress.read_text(), "sec")
                self.play()
                self.assertEqual(self.progress.read_text(), "first new save", "the last whole save, not the oldest")
                self.assertFalse(self.kept.exists())

    def test_the_power_cut_right_after_a_good_save(self):
        copy = self.kept / "slot_03-progress.sav"
        out = self.play("o=slot_03/progress.sav", "s=0", "w=new save", "P", "c", "Q")
        self.assertNotIn("fs:", out)
        self.assertEqual(copy.read_text(), "", "the copy whose deletion was lost comes back empty")
        self.play()
        self.assertEqual(self.progress.read_text(), "new save")
        self.assertFalse(self.cut.exists(), "nothing was put aside")
        self.assertFalse(self.kept.exists())

    def test_a_failed_save_never_empties_its_copy(self):
        copy = self.kept / "slot_03-progress.sav"
        for name, steps in (("write", ("F=1", "w=new save", "R=1", "c")), ("flush", ("w=new save", "L=1", "R=1", "c")),
                            ("close", ("w=new save", "R=1", "K=1", "c"))):
            with self.subTest(name):
                self.progress.write_text("earlier")
                out = self.play("o=slot_03/progress.sav", "s=0", *steps)
                self.assertIn("the file from before it is kept at", out)
                self.assertEqual(copy.read_text(), "earlier", "not put back, so whole for the next start")
                self.play()
                self.assertEqual(self.progress.read_text(), "earlier")
                self.assertFalse(self.kept.exists())

    def test_a_failed_flush_at_the_close(self):
        out = self.play("o=slot_03/progress.sav", "s=0", "w=new save", "L=1", "c")
        self.assertIn("the file from before it is back", out)
        self.assertEqual(self.progress.read_text(), "earlier")
        self.assertFalse(self.kept.exists())

    def test_a_failed_flush_by_the_game(self):
        (self.save / "slot_03" / "note.sav").write_text("note")
        out = self.play("o0=slot_03/progress.sav", "o1=slot_03/note.sav", "s0=0", "w0=new save", "w1=NOTE", "L=1", "f0", "f1",
                        "L=0", "c0", "c1")
        self.assertIn("flush failed\nflush ok\n", out, "a save's file says so, any other as before")
        self.assertEqual(self.progress.read_text(), "earlier")
        self.assertEqual((self.save / "slot_03" / "note.sav").read_text(), "NOTE")

    def test_a_save_the_game_flushed_is_not_flushed_again(self):
        out = self.play("o=slot_03/progress.sav", "s=0", "w=new save", "f", "L=1", "c")
        self.assertIn("flush ok", out)
        self.assertEqual(self.progress.read_text(), "new save")
        self.assertFalse(self.kept.exists())

    def test_a_file_only_opened_is_not_flushed(self):
        self.assertNotIn("fs:", self.play("L=1", "o=slot_03/progress.sav", "c"))
        self.assertEqual(self.progress.read_text(), "earlier")

    def test_no_room_for_a_copy(self):
        out = self.play("N=1", "o=slot_03/progress.sav", "s=0", "w=new save", "c")
        self.assertIn("written in place without one", out)
        self.assertEqual(self.progress.read_text(), "new save", "the save goes on as before")

    def test_other_files_and_new_ones(self):
        (self.save / "slot_03" / "note.sav").write_text("note")
        (self.save / "slot_03" / "caption.sav").write_text("")
        out = self.play("o0=slot_03/note.sav", "s0=0", "o1=slot_03/caption.sav", "w1=caption", "X")
        self.assertNotIn("fs:", out)
        self.assertFalse(self.kept.exists(), "not one of the save's files, or empty: no copy")

    def test_switched_off(self):
        out = self.play("o=slot_03/progress.sav", "s=0", "F=1", "w=new save", "c", HOS_SAVE_KEPT="0")
        self.assertIn("mounted: 0 look-ups", out)
        self.assertEqual(self.progress.read_text(), "")
        self.assertFalse(self.kept.exists())


if __name__ == "__main__":
    unittest.main()
