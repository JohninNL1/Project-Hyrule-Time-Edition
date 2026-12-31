"""The barriers that leave the GPU's L2 cache alone (gpu/vk/barrier_lean.h, RX_VK_BARRIER_LEAN), tests/barrier_lean_test.cpp:

  - over random recordings, against a model of what RADV flushes for each barrier: never fewer of the colour, depth and shader caches, and L2
    is written back after a copy, towards the host, for a command buffer that begins, and after a library's own commands
  - controls: the header with one piece broken fails
  - the renderer: off unless asked for, every copy and every new command buffer noted, a recording's end keeps the flush

python -I -B tests/test_barrier_lean.py [--cxx clang++] [--headers DIR]
"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
CONTROLS = {
    "copies": ("if (!src || s.memory) return as_is;", "if (!src || !s.cmd) return as_is;"),
    "host": ("if ((dst_stages & VK_PIPELINE_STAGE_2_HOST_BIT) || (dst & (VK_ACCESS_2_HOST_READ_BIT | VK_ACCESS_2_HOST_WRITE_BIT))) return as_is;",
             "(void)dst_stages;"),
    "depth": ("m.dst |= VK_ACCESS_2_DEPTH_STENCIL_ATTACHMENT_READ_BIT;", "m.dst |= VK_ACCESS_2_COLOR_ATTACHMENT_READ_BIT;"),
    "begins": ("if (s.cmd == cmd) s = Since{};", "(void)s, (void)cmd;"),
}


def run(cxx, headers, out, name, text):
    d = out / name
    d.mkdir()
    (d / "barrier_lean.h").write_text(text, encoding="utf-8")
    exe = d / "barrier_lean_test"
    command = [cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-I" + str(d)]
    if headers:
        command.append("-I" + str(headers))
    r = subprocess.run(command + [str(ROOT / "tests" / "barrier_lean_test.cpp"), "-o", str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    p.add_argument("--headers", type=Path)
    args = p.parse_args()
    text = (VK / "barrier_lean.h").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, args.headers, out, "as_is", text)
        assert r.returncode == 0, r.stdout
        for name, (old, new) in CONTROLS.items():
            assert text.count(old) == 1, "anchor must appear once: %r" % old
            assert run(args.cxx, args.headers, out, name, text.replace(old, new)).returncode, "the control %s passed" % name

    work = (VK / "vk_work.h").read_text(encoding="utf-8")
    for call in ("CopyBuffer", "CopyBufferToImage", "CopyImageToBuffer", "CopyImage", "BlitImage", "ResolveImage", "ClearColorImage", "ClearDepthStencilImage",
                 "FillBuffer", "UpdateBuffer", "CopyQueryPoolResults", "WriteBufferMarkerAMD"):
        assert re.search(r"#define vkCmd%s\(\.\.\.\) \(.*::mkwvk::copy_call\(::mkwvk::rec::rx_vkCmd%s, __VA_ARGS__\)\)" % (call, call), work), call
    assert "::mkwvk::begin_call(__VA_ARGS__)" in work
    macros = work[work.index("#define vkCmdPipelineBarrier2"):]
    assert "note_work" not in macros, "note_work is for the commands the macros do not see: it forgets every command buffer"
    texture = (VK / "vk_texture.cpp").read_text(encoding="utf-8")
    assert "if (!e || env_value_off(e)) return false;" in texture[texture.index("bool barrier_lean_on() {"):][:300]
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    ends = re.findall(r'full_barrier\([\w.]+, "barrier \(recording end\)"([^;]*)\);', replay)
    assert ends and all(e == ", true" for e in ends), ends
    print("PASS: lean barriers keep every flush but L2's, and L2's where memory is written beside it")


main()
