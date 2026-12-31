"""The depth biases of what flickers with the upscalers' camera jitter on (gpu/vk/jitter_bias.h), and that the renderer's fast path asks for them
(a draw whose packed state is the last one's would keep the last one's bias). No game, GPU or SDK required.

python -I -B tests/test_jitter_bias.py [--cxx g++]
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    source = (ROOT / "gpu" / "vk" / "vk_draw.cpp").read_text(encoding="utf-8")
    body = source[source.index("\nvoid dynamic_state("):]
    asked, fast = body.index("tie_bias_wanted(s, at, p)"), body.index("dyn_same(")
    assert asked < fast and body.index("sun_bias_slope(s, at, p)") < fast, "asked for after the fast path"
    test = body[body.index("if (!dump_on() && cb.dyn_valid"):fast]
    assert "cb.dyn_fast.tie == tie" in test and "cb.dyn_fast.sun == sun" in test, "the fast path does not compare them"
    assert "cb.dyn_fast.tie = tie, cb.dyn_fast.sun = sun" in body, "the fast path does not keep them"
    with tempfile.TemporaryDirectory(prefix="jitter-bias-") as tmp:
        exe = Path(tmp) / "jitter-bias"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(ROOT / "tests" / "test_jitter_bias.cpp"), "-o", str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
