"""The actors' motion on the CPU (gpu/vk/dlss_actor.h): the slots of a skinned vertex that are weights, and that the shader reads the same ones.
No game, GPU or SDK required.

python -I -B tests/test_dlss_actor.py [--cxx g++]
"""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    shader = (ROOT / "gpu" / "vk" / "shaders" / "dlss_actor.vert").read_text(encoding="utf-8")
    assert re.search(r"for \(uint k = 0u; k < n && taken < limit; k\+\+, taken\+\+\)", shader), "the shader does not stop at the count"
    assert "const uint limit = ((pc.formats >> 16) & 15u) != 0u ? (pc.formats >> 16) & 15u : 8u;" in shader
    with tempfile.TemporaryDirectory(prefix="dlss-actor-") as tmp:
        exe = Path(tmp) / "dlss-actor"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(ROOT / "tests" / "test_dlss_actor.cpp"), "-o", str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
