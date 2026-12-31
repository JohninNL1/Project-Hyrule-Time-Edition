"""Compiles every shader of the renderer itself for the base PS5's graphics chip (gfx1013), with AMD's own offline compiler.

    docker run ... -v <this repository>:/proj:ro johninnl/amdllpc:latest python3 -I /proj/ps5/container/check-shaders.py

The first shader step of a build (builder/): in a few seconds it says whether this copy of the source holds whole, correct shaders for that
chip. The title itself does not use what comes out: the console's driver takes only programs of its own compiler (Mesa's RADV, built in
ps5/container/deps.sh), and the game's shaders are compiled with that one (ps5/prepare_cache.py).
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("gpu/vk/shaders", "gpu/vk/host_shaders")
SPIRV = 0x07230203
CHIP = "10.1.3"


def modules(root=ROOT):
    """(header, array, words) of every SPIR-V module in the renderer's headers"""
    for folder in FOLDERS:
        for header in sorted((Path(root) / folder).glob("*_spv.h")):
            for array in re.finditer(r"(\w+)\s*\[\s*\w*\s*\]\s*=\s*\{([^}]*)\}", header.read_text(encoding="utf-8")):
                words = [int(w, 0) for w in re.findall(r"0x[0-9a-fA-F]+|\b\d+\b", array[2])]
                if words and words[0] == SPIRV:
                    yield header.name, array[1], words


def main():
    found = list(modules())
    if not found:
        print("no shaders found in the source")
        return 1
    with tempfile.TemporaryDirectory() as folder:
        def compile_one(i):
            source, out = os.path.join(folder, f"{i}.spv"), os.path.join(folder, f"{i}.elf")
            Path(source).write_bytes(struct.pack("<%dI" % len(found[i][2]), *found[i][2]))
            r = subprocess.run(["amdllpc", "--gfxip=" + CHIP, "-o", out, source], capture_output=True, text=True, errors="replace")
            good = r.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0
            return None if good else (r.stdout + r.stderr).strip()[-300:] or f"exit {r.returncode}"
        with ThreadPoolExecutor(max(1, min(8, os.cpu_count() or 1))) as pool:
            results = list(pool.map(compile_one, range(len(found))))
    for (header, name, _), error in zip(found, results):
        if error is not None:
            print(f"{header} {name}: {error}")
    good = results.count(None)
    print(f"{good} of {len(found)} shaders of the renderer compile for the PS5's graphics chip")
    return 0 if good == len(found) else 1


if __name__ == "__main__":
    sys.exit(main())
