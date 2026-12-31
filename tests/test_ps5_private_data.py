"""The PS5 title writes in the folder the console gives it (/download0) and never in its own (/app0, read-only in a package): the
real choice of the data folder, the real copy of earlier saves and the real write guard, on two folders of this PC."""
from pathlib import Path
import json
import os
import re
import subprocess
import tempfile
ROOT = Path(__file__).resolve().parents[1]
WRAPS = re.search(r'"(open openat creat [^"]*)"', (ROOT / 'ps5/tools/link.py').read_text()).group(1).split()
FIXTURE = r"""
#include <windows.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
const char *hos_ps5_data_dir(void);
void hos_ps5_import_saves(void);
void hos_log(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); puts(""); }
void hos_ps5_klog_now(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); puts(""); }
#define REFUSED(call) do { errno = 0; if (call) { printf("NOT REFUSED: %s\n", #call); return 1; } } while (0)
int main(int argc, char **argv) {
    const char *data = hos_ps5_data_dir();
    hos_ps5_import_saves();
    printf("DATA %s\n", data);
    if (argc < 2) return 0;
    /* (the settings are saved as the menu does it: a part, then its rename) */
    char part[4096], file[4096], own[4096], at[4096];
    snprintf(part, sizeof part, "%s/user/settings.tmp", data), snprintf(file, sizeof file, "%s/user/settings.ini", data);
    snprintf(own, sizeof own, "%s/eboot.bin", argv[1]), snprintf(at, sizeof at, "%s/made-here", argv[1]);
    FILE *f = fopen(part, "w"); assert(f); fputs("picture_mode=1\n", f); assert(!fclose(f)); assert(!rename(part, file));
    f = fopen(file, "r"); assert(f); fclose(f);
    f = fopen(own, "rb"); assert(f); fclose(f);   /* (reading its own files stays as it was) */
    REFUSED(fopen(at, "w")); REFUSED(fopen(own, "r+b")); REFUSED(open(at, O_CREAT | O_WRONLY, 0666) >= 0);
    REFUSED(open(own, O_WRONLY | O_TRUNC) >= 0); REFUSED(!mkdir(at, 0777)); REFUSED(!chmod(own, 0777));
    REFUSED(!rename(own, at)); REFUSED(!rename(file, at)); REFUSED(!rename(own, part)); REFUSED(!unlink(own)); REFUSED(!remove(own));
    snprintf(at, sizeof at, "%s/empty", argv[1]); REFUSED(!rmdir(at)); REFUSED(RemoveDirectoryA(at));
    REFUSED(DeleteFileA(own)); REFUSED(MoveFileExA(file, own, MOVEFILE_REPLACE_EXISTING)); REFUSED(CopyFileA(file, own, FALSE));
    snprintf(at, sizeof at, "%s/user/../../title/eboot.bin", data); REFUSED(!unlink(at)); REFUSED(fopen(at, "w"));
    assert(!chdir(argv[1])); REFUSED(!unlink("eboot.bin")); REFUSED(fopen("made-here", "w"));
    puts("GUARDED");
    return 0;
}
"""


def tree(folder):
    """Everything about a folder that a write could change"""
    out = {}
    for p in [folder, *sorted(folder.rglob('*'))]:
        s = p.lstat()
        out[str(p.relative_to(folder))] = (s.st_mode, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, p.read_bytes() if p.is_file() else None)
    return out


def main():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td).resolve()
        title, private = d / 'title', d / 'download0'
        exe = d / 't'
        (d / 't.c').write_text(FIXTURE)
        roots = [f'-DHOS_PS5_PRIVATE_ROOT="{private}"', f'-DHOS_PS5_TITLE_ROOT="{title}"']
        objects = []
        for source in ('t.c', 'host/ps5/data_dir.c', 'host/ps5/import_saves.c', 'host/ps5/file_permissions.c', 'host/posix/win32_posix.c'):
            objects.append(str(d / (Path(source).stem + '.o')))
            subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-w', '-ffunction-sections', '-fdata-sections', *roots, '-I', str(ROOT),
                            '-I', str(ROOT / 'host/posix'), '-I', str(ROOT / 'host'), '-c', str(d / source if source == 't.c' else ROOT / source), '-o', objects[-1]], check=True)
        subprocess.run([os.environ.get('CC', 'cc'), *objects, *[f'-Wl,--wrap={w}' for w in WRAPS], '-Wl,--gc-sections', '-pthread', '-ldl', '-lm', '-o', str(exe)], check=True)

        def run(*args, **env):
            r = subprocess.run([str(exe), *map(str, args)], env=dict(os.environ, **env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            assert r.returncode == 0, r.stdout
            return r.stdout

        files = {'eboot.bin': 'program', 'hyrule_options.ini': 'picture_mode=3\n', 'language.txt': 'nl-NL\n', 'user/save/0001/0/slot': 'forty hearts',
                 'user/hyrule_options-ps5.ini': 'picture_mode=0\n', 'user/cache/0/big': 'made again', 'user/mouse_sens.txt': '1.0\n'}
        for name, text in files.items():
            (title / name).parent.mkdir(parents=True, exist_ok=True)
            (title / name).write_text(text)
        (title / 'empty').mkdir()
        before = tree(title)

        # no private folder (a console without it): said on the screen, and still nothing in the title's own
        if not os.path.exists('/data/hyrule') and os.getuid() != 0:
            said = run()
            assert 'cannot save' in said and f'DATA {private}\n' in said, said
        assert tree(title) == before

        # the first start: the earlier saves, settings and language come along; the title's own folder is as it was
        private.mkdir()
        said = run(title)
        assert f'DATA {private}\n' in said and 'GUARDED' in said and '3 files copied' in said, said
        for name in ('user/save/0001/0/slot', 'user/hyrule_options-ps5.ini', 'user/mouse_sens.txt', 'language.txt'):
            assert (private / name).read_text() == files[name], name
        assert not (private / 'user/cache').exists() and not (private / 'user.new').exists()
        assert (private / 'user/settings.ini').read_text() == 'picture_mode=1\n'
        assert tree(title) == before, 'the title\'s own folder was changed'

        # the next start: what was played since stays
        (private / 'user/save/0001/0/slot').write_text('fifty hearts')
        assert 'copied' not in run()
        assert (private / 'user/save/0001/0/slot').read_text() == 'fifty hearts'

        # a copy that stopped halfway is made whole at the next start
        (private / 'user').rename(private / 'user.new')
        (private / 'user.new/save/0001/0/slot').write_text('half')
        run()
        assert (private / 'user/save/0001/0/slot').read_text() == files['user/save/0001/0/slot'] and not (private / 'user.new').exists()

        # an install from before the new name: its settings are kept under the new one, what the game makes again goes (the swap
        # file alone was up to half of the folder), and nothing else is touched
        user, cache = private / 'user', private / 'cache'
        for p in user.glob('hyrule_options*'): p.unlink()
        cache.mkdir(exist_ok=True)
        (user / 'longshot_options.ini').write_text('picture_mode=4\n')
        (user / 'longshot_options-ps5.ini').write_text('picture_mode=2\n')
        for name in ('longshot_swap.bin', 'longshot_vk_pipelines.bin', 'driver.db', 'hyrule_swap.bin'): (cache / name).write_text(name)
        run()
        assert (user / 'hyrule_options.ini').read_text() == 'picture_mode=4\n'
        assert (user / 'hyrule_options-ps5.ini').read_text() == 'picture_mode=2\n'
        assert not list(user.glob('longshot*')) and sorted(p.name for p in cache.iterdir()) == ['driver.db', 'hyrule_swap.bin']
        assert (user / 'save/0001/0/slot').read_text() == files['user/save/0001/0/slot']
        # (settings already saved under the new name stay)
        (user / 'longshot_options.ini').write_text('picture_mode=0\n')
        run()
        assert (user / 'hyrule_options.ini').read_text() == 'picture_mode=4\n'

        # the title's own folder cannot be asked for either
        assert f'DATA {private}\n' in run(HOS_PS5_DATA=str(title))
        assert tree(title) == before, 'the title\'s own folder was changed'

    # the folder's size holds the swap file, the driver's cache and the room for the saves; both linkers have the same guard
    size = json.loads((ROOT / 'ps5/sce_sys/param.json').read_text())['downloadDataSize']
    store = (ROOT / 'host/ps5/win32_ps5.c').read_text()
    swap, room = (int(re.search(rf'env_mb\("{n}", (\d+)\)', store).group(1)) for n in ('HOS_PS5_SWAP_MB', 'HOS_PS5_SAVE_ROOM_MB'))
    driver = int(re.search(r'"MESA_SHADER_CACHE_MAX_SIZE", "(\d+)M"', (ROOT / 'host/hos_main.c').read_text()).group(1))
    assert swap + room + driver <= size - 1024, (swap, room, driver, size)
    assert re.search(r'for name in (open openat creat [^;]*); do', (ROOT / 'ps5/tools/link.sh').read_text()).group(1).split() == WRAPS
    host = (ROOT / 'host/hos_main.c').read_text()
    load = host[host.index('static void load_hyrule_env(void) {'):]
    assert load.index('load_hyrule_env_file();') < load.index('hos_ps5_import_saves();') < load.index('hos_ps5_picture_mode();')
    print("PASS: saves, settings and caches in the console's folder for this title; its own folder is never changed")


if __name__ == '__main__':
    main()
