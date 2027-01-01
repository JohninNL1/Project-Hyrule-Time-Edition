"""The dynamic resolution (gpu/vk/drs.h, RX_VK_DRS), tests/drs_test.cpp:

  - against a GPU whose time goes with the pixels: it goes down as far as needed and no further, stays, comes back up, leaves a frame rate the
    CPU holds alone, and does not seesaw on the edge
  - controls: the rules with one piece broken fail
  - the renderer: off unless asked for, and the menu's row is never exceeded

python -I -B tests/test_drs.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
CONTROLS = {
    "cpu_bound": ("const bool bound = !s.apart || s.gpu_ms * s.fps >= 1000.0f * kGpuBusy;", "const bool bound = true;"),
    "seesaw": ("cooldown = std::min(kMostCooldown, kCooldown << bounces);", "cooldown = 0;"),
    "menus": ("if (s.draws < kMinDraws || s.gpu_ms <= 0.01f) {", "if (s.gpu_ms <= 0.01f) {"),
    "below": ("if (now > s.floor && (severe", "if ((severe"),
}


def run(cxx, out, name, text):
    d = out / name
    d.mkdir()
    (d / "drs.h").write_text(text, encoding="utf-8")
    exe = d / "drs_test"
    r = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(d), str(ROOT / "tests" / "drs_test.cpp"), "-o", str(exe)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    args = p.parse_args()
    text = (VK / "drs.h").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, out, "as_is", text)
        assert r.returncode == 0, r.stdout
        for name, (old, new) in CONTROLS.items():
            assert text.count(old) == 1, "anchor must appear once: %r" % old
            assert run(args.cxx, out, name, text.replace(old, new)).returncode, "the control %s passed" % name
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    part = replay[replay.index("void drs_present() {"):]
    assert "if (!e || env_value_off(e)) return 0;" in part[:300]
    assert part.index("if (!mode) return;") < part.index("current.store(size,")
    menu = (VK / "vk_menu.cpp").read_text(encoding="utf-8")
    assert "smaller > 0 ? std::min(twelfths(s), smaller) : twelfths(s)" in menu
    print("PASS: the dynamic resolution's rules")


main()
