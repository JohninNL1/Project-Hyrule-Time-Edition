"""The texture cache's rules that need no GPU (gpu/vk/sieve_evict.h, target_overlap.h, texture_tiles.h, bc_batch.h) and two shaders' arithmetic.

python -I -B tests/test_texture_rules.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def shader_as_cpp():
    """shaders/block_linear_unswizzle_bc.comp's own text, its interface as globals and its main as a function"""
    text = (ROOT / "gpu/vk/shaders/block_linear_unswizzle_bc.comp").read_text(encoding="utf-8")
    for pattern, to in ((r"#version 450\n", ""), (r"layout\(local_size[^)]*\) in;\n", ""),
                        (r"layout\(push_constant\) uniform PC \{", "static struct PC {"),
                        (r"layout\(binding = 0, std430\) readonly buffer InBuf \{ uvec2 in64\[\]; \};", "static const uvec2* in64;"),
                        (r"layout\(binding = 1, std430\) writeonly buffer OutBuf \{ uvec2 out64\[\]; \};", "static uvec2* out64;"),
                        (r"\nuint in_gob\(", "\nstatic uint in_gob("), (r"\nvoid main\(\)", "\nstatic void main_()")):
        text, n = re.subn(pattern, to, text)
        assert n == 1, pattern
    return text


def weights_as_cpp():
    """host_shaders/astc_decoder.comp's weights: the arithmetic and the table that stands in for it"""
    text = (ROOT / "gpu/vk/host_shaders/astc_decoder.comp").read_text(encoding="utf-8")
    names = "".join(re.search(r"^const uint %s = \w+;\n" % name, text, re.M).group(0) for name in ("JUST_BITS", "QUINT", "TRIT"))
    cut = text[text.index("uint UnquantizeTexelWeightArith("):text.index("void EmitDecodedValue(")]
    cut, n = re.subn(r"const uint (\w+)\[(\d+)\] = uint\[\]\(([^)]*)\)", r"const uint \1[\2] = {\3}", cut)
    assert n == 2
    replicate = text[text.index("uint ReplicateBitTo7("):text.index("uint ReplicateBitTo9(")]
    return names + "\n".join(re.sub(r"^uint (\w+)\(", r"static uint \1(", part, flags=re.M) for part in (replicate, cut))


def shader_words_are_its_own():
    """the words compiled in are the shader's as it stands (where glslangValidator of the same version is there to say so)"""
    glslang = shutil.which("glslangValidator")
    header = (ROOT / "gpu/vk/shaders/block_linear_unswizzle_bc_comp_spv.h").read_text(encoding="utf-8")
    if not glslang:
        return
    with tempfile.TemporaryDirectory() as t:
        out = Path(t) / "s.h"
        subprocess.run([glslang, "-V", "--target-env", "vulkan1.0", "--vn", "BLOCK_LINEAR_UNSWIZZLE_BC_COMP_SPV",
                        str(ROOT / "gpu/vk/shaders/block_linear_unswizzle_bc.comp"), "-o", str(out)], check=True, stdout=subprocess.DEVNULL)
        made = out.read_text(encoding="utf-8")
        if made.splitlines()[0] == header.splitlines()[0]:
            assert made == header, "block_linear_unswizzle_bc_comp_spv.h is not its shader's"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    shader_words_are_its_own()
    with tempfile.TemporaryDirectory() as t:
        exe, shader = str(Path(t) / "t"), Path(t) / "shader.inc"
        shader.write_text(shader_as_cpp(), encoding="utf-8")
        weights = Path(t) / "weights.inc"
        weights.write_text(weights_as_cpp(), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), '-DBC_SHADER="%s"' % shader, '-DWEIGHT_SHADER="%s"' % weights,
                        str(ROOT / "tests/texture_rules_test.cpp"), "-o", exe], check=True)
        subprocess.run([exe], check=True, timeout=120)


if __name__ == "__main__":
    main()
