"""gpu/vk/play_submits.h against a plain list of the submissions made in and out of the menu.

python -I -B tests/test_play_submits.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r'''
#include "play_submits.h"
#include <cstdio>
#include <random>
#include <vector>
int main() {
    std::mt19937 rng(7);
    for (int run = 0; run < 200; run++) {
        PlaySubmits p;
        std::vector<char> menu(1, 0);
        uint64_t value = 0;
        bool in = run & 1;
        if (p.since(0) != 0) return 1;
        while (menu.size() < 600) {
            if (rng() % 20 == 0) in = !in;
            const uint64_t step = rng() % 9 == 0 ? 3 : 1;   // (values may skip; the skipped ones count as made, out of the menu
            for (uint64_t k = 0; k < step; k++) menu.push_back(0);   //  between two visits, in it within one)
            const uint64_t was = value;
            value += step;
            if (in) for (uint64_t v = was + 1; v <= value; v++) menu[v] = v == value || menu[was];
            p.note(value, in);
            if (rng() % 7 == 0) p.note(value - 1, true);   // (one resumed late: left out)
        }
        for (uint64_t last = 0; last <= value + 2; last++) {
            uint64_t n = 0;
            for (uint64_t v = last + 1; v <= value; v++) n += !menu[v];
            if (p.since(last) != n) { printf("run %d last %llu: %llu, not %llu\n", run, (unsigned long long)last,
                                             (unsigned long long)p.since(last), (unsigned long long)n); return 2; }
        }
    }
    PlaySubmits many;   // (more visits than are kept: never more than the plain count, and no wrap below zero)
    uint64_t v = 0;
    for (int i = 0; i < 2000; i++) many.note(++v, true), many.note(++v, false);
    if (many.since(0) > v || many.since(v - 10) != 5) return 3;
    puts("PASS: submissions outside the menu");
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "t.cpp").write_text(SOURCE, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), str(t / "t.cpp"), "-o",
                        str(t / "t")], check=True)
        subprocess.run([str(t / "t")], check=True, timeout=60)


if __name__ == "__main__":
    main()
