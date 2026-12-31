"""The shorter ways of a draw (gpu/vk/pipe_fast.h, gpu/vk/draw_lean.h, gpu/vk/pass_rules.h) against the ones they stand in for, tests/draw_fast_test.cpp:

  - a pipeline the table finds is the one pipeline_key() names, over random states and every set of dynamic states
  - the words of pushed descriptors kept in one go and compared in place are words_append's and words_same_store's
  - draws that read the targets they write share a pass only where each of them does both; the length of a submission's parts (pass_rules.h)
  - an update template's data, read entry by entry, is the writes; writes of another shape are turned away
  - controls: each header with one piece broken fails
  - vk_draw.cpp: the ways that must stay (a set that does not fit its template is written plainly; the pushed constants are forgotten with
    the pushed descriptors)

python -I -B tests/test_draw_fast.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
HEADERS = ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"


def broken(text, old, new):
    if text.count(old) != 1:
        raise SystemExit("anchor must appear once: %r" % old)
    return text.replace(old, new)


def run(cxx, headers, out, name, pipe, lean, rules):
    d = out / name
    d.mkdir()
    (d / "pipe_fast.h").write_text(pipe, encoding="utf-8")
    (d / "draw_lean.h").write_text(lean, encoding="utf-8")
    (d / "pass_rules.h").write_text(rules, encoding="utf-8")
    exe = d / "draw_fast_test"
    r = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-I" + str(d),
                        "-I" + str(VK / "compat"), "-I" + str(VK), "-I" + str(headers), str(ROOT / "tests" / "draw_fast_test.cpp"), "-o", str(exe)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    p.add_argument("--headers", default=str(HEADERS))
    args = p.parse_args()
    pipe, lean = [(VK / n).read_text(encoding="utf-8") for n in ("pipe_fast.h", "draw_lean.h")]
    rules = (VK / "pass_rules.h").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, args.headers, out, "as_is", pipe, lean, rules)
        assert r.returncode == 0, r.stdout
        controls = {
            "no_divisor": (broken(pipe, "if ((uint32_t)s.vstream[i].divisor != e.divisor[i]) return false;", "(void)e;"), lean),
            "no_formats": (broken(pipe, "if ((uint32_t)at.color_format[i] != e.color_format[i]) return false;", "(void)at;"), lean),
            "no_blend": (broken(pipe, "if (std::memcmp(&s.blend[i], &e.blend[i], 8) != 0) return false;", "(void)i;"), lean),
            "no_enabled": (broken(pipe, "if (enabled_of(s.nvattr, e.masks.loads) != e.enabled) return false;", ""), lean),
            "stale_words": (pipe, broken(lean, "if (at != v) at = v, same = false;", "if (at != v) same = false;")),
            "sig_blind": (pipe, broken(lean, "h ^= (uint64_t)binding << 40 ^ (uint64_t)count << 8 ^ (uint64_t)type;",
                                       "h ^= (uint64_t)(binding & 0) << 40 ^ (uint64_t)count << 8 ^ (uint64_t)type;")),
        }
        for name, (a, b) in controls.items():
            assert run(args.cxx, args.headers, out, name, a, b, rules).returncode, "the control %s passed" % name
        for name, old, new in (("alone_blind", " && !(conflict & alone)", " && !(alone & 0)"), ("reader_kept", "if (samples & written & ~writes) return false;", "(void)written;"),
                               ("no_hold", "(pending == 4 && prior <= 2)", "pending == 4")):
            assert run(args.cxx, args.headers, out, name, pipe, lean, broken(rules, old, new)).returncode, "the control %s passed" % name
    draw = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
    disturbed = draw[draw.index("void descriptors_disturbed() {"):]
    assert "pushed_constants().cmd = VK_NULL_HANDLE;" in disturbed[:disturbed.index("\n}")]
    assert "if (tpl && desc_template_fits(wr, *t, p.key))" in draw
    assert "t && t->set && desc_template_fits(wr, *t, p.key)" in draw
    assert "ps.sampled_alone = pass_left.sampled_alone;" in draw   # (a pass that goes on after a mesh draw's compute remembers it)
    # (RX_VK_PUSH_PACKED: the two ways to push each forget what the other left)
    packed = draw[draw.index("bool push_packed(VkCommandBuffer cmd"):]
    packed = packed[:packed.index("\n}\n")]
    assert "ps.n = SIZE_MAX;" in packed and "draw_lean::template_pack(" in packed
    bind = draw[draw.index("bool bind_descriptors(VkCommandBuffer cmd"):]
    assert "ps.n = wr.writes.size(), ps.packed_n = 0;" in bind[:bind.index("\n}\n")]
    # (RX_VK_BUILD_LEAN: the short way of a storage buffer read alone keeps the page table's list, and what a written one needs is not on it)
    build = draw[draw.index("            if (lean && d.count == 1 && !d.is_written && "):]
    build = build[:build.index("            for (uint32_t k = 0; k < d.count; k++) {")]
    assert "out.global_buffers.push_back({base, b});" in build and "gpu_buffer_bind(base, n, false)" in build
    assert build.index("if (b || !addr) {") < build.index("continue;")
    print("test_draw_fast: ok")


if __name__ == "__main__":
    main()
