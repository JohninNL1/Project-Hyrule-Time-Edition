"""Exercise terminal diagnostics while the PS5 stderr reader is stalled."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import between, block

ROOT = Path(__file__).resolve().parents[1]

C_STUBS = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Model the SDK pipe with its read end left open and undrained. The shell
   ends the process during LoadExec, so there is no opportunity to drain. */
volatile int hos_klog_quiet;

void capture_stderr(void) {
    int ends[2];
    assert(pipe(ends) == 0);
    assert(dup2(ends[1], STDERR_FILENO) == STDERR_FILENO);
    close(ends[1]);
}

int sceKernelDebugOutText(int channel, const char *line) {
    assert(channel == 0);
    assert(write(STDOUT_FILENO, line, strlen(line)) == (ssize_t)strlen(line));
    return 0;
}

int sceSystemServiceLoadExec(const char *path, const char *const *argv) {
    assert(strcmp(path, "exit") == 0 && argv == NULL);
    const char notice[] = "shell closed title\n";
    assert(write(STDOUT_FILENO, notice, sizeof notice - 1) == sizeof notice - 1);
    _Exit(0);
}

int sceKernelUsleep(unsigned microseconds) {
    (void)microseconds;
    abort();
}
'''

CPP_STUBS = r'''
#include <atomic>
#include <cassert>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string_view>
#include <utility>

extern "C" void capture_stderr(void);
extern "C" volatile int hos_klog_quiet;
extern "C" void hos_ps5_exit(int code);
extern "C" void catchReturnFromMain(int status);
'''

CPP_LOGGER_STUBS = r'''
static void host_log(const char *line) { std::fprintf(stderr, "%s\n", line); }
static const struct { void (*log)(const char *); } host_sink{host_log};
static const auto* host = &host_sink;
enum LogLevel : int { log_error, log_warn, log_info, log_debug, log_trace };
static int64_t steady_ms() { return 1; }
static std::atomic<int64_t> last_log_ms{0};
'''

CPP_MAIN = r'''
int main(int argc, char **argv) {
    assert(argc == 3);
    capture_stderr();
    hos_klog_quiet = std::atoi(argv[2]);
    logf("vk: prepared %d shader programs", 307);
    if (!std::strcmp(argv[1], "missing")) prepared_program_missing(0x1234, "mesh/task");
    if (!std::strcmp(argv[1], "invalid")) prepared_record_invalid(0x5678, "record SHA-256 mismatch");
    if (!std::strcmp(argv[1], "driver")) prepared_driver_missing("driver refused prepared data");
    if (!std::strcmp(argv[1], "admission")) {
        logf("vk: prepared shader package rejected: %s. Rebuild the prepared package on PC; no console conversion is available.",
             "program table source identity mismatch");
        catchReturnFromMain(-7);
    }
    if (!std::strcmp(argv[1], "crt")) catchReturnFromMain(-7);
    hos_ps5_exit(3);
    std::abort();
}
'''


def build(directory):
    win32 = (ROOT / 'host/ps5/win32_ps5.c').read_text()
    platform = (ROOT / 'host/ps5/platform.c').read_text()
    main = (ROOT / 'gpu/vk/vk_main.cpp').read_text()
    shader = (ROOT / 'gpu/vk/vk_shader.cpp').read_text()
    cache = (ROOT / 'gpu/vk/vk_progcache.cpp').read_text()
    draw = (ROOT / 'gpu/vk/vk_draw.cpp').read_text()
    c, obj = directory / 'host.c', directory / 'host.o'
    cpp, exe = directory / 'renderer.cpp', directory / 'terminal_logging'
    c.write_text('\n'.join([
        C_STUBS,
        between(win32, 'int sceKernelDebugOutText(int channel, const char *text);', '/* ---- the guest window'),
        block(win32, 'uintptr_t hos_ps5_exe_base(void) {'),
        block(win32, 'void hos_ps5_exit(int code) {'),
        block(platform, 'void\nsay('),
        block(platform, 'void\ncatchReturnFromMain(int status)'),
    ]))
    cpp.write_text('\n'.join([
        CPP_STUBS,
        between(main, 'extern "C" void hos_ps5_exit(int code);', '#endif'),
        CPP_LOGGER_STUBS,
        between(main, 'static void vlogf(', '\nnamespace {'),
        block(shader, '[[noreturn]] void prepared_program_missing('),
        block(cache, '[[noreturn]] void prepared_record_invalid('),
        'static thread_local std::pair<uint64_t, uint64_t> prepared_active{0x9abc, 0xdef0};',
        block(draw, '[[noreturn]] void prepared_driver_missing('),
        CPP_MAIN,
    ]))
    flags = ['-O2', '-Wall', '-Wextra', '-Werror']
    subprocess.run(['cc', '-std=c11', *flags, '-c', str(c), '-o', str(obj)], check=True)
    subprocess.run(['c++', '-std=c++20', '-D__PROSPERO__', *flags, str(cpp), str(obj), '-o', str(exe)], check=True)
    return exe


def run_case(exe, scenario, quiet):
    result = subprocess.run([exe, scenario, str(quiet)], check=True, text=True, capture_output=True, timeout=5)
    assert result.stderr == '', result.stderr
    lines = result.stdout.splitlines()
    assert lines and lines[-1] == 'shell closed title', (scenario, lines)
    return lines[:-1]


def main():
    rejections = {
        'missing': 'vk: prepared shader package lacks mesh/task program 0000000000001234. '
                   'Rebuild the complete prepared package on PC; runtime shader generation is disabled.',
        'invalid': 'vk: prepared shader record 0000000000005678 is invalid (record SHA-256 mismatch). '
                   'Rebuild the complete prepared package on PC.',
        'driver': 'vk: prepared driver cache rejected program 0000000000009abc variant 000000000000def0: '
                  'driver refused prepared data. Rebuild the complete prepared package on PC.',
    }
    with tempfile.TemporaryDirectory() as directory:
        exe = build(Path(directory))
        for quiet in (0, 1):
            for scenario, rejection in rejections.items():
                lines = run_case(exe, scenario, quiet)
                assert len(lines) == 2 and lines[0] == rejection, (scenario, quiet, lines)
                assert re.fullmatch(r'\[ps5\] exit 1 \(caller eboot\+0x[0-9a-f]+\): asking the shell to close the title', lines[1]), lines
            lines = run_case(exe, 'exit', quiet)
            assert len(lines) == 1 and re.fullmatch(
                r'\[ps5\] exit 3 \(caller eboot\+0x[0-9a-f]+\): asking the shell to close the title', lines[0],
            ), lines
            assert run_case(exe, 'crt', quiet) == [
                '[ps5] main returned status -7: asking the shell to close the title',
            ]
            assert run_case(exe, 'admission', quiet) == [
                'vk: prepared shader package rejected: program table source identity mismatch. '
                'Rebuild the prepared package on PC; no console conversion is available.',
                '[ps5] main returned status -7: asking the shell to close the title',
            ]
    print('PASS: terminal diagnostics reach klog before LoadExec with the stderr reader stalled')


if __name__ == '__main__':
    main()
