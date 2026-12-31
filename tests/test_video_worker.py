"""Run the native movie decoder HLE against a controllable AV1 backend on Linux."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CASES = (
    "async", "full", "eos-picture", "eos-history", "eos-empty", "flush", "stop",
    "finalize", "overlapping-teardown", "fallback", "disabled", "catchup",
    "limit", "limit-default", "limit-zero", "limit-concurrent", "timer", "ffmpeg",
    "eos-full", "stop-full", "acquire-finalize",
    "deferred-checkpoint", "ready-clear-checkpoint", "ready-init-checkpoint",
)
sys.path.insert(0, str(ROOT / "tests"))
from srccut import block

HOS_H = """#pragma once
#include <windows.h>
typedef struct { uint64_t x[32]; } Ctx;
#define HLE(name) void name(Ctx *c)
#define ARG(n) (c->x[n])
#define RET(v) (c->x[0] = (uint64_t)(v))
#define GP(a) ((void *)(uintptr_t)(a))
#define G32(a) (*(uint32_t *)GP(a))
#define G64(a) (*(uint64_t *)GP(a))
#define HOS_WRITTEN(dst, n) ((void)(dst), (void)(n))
void hos_log(const char *fmt, ...);
void *hos_xrealloc(void *ptr, size_t n, const char *why);
void *hos_xcalloc(size_t count, size_t n, const char *why);
void *hos_guest_range(uint64_t guest, uint64_t len);
uint64_t hos_sys_alloc(size_t n, size_t alignment);
int64_t hos_now_ns(void);
void hos_sleep_ns(int64_t ns);
void hos_sleep_thread_cleanup(void);
int hos_vcore_away(void);
void hos_vcore_back(void);
"""


def timer_fixture(source):
    """Keep the real timer path and its TLS state in the native video worker."""
    tls = "\n".join(line for line in source.splitlines() if line.startswith("static _Thread_local ")
                    and "sleep_timer_" in line)
    cleanup = "void hos_sleep_thread_cleanup(void) {"
    # Older sources lack the API, so the baseline leaves the timer open.
    close = block(source, cleanup).replace("hos_sleep_thread_cleanup", "timer_cleanup") if cleanup in source else (
        "static void timer_cleanup(void) {}"
    )
    markers = (
        "static int hos_short_sleep_timer(const char *asked, int threads) {",
        "static int hos_short_sleep_pollers(const char *asked, int threads) {",
        "static void sleep_away(int64_t ns, int guest) {",
        "void hos_sleep_ns(int64_t ns) {",
        "static void sleep_ns(int64_t ns, int guest) {",
    )
    return "\n".join((tls, close, "static volatile LONG short_pollers;",
                      "static void sleep_ns(int64_t ns, int guest);",
                      *(block(source, marker) for marker in markers)))


def event_fixture(source):
    markers = (
        "void hos_system_event_init(uint64_t key, int autoclear) {",
        "void hos_system_event_signal(uint64_t key) {",
        "void hos_system_event_clear(uint64_t key) {",
        "void hos_system_event_set_level_locked(uint64_t key, int signaled) {",
    )
    return "\n".join(block(source, marker) for marker in markers if marker in source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "clang"))
    parser.add_argument("--source", type=Path, default=ROOT / "host/nn_video.c")
    parser.add_argument("--thread-source", type=Path, default=ROOT / "host/hos_thread.c")
    parser.add_argument("--sync-source", type=Path, default=ROOT / "host/nn_os_sync.c")
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--sanitize", choices=("address,undefined", "thread"))
    args = parser.parse_args()
    ffmpeg = subprocess.check_output(
        ["pkg-config", "--cflags", "--libs", "libavcodec", "libswscale", "libavutil"], text=True
    ).split()
    with tempfile.TemporaryDirectory(prefix="video-worker-") as temporary:
        path = Path(temporary)
        (path / "hos.h").write_text(HOS_H, encoding="utf-8")
        shutil.copyfile(args.source, path / "nn_video.c")
        (path / "video_timer.inc").write_text(timer_fixture(args.thread_source.read_text(encoding="utf-8")),
                                               encoding="utf-8")
        (path / "video_sync_events.inc").write_text(event_fixture(args.sync_source.read_text(encoding="utf-8")),
                                                    encoding="utf-8")
        exe = path / "video_worker"
        flags = ["-fsanitize=" + args.sanitize, "-fno-omit-frame-pointer", "-g", "-no-pie"] if args.sanitize else []
        wraps = ("CreateThread", "WaitForSingleObject", "CreateWaitableTimerExW", "CloseHandle",
                 "SleepConditionVariableSRW", "pthread_rwlock_wrlock", "pthread_rwlock_unlock",
                 "avcodec_find_decoder", "avcodec_find_decoder_by_name")
        subprocess.run(
            [args.cc, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-pthread", "-ffunction-sections",
             "-fdata-sections", "-Wl,--gc-sections", "-I", str(path), "-I", str(ROOT / "host/posix"),
             "-I", str(ROOT / "gpu/vk/compat"), *flags,
             *(f"-Wl,--wrap={name}" for name in wraps), str(ROOT / "tests/video_worker_test.c"),
             str(ROOT / "host/posix/win32_posix.c"), *ffmpeg, "-ldl", "-o", str(exe)], check=True, timeout=120
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HOS_VIDEO_", "RX_VK_HEAP_KEEP2"))}
        env["RX_VK_HEAP_KEEP2"] = "0"
        for case in args.case or CASES:
            config = dict(env)
            if case not in ("catchup",):
                config["HOS_VIDEO_NO_CATCHUP"] = "1"
            if case == "disabled":
                config["HOS_VIDEO_WORKER_OFF"] = "1"
            elif case in ("limit", "limit-concurrent", "ready-clear-checkpoint", "ready-init-checkpoint"):
                config["HOS_VIDEO_INPUT_LIMIT"] = "4"
            elif case == "limit-zero":
                config["HOS_VIDEO_INPUT_LIMIT"] = "0"
            subprocess.run([str(exe), case], env=config, check=True, timeout=8)


if __name__ == "__main__":
    main()
