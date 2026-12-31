"""The mesh fallback's draws in batches (gpu/vk/vk_draw.cpp, after Longshot Oberon's FBATCH1-4): the records' buffer dealt out (gpu/vk/fallback_pack.h
with a model of shaders/meshfb_pack.comp), that the shader has the header's numbers, and that every op the replay takes for plain state is one a
waiting batch lets pass (replay() does not ask for those). No game, GPU or SDK required.

python -I -B tests/test_fallback_pack.py [--cxx g++]
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    header = (VK / "fallback_pack.h").read_text(encoding="utf-8")
    shader = (VK / "shaders" / "meshfb_pack.comp").read_text(encoding="utf-8")
    spirv = (VK / "eden/shader_recompiler/backend/spirv/emit_spirv.h").read_text(encoding="utf-8")

    def number(text, name):
        return int(re.search(r"\b%s = (\d+)u?\b" % name, text).group(1))

    for ours, theirs in (("kMost", "kMost"), ("kSlot", "kSlot"), ("kTaskDispatch", "kTask"), ("kIndirect", "kIndirect"), ("kTasks", "kTasks"),
                         ("kToldWords", "kTold"), ("kAgain", "kAgain"), ("kCut", "kCut")):
        assert number(header, ours) == number(shader, theirs), ours
    assert number(shader, "kCapacity") == number(spirv, "MESH_FALLBACK_CAPACITY")
    assert number(header, "kDispatch") == number(spirv, "MESH_FALLBACK_DISPATCH_WORD")

    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    passes = block(replay, "bool fallback_batch_goes_on(")
    passes = set(re.findall(r"case (NOP_\w+):", passes[:passes.index("return true;\n    case NOP_DRAW_MESH")]))
    state = set(re.findall(r"1ull << (NOP_\w+)", replay[replay.index("constexpr uint64_t kStateOps"):].split(";")[0]))
    assert state and state <= passes, state - passes
    for op in ("NOP_BARRIER", "NOP_CLEAR_COLOR", "NOP_SET_RT", "NOP_COPY_B2B", "NOP_END"):
        assert op in replay and op not in passes, op

    with tempfile.TemporaryDirectory(prefix="fallback-pack-") as tmp:
        exe = Path(tmp) / "fallback-pack"
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", str(ROOT / "tests" / "test_fallback_pack.cpp"), "-o", str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
