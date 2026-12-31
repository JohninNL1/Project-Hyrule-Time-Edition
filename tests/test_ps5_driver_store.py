"""The driver's own store of finished pipelines is off on the PS5 (host/hos_main.c driver_store), and what earlier versions left of it goes.

Everything it would keep is in the prepared package. Measured on the console, the same way into the market, 2026-12-31: with the store,
empty at the start, 10 s lost to 30 new pipelines, the processor idle; without it 0.1 s to 32."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block
ROOT = Path(__file__).resolve().parents[1]
HEAD = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#define MAX_PATH 4096
static int is_dir(const char *p) { struct stat s; return !stat(p, &s) && S_ISDIR(s.st_mode); }
static void CreateDirectoryA(const char *p, void *none) { (void)none; mkdir(p, 0777); }
static void hos_log(const char *f, ...) { (void)f; }
static void delete_tree(const char *p) { char c[MAX_PATH + 16]; snprintf(c, sizeof c, "rm -r '%s'", p); if (system(c)) abort(); }
'''
def main():
    text = (ROOT / 'host/hos_main.c').read_text()
    source = HEAD + 'static void ' + block(text, 'driver_store(const char *folder)') + '\nint main(int argc, char **argv) { (void)argc; driver_store(argv[1]); puts(getenv("MESA_SHADER_CACHE_DISABLE")); return 0; }\n'
    with tempfile.TemporaryDirectory() as d:
        c, exe, store = Path(d) / 't.c', Path(d) / 't', Path(d) / 'store'
        c.write_text(source)
        subprocess.run([shutil.which('clang') or shutil.which('gcc'), '-std=gnu11', '-Wall', '-Werror', str(c), '-o', str(exe)], check=True)
        def start(asked=None):
            env = {k: v for k, v in os.environ.items() if k != 'MESA_SHADER_CACHE_DISABLE'}
            if asked: env['MESA_SHADER_CACHE_DISABLE'] = asked
            return subprocess.run([str(exe), str(store)], check=True, timeout=20, env=env, stdout=subprocess.PIPE, text=True).stdout.strip()
        part = store / 'mesa_shader_cache_db/part0'
        assert start() == 'true' and not store.exists()                          # none yet, and none is made
        part.mkdir(parents=True); (part / 'mesa_cache.db').write_bytes(b'x' * 1000)
        assert start() == 'true' and not store.exists()                          # an earlier version's: its room is the saves' again
        assert start('false') == 'false' and store.is_dir()                      # asked for in hyrule_env.txt: on, and kept
        part.mkdir(parents=True); assert start('false') == 'false' and part.is_dir()
        assert start('0') == '0' and part.is_dir()
        assert start('1') == '1' and not store.exists()
    at = text.index('driver_store(radv_cache)'); assert at < text.index('setenv("MESA_SHADER_CACHE_DIR", radv_cache', at)
    print("PASS: the driver's store is off on the PS5, an earlier one is cleared, and hyrule_env.txt can have it back")
if __name__ == '__main__':
    main()
