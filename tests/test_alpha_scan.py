"""Whether a big ASTC texture holds alpha, read by the renderer's workers together (gpu/vk/alpha_scan.h): the answer of the single read,
with vk_texture.cpp's own functions, and four planted faults that must be noticed.

python -I -B tests/test_alpha_scan.py [--cxx c++]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block, between

PLANTED = (
    ("the end of a part left out", "std::min(w.count, (i + 1) * kPart)", "std::min(w.count, (i + 1) * kPart - 1)"),
    ("the last part left out", "w->parts = (w->count + kPart - 1) / kPart", "w->parts = w->count / kPart"),
    ("no valid block taken for no alpha", "w->valid.load(std::memory_order_relaxed) ? 0 : -1", "true ? 0 : -1"),
    ("the workers' parts not waited for", "w->finished.load(std::memory_order_acquire) < w->parts; i++", "false; i++"),
)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    texture = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    header = (ROOT / "gpu/vk/alpha_scan.h").read_text(encoding="utf-8")
    cut = between(texture, "uint32_t ise_bits(", "/// -1 reserved / error / empty") + block(texture, "int astc_block_alpha(") + "\n" + block(texture, "int astc_storage_alpha(") + "\n"
    test = (ROOT / "tests/test_alpha_scan.cpp").read_text(encoding="utf-8").replace("//CUT//", cut)
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)

        def run(text):
            (t / "alpha_scan.h").write_text(text, encoding="utf-8")
            (t / "t.cpp").write_text(test, encoding="utf-8")
            subprocess.run([a.cxx, "-std=c++20", "-O2", "-I" + str(t), str(t / "t.cpp"), "-o", str(t / "t"), "-lpthread"], check=True)
            return subprocess.run([str(t / "t")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)

        r = run(header)
        if r.returncode:
            sys.exit("FAIL: " + r.stdout)
        said = r.stdout.strip()
        for name, old, new in PLANTED:
            assert header.count(old) == 1, old
            r = run(header.replace(old, new))
            if not r.returncode:
                sys.exit(f"FAIL: planted and not noticed: {name}")
            print(f"planted: {name}: noticed: {r.stdout.strip()[:150]}")
        print(said)


if __name__ == "__main__":
    main()
