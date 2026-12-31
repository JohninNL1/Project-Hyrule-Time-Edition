"""gpu/vk/guest_pool_table.h (the game's pools, which may overlap) against a look at every pool.

python -I -B tests/test_guest_pool_table.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as t:
        exe = str(Path(t) / "t")
        subprocess.run([a.cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"),
                        str(ROOT / "tests/guest_pool_table_test.cpp"), "-o", exe], check=True)
        subprocess.run([exe], check=True, timeout=120)


if __name__ == "__main__":
    main()
