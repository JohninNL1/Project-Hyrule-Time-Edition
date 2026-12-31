"""Compile Oberon's sync table with POSIX locks and exercise churn and lookups without the game.

    python3 -I -B tests/test_obj_table_bounded.py [--cc clang] [--sanitize]

Pass --source and --mode churn to reproduce legacy growth on a saved source file.
"""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODES = ("churn", "legacy", "growth", "fallback", "concurrent", "multiwait")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "cc"))
    parser.add_argument("--source", type=Path, default=ROOT / "host/nn_os_sync.c")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()

    env = {name: value for name, value in os.environ.items() if not name.startswith("HOS_")}
    # The runtime intentionally keeps object storage and thread caches until exit.
    if args.sanitize:
        env["ASAN_OPTIONS"] = "detect_leaks=0"
        env["UBSAN_OPTIONS"] = "halt_on_error=1"
    with tempfile.TemporaryDirectory(prefix="sync-table-") as temporary:
        folder = Path(temporary)
        # The fixture does not lift code or dereference a guest pointer.
        (folder / "a64.h").write_text(
            "#include <stdint.h>\n"
            "typedef struct { uint64_t x[32]; } Ctx;\n"
            "typedef void (*A64Fn)(Ctx *);\n"
            "#define A64_PTR(a) ((uintptr_t)(a))\n",
            encoding="utf-8",
        )
        exe = folder / "sync_table"
        flags = ["-O2", "-std=gnu11", "-pthread", "-ffunction-sections", "-fdata-sections"]
        if args.sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-no-pie"]
        subprocess.run(
            [args.cc, *flags, "-I", str(folder), "-I", str(ROOT / "host"),
             "-I", str(ROOT / "host/posix"), f'-DSYNC_SOURCE="{args.source.resolve()}"',
             str(ROOT / "tests/obj_table_bounded_fixture.c"),
             str(ROOT / "host/posix/win32_posix.c"), "-Wl,--gc-sections", "-o", str(exe)],
            check=True,
            timeout=120,
        )
        for mode in (args.mode,) if args.mode else MODES:
            case_env = dict(env)
            if mode == "legacy":
                case_env["HOS_SYNC_TABLE_COMPACT"] = "0"
            result = subprocess.run([exe, mode], env=case_env, timeout=60)
            if result.returncode:
                raise SystemExit(f"FAIL: {mode} exited with status {result.returncode}")


if __name__ == "__main__":
    main()
