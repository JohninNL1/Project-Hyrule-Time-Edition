#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""(hyrule) The start list: the shader programs the recorded tours of the whole game met first, for the console to load ahead of
their first draws (gpu/vk/play_ahead.h, vk_programs.cpp programs_play_ahead).

    python -I nx2/start_list.py <package>/prepared [--most 6000]          writes hyrule_start_list.bin there

Read on the PC, from assets/pipeline_states: tour.bin.xz (one route through the game) and the tour of every map, actor and cutscene. Their
records name a program by its stages' code; known_states.bin of the prepared package says which prepared program that is. The two are taken
side by side, one of each in turn, each program once: in a visit to the Market (a base PS5, 2026-12-31) the first 4,000 taken that way held
91 % of the 839 programs met for the first time, the first 4,000 of the one route 82 %, of the other tour 58 %.

The list: "STLIST01", u64 the program bank's stamp, u64 16, then rows of u64 program key, u64 variant. Another bank's is not read. It holds
no game code, and how many of its rows are loaded is the console's choice (RX_VK_START_LIST).
"""
import argparse
import itertools
import lzma
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
TOURS = ("tour.bin.xz", "contrib/gumminaomi-tour-every-map-actor-cutscene.bin.xz")
NAME = "hyrule_start_list.bin"
MAGIC = 0x31305453494C5453   # "STLIST01"
STATE_ROW, KNOWN_ROW, NAMED = 552, 544, 40   # (NAMED: code[4] and the variant, what both files name a program by)


def tour(path):
    """The graphics programs of a recorded list, in the order met: their stages' code and variant"""
    data = lzma.decompress(Path(path).read_bytes())
    if data[:8] != b"HKSTATE2" or struct.unpack_from("<I", data, 8)[0] != STATE_ROW or (len(data) - 12) % STATE_ROW:
        raise ValueError(f"{path}: not a pipeline state list of version 2")
    for at in range(12, len(data), STATE_ROW):
        if struct.unpack_from("<I", data, at + 544)[0] == 0:   # (1: a compute program)
            yield data[at:at + NAMED]


def known(prepared):
    """code and variant -> the prepared package's programs of it"""
    data = (Path(prepared) / "known_states.bin").read_bytes()
    count = struct.unpack_from("<Q", data, 8)[0]
    if data[:8] != b"OBKNOWN1" or len(data) != 16 + count * KNOWN_ROW:
        raise ValueError(f"{prepared}: known_states.bin is not one")
    out = {}
    for at in range(16, len(data), KNOWN_ROW):
        rows = out.setdefault(data[at + 16:at + 16 + NAMED], [])
        row = struct.unpack_from("<QQ", data, at)
        if row not in rows:
            rows.append(row)
    return out


def programs(prepared, tours, most):
    """(the rows, how many programs of the tours the package has not)"""
    have, rows, seen, absent = known(prepared), [], set(), set()
    for turn in itertools.zip_longest(*(tour(p) for p in tours)):
        for name in turn:
            if name is None:
                continue
            if name not in have:
                absent.add(name)
            for row in have.get(name, ()):
                if row not in seen:
                    seen.add(row)
                    rows.append(row)
    return rows[:most], len(absent)


def write(prepared, rows, out):
    stamp = re.search(r"^cache_stamp ([0-9a-f]{16})$", (Path(prepared) / "programs.manifest").read_text(), re.M)
    if not stamp:
        raise ValueError(f"{prepared}: programs.manifest names no stamp")
    Path(out).write_bytes(struct.pack("<3Q", MAGIC, int(stamp[1], 16), 16) + b"".join(struct.pack("<QQ", *r) for r in rows))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("prepared", type=Path)
    p.add_argument("--most", type=int, default=6000)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    rows, absent = programs(a.prepared, [ROOT / "assets/pipeline_states" / t for t in TOURS], a.most)
    write(a.prepared, rows, a.out or a.prepared / NAME)
    print(f"start list: {len(rows)} programs; {absent} of the tours' are not in the package")


if __name__ == "__main__":
    sys.exit(main())
