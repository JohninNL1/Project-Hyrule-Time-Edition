"""HOS_LOG_FILE on the PS5: every line of the log goes on to where it went, and into that file too, by a thread of its own (host/ps5/platform.c)."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block
ROOT = Path(__file__).resolve().parents[1]
BEFORE = r'''
/* The console refuses a title's dup2, so its standard error is already a stream of its own on a pipe (PS5_PayloadSDK platform/src/klog.c) */
__attribute__((unused)) static int refused(int a, int b) { (void)a; (void)b; errno = EPERM; return -1; }
#define dup2 refused
'''
MAIN = r'''
int main(int argc, char **argv) {
    (void)argc;
    stderr = fdopen(open(argv[2], O_WRONLY | O_CREAT | O_TRUNC, 0666), "w");
    setvbuf(stderr, NULL, _IOLBF, 0);
    if (argv[1][0]) setenv("HOS_LOG_FILE", argv[1], 1);
    platform_log_file();
    for (int i = 0; i < 20000; i++) say("line %d", i);
    say("the last");
    usleep(300000);
    return 0;
}
'''
def main():
    text = (ROOT / 'host/ps5/platform.c').read_text()
    head = ''.join('#include <%s.h>\n' % h for h in ('errno', 'fcntl', 'pthread', 'stdbool', 'stdarg', 'stdio', 'stdlib', 'string', 'unistd')) + 'void say(const char *format, ...);\n'
    source = head + BEFORE + 'static int log_file_ends[3];\nstatic void *\n' + block(text, 'log_file_main(void *') + '\nvoid\n' + block(text, 'platform_log_file(void)') + '\nvoid\n' + block(text, 'say(const char *format, ...)') + MAIN
    with tempfile.TemporaryDirectory() as d:
        c, exe, log = Path(d) / 't.c', Path(d) / 't', Path(d) / 'log.txt'
        c.write_text(source)
        subprocess.run([shutil.which('clang') or shutil.which('gcc'), '-std=gnu11', '-Wall', '-Werror', str(c), '-o', str(exe), '-lpthread'], check=True)
        want = [b'line %d' % i for i in range(20000)] + [b'the last']
        console = Path(d) / 'console.txt'
        subprocess.run([str(exe), str(log), str(console)], check=True, timeout=60)
        mine = lambda f: [l for l in f.read_bytes().splitlines() if not l.startswith(b'log:')]
        assert mine(console) == want and mine(log) == want, (console.stat().st_size, log.stat().st_size)
        # not asked for, or a place that cannot be written: the log as it was
        for path in ('', d + '/none/log.txt'):
            subprocess.run([str(exe), path, str(console)], check=True, timeout=60)
            assert console.read_bytes().splitlines()[-len(want):] == want, path
        # a console that takes nothing more (a pipe nobody reads): the game goes on and the file has every line
        fifo = Path(d) / 'full'; os.mkfifo(fifo); keep = os.open(fifo, os.O_RDWR)
        subprocess.run([str(exe), str(log), str(fifo)], check=True, timeout=20)
        os.close(keep); got = log.read_bytes().splitlines()
        assert [l for l in got if not l.startswith(b'log:')] == want and any(b'took no more' in l for l in got), len(got)
    text = (ROOT / 'host/hos_main.c').read_text(); at = text.index('platform_log_file();')
    assert text.rindex('load_hyrule_env();', 0, at) < at < text.index('hos_klog_apply();', at)   # (the setting is known, and before the first long lines)
    print('PASS: the log goes into a file of its own as well when a test asks for it')
if __name__ == '__main__':
    main()
