"""The recorder thread's packets (gpu/vk/vk_recorder.h) against a fake Vulkan, tests/recorder_fast_test.cpp built with the real
vk_work.h, vk_recorder.h and vk_loader.h:

  - every plain-data packet (RX_VK_RECORDER_FAST), the closures they replace, and the two mixed, make the calls a direct run makes, with
    the caller's arrays overwritten as soon as each call is back; descriptors pushed as arrays, pushed through a template, and a set
    updated through a template and bound
  - the ring's end: exact reservations, the marker, a packet too large for a slot
  - the read position published in batches reaches the end before a wait returns
  - 12,500 random commands through a 16 KB ring, and through a short lap of a larger one (RX_VK_RECORDER_LAP_KB)
  - destroys: rec::Retired and rec::DeadPast skip the wait for the recorder only when they may
  - controls: the header with one piece broken fails

After Longshot #2968's test_vk_recorder_fast.py.

python -I -B tests/test_recorder_fast.py [--cxx clang++]
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
HEADERS = ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"


def broken(text, old, new):
    if text.count(old) != 1:
        raise SystemExit("anchor must appear once in vk_recorder.h: %r" % old)
    return text.replace(old, new)


def build(cxx, headers, out, recorder, name):
    d = out / name
    d.mkdir()
    for h in ("vk_work.h", "gpu_wait_stats.h", "barrier_lean.h"):
        shutil.copyfile(VK / h, d / h)
    # (vk_loader.h without windows.h: the same declarations on any system)
    loader = (VK / "vk_loader.h").read_text(encoding="utf-8")
    (d / "vk_loader.h").write_text(broken(loader, "#define WIN32_LEAN_AND_MEAN\n#define NOMINMAX\n#include <windows.h>\n", ""),
                                   encoding="utf-8")
    (d / "vk_recorder.h").write_text(recorder, encoding="utf-8")
    exe = d / "recorder_fast_test"
    cmd = [cxx, "-std=c++20", "-include", str(VK / "compat" / "hyrule_env.h"), "-O2", "-Wall", "-Wextra", "-Werror",
           "-Wno-unused-function", "-Wno-missing-field-initializers", "-DVK_NO_PROTOTYPES", "-I" + str(d), "-I" + str(headers),
           str(ROOT / "tests" / "recorder_fast_test.cpp"), "-o", str(exe), "-pthread"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return exe


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    p.add_argument("--headers", default=str(HEADERS))
    args = p.parse_args()
    rec = (VK / "vk_recorder.h").read_text(encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RX_VK_RECORDER", "RX_VK_DEAD_PAST"))}

    def run(exe, extra=(), arg="all", timeout=100):
        return subprocess.run([str(exe), arg], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout,
                              env=dict(env, **dict(extra)))

    with tempfile.TemporaryDirectory(prefix="recorder-fast-") as tmp:
        out = Path(tmp)
        exe = build(args.cxx, args.headers, out, rec, "real")
        for extra in ({}, {"RX_VK_DEAD_PAST": "0"}):
            r = run(exe, extra)
            print(r.stdout.rstrip())
            if r.returncode or "ALL FAST PASS" not in r.stdout:
                raise SystemExit("FAIL: the real header %s (exit %s)" % (extra, r.returncode))
        r = run(exe, {"RX_VK_RECORDER": "thread", "RX_VK_RECORDER_FAST": "0"}, "env_off")
        if r.returncode or "PASS env_off" not in r.stdout:
            raise SystemExit("FAIL: RX_VK_RECORDER_FAST=0\n" + r.stdout)
        controls = (
            ("no R flush before idle", "            if (r != r_pub) R.store(r, std::memory_order_release), r_pub = r;\n", ""),
            ("a draw's arguments swapped", "::vkx::vkCmdDrawIndexed(a->cb, a->a, a->b, a->c, a->d, a->e);",
             "::vkx::vkCmdDrawIndexed(a->cb, a->a, a->b, a->c, (int32_t)a->e, (uint32_t)a->d);"),
            ("an array not copied", "    if (bytes) std::memcpy(static_cast<void*>(h + 1), data, bytes);", "    (void)data;"),
            ("a lap without its marker", "        if (cap - off >= sizeof(Packet)) {", "        if (off > cap) {"),
            ("Retired without its mark", "g && g->idle_at(mark);", "g && (mark || true);"),
            ("a slot's begin that is not published", "    g->w += need;\n    g->flush();\n    return true;", "    return true;"),
            ("a slot's begin taken whatever the switch says", "if (!g_slot_begin.load(std::memory_order_relaxed) || !parts_wanted()", "if (!parts_wanted()"),
            ("a buffer waited for under DeadPast", "k == B_vkDestroyBuffer || k == B_vkDestroyBufferView ||", "k == B_vkDestroyBufferView ||"),
        )
        for i, (what, old, new) in enumerate(controls):
            r = run(build(args.cxx, args.headers, out, broken(rec, old, new), "broken%d" % i))
            if not r.returncode:
                raise SystemExit("FAIL: the control passed: " + what)
            print("PASS control (%s): exit %s" % (what, r.returncode))
    print("PASS: test_recorder_fast")


if __name__ == "__main__":
    main()
