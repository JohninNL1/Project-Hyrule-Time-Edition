"""The texture path's sorted chunks (gpu/vk/chunk_map.h), tests/chunk_map_test.cpp:

  - ChunkMap beside std::map over random inserts, erases and looks, with chunks of 4, 7 and 128
  - the history of GPU buffer writes (gpu_write_history.h) beside a plain array of cells, Longshot #3679's case included (a write that
    cuts the first span of a chunk), and its drawn images
  - the texture memo's table (tex_memo.h): what it finds is what was last kept for that handle and key
  - controls: each header with one piece broken fails

python -I -B tests/test_chunk_map.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
HEADERS = ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"
NAMES = ("chunk_map.h", "gpu_write_history.h", "tex_memo.h")
CONTROLS = {
    "first_key_kept": ("chunk_map.h", "        if (!i) firsts[c] = in.at[0].first;\n", ""),
    "first_key_not_moved": ("chunk_map.h", "        if (!i) firsts[c] = k;\n", ""),
    "rest_lost": ("gpu_write_history.h", "            if (old.end > hi) it = finished.insert_at(it, hi, old);", "            if (false) it = finished.insert_at(it, hi, old);"),
    "not_cut": ("gpu_write_history.h", "            if (old.end > lo) prev->second.end = lo;\n", ""),
    "any_key": ("tex_memo.h", "if (tag[s][w] == handle && e[s][w].key == key) return &e[s][w];", "if (tag[s][w] == handle && key) return &e[s][w];"),
}


def run(cxx, headers, out, name, texts):
    d = out / name
    d.mkdir()
    for n, text in texts.items():
        (d / n).write_text(text, encoding="utf-8")
    exe = d / "chunk_map_test"
    r = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-I" + str(d),
                        "-I" + str(headers), str(ROOT / "tests" / "chunk_map_test.cpp"), "-o", str(exe)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    p.add_argument("--headers", default=str(HEADERS))
    args = p.parse_args()
    texts = {n: (VK / n).read_text(encoding="utf-8") for n in NAMES}
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, args.headers, out, "as_is", texts)
        assert r.returncode == 0, r.stdout
        for name, (n, old, new) in CONTROLS.items():
            assert texts[n].count(old) == 1, "anchor must appear once: %r" % old
            assert run(args.cxx, args.headers, out, name, {**texts, n: texts[n].replace(old, new)}).returncode, "the control %s passed" % name
    print("test_chunk_map: ok")


if __name__ == "__main__":
    main()
