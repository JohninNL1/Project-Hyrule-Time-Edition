"""Reads of GPU results beside RX_VK_TURBO=1's render thread, and a light table's count off a binding's alignment (tests/turbo_reads_test.cpp):

  - gpu/vk/readback_early.h: the early reads and the late pages left to their reads are on with that render thread, off with any other, and
    a switch of their own still decides
  - vk_draw.cpp's handle_table_live_count, cut out: the same count wherever the table lies (Longshot Oberon's HANDLE_ALIGN)
  - controls: each rule broken fails

python -I -B tests/test_turbo_reads.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
CONTROLS = {
    "any_render_thread": ("readback_early.h", "if (f.render_thread && !f.turbo)", "if (false)"),
    "never_with_one": ("readback_early.h", "if (f.render_thread && !f.turbo)", "if (f.render_thread)"),
    "pages_not_left": ("readback_early.h", "return early || turbo;", "return early || (turbo && false);"),
    "rest_kept": ("light_table_cut.h", "rel0 = off0 - rest, rel1 = off1 - rest;", "rel0 = off0, rel1 = off1;"),
}


def run(cxx, out, name, texts):
    d = out / name
    d.mkdir()
    for n, text in texts.items():
        (d / n).write_text(text, encoding="utf-8")
    exe = d / "turbo_reads_test"
    r = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(d), "-I" + str(VK), str(ROOT / "tests" / "turbo_reads_test.cpp"),
                        "-o", str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    args = p.parse_args()
    draw = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
    cut = draw[draw.index("uint32_t handle_table_live(uint32_t count,"):]
    cut = cut[:cut.index("\n}\n", cut.index("uint32_t handle_table_live_count(")) + 3]
    texts = {"readback_early.h": (VK / "readback_early.h").read_text(encoding="utf-8"), "light_table_cut.h": cut}
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, out, "as_is", texts)
        assert r.returncode == 0, r.stdout
        for name, (n, old, new) in CONTROLS.items():
            assert texts[n].count(old) == 1, "anchor must appear once: %r" % old
            assert run(args.cxx, out, name, {**texts, n: texts[n].replace(old, new)}).returncode, "the control %s passed" % name
        print(r.stdout.strip())
    memory = (VK / "vk_memory.cpp").read_text(encoding="utf-8")
    assert "f.turbo = turbo::on();" in memory, "readback_early_on() asks the switch"


if __name__ == "__main__":
    main()
