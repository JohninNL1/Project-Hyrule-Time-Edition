"""A draw's handles and addresses (gpu/vk/bank_words.h, gpu/vk/handle_eval.h), tests/bank_words_test.cpp:

  - a driver bank's word read from its place in the state is what the rules answer: over random states, for words that are copies, for a
    layout that goes by the program, for constants, for push constants that are set only in part
  - a handle program's answer is EvaluateHandleProgram's (shader_info.h, cut out of the source), malformed programs included
  - controls: each header with one piece broken fails
  - vk_draw.cpp: the pointer table is never asked with the marked state

python -I -B tests/test_bank_words.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
CONTROLS = {
    "layout_shared": ("bank_words.h", "if (c.serial != serial) {", "if (c.serial == ~0ull) {"),
    "one_mark": ("bank_words.h", "if (w[0] != w[1] || w[0] >= sizeof(State) / 4) return -1;", "if (w[0] >= sizeof(State) / 4) return (int16_t)1;"),
    "slot_unset": ("handle_eval.h", "push(slot < kSlots && (kept[slot / 64] >> (slot % 64) & 1) ? slots[slot] : 0u);", "push(slot < kSlots && kept[slot / 64] ? slots[slot] : 0u);"),
    "input_unsaid": ("handle_eval.h", "case Op::Storage: storage(operand()); break;", "case Op::Storage: storage(operand() + 1); break;"),
    "input_picked": ("handle_eval.h", "case Op::CbufDynamic: return false;", "case Op::CbufDynamic: operand(); break;"),
    "shift_wraps": ("handle_eval.h", "case Op::Shl: r = b >= 32 ? 0u : a << b; break;", "case Op::Shl: r = a << (b & 31); break;"),
}


def run(cxx, out, name, texts):
    d = out / name
    d.mkdir()
    for n, text in texts.items():
        (d / n).write_text(text, encoding="utf-8")
    exe = d / "bank_words_test"
    r = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(d), str(ROOT / "tests" / "bank_words_test.cpp"), "-o", str(exe)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    args = p.parse_args()
    info = (VK / "eden" / "shader_recompiler" / "shader_info.h").read_text(encoding="utf-8")
    original = info[info.index("enum class HandleOp : u32 {"):]
    original = original[:original.index("\n}\n", original.index("EvaluateHandleProgram(std::span")) + 3]
    evaluate = (VK / "handle_eval.h").read_text(encoding="utf-8").replace('#include "shader_recompiler/shader_info.h"\n', "")
    texts = {
        "bank_words.h": (VK / "bank_words.h").read_text(encoding="utf-8"),
        "handle_eval.h": evaluate,
        "handle_program_original.h": "#pragma once\n#include <array>\n#include <cstdint>\n#include <optional>\n#include <span>\nnamespace Shader {\n"
                                     "using u32 = std::uint32_t;\nusing s32 = std::int32_t;\nusing std::size_t;\n" + original + "}\n",
    }
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, out, "as_is", texts)
        assert r.returncode == 0, r.stdout
        for name, (n, old, new) in CONTROLS.items():
            assert texts[n].count(old) == 1, "anchor must appear once: %r" % old
            assert run(args.cxx, out, name, {**texts, n: texts[n].replace(old, new)}).returncode, "the control %s passed" % name
    draw = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
    assert "offset < (index ? 0xA00u : 0x880u)" in draw
    print("test_bank_words: ok")


if __name__ == "__main__":
    main()
