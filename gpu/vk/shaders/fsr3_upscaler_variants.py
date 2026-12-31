"""Compiles the three variants of FSR 3.1's upscaler passes that Longshot #4673 and #4674 add beside AMD's own (vk_fsr3.cpp), from the unmodified
SDK in third_party/fidelityfx-sdk with the patches below on a copy of its headers:

  accumulate_fp16                16-bit arithmetic and the approximated Lanczos kernel for the history, in place of 32-bit and the LUT
  prepare_inputs_lds             the 3x3 depth neighbourhood from a 10x10 tile a workgroup loads once: 100 loads a group for 576
  prepare_reactivity_no_reactive without the reactive and the transparency mask, when there are none (9 + 1 samples of a 1x1 zero texture)

The options are those the checked-in passes were made with: HDR colour, low-resolution motion without jitter, inverted depth.

python gpu/vk/shaders/fsr3_upscaler_variants.py [--check] [--spv DIR]     (glslangValidator on the path)
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2] / "third_party" / "fidelityfx-sdk"
GPU = SDK / "include" / "FidelityFX" / "gpu"
OPTIONS = {
    "FFX_GPU": 1, "FFX_GLSL": 1, "FFX_FSR3UPSCALER_OPTION_UPSAMPLE_USE_LANCZOS_TYPE": 2,
    "FFX_FSR3UPSCALER_OPTION_REPROJECT_USE_LANCZOS_TYPE": 0, "FFX_FSR3UPSCALER_OPTION_HDR_COLOR_INPUT": 1,
    "FFX_FSR3UPSCALER_OPTION_LOW_RESOLUTION_MOTION_VECTORS": 1, "FFX_FSR3UPSCALER_OPTION_JITTERED_MOTION_VECTORS": 0,
    "FFX_FSR3UPSCALER_OPTION_INVERTED_DEPTH": 1, "FFX_FSR3UPSCALER_OPTION_APPLY_SHARPENING": 0,
}
VARIANTS = {
    "accumulate_fp16": ("accumulate", {"FFX_HALF": 1, "FFX_FSR3UPSCALER_OPTION_REPROJECT_USE_LANCZOS_TYPE": 2,
                                       "FFX_FSR3UPSCALER_OPTION_REPROJECT_SAMPLERS_USE_DATA_HALF": 1}),
    "prepare_inputs_lds": ("prepare_inputs", {"HYRULE_FSR3_LDS_DEPTH": 1}),
    "prepare_reactivity_no_reactive": ("prepare_reactivity", {"HYRULE_FSR3_NO_REACTIVE": 1}),
}
# (file, text once in it, its replacement)
PATCHES = [
    ("ffx_fsr3upscaler_prepare_reactivity.h",
     """FfxFloat32 DilateReactiveMasks(FfxInt32x2 iPxPos, FfxFloat32x2 fUv)
{
    FfxFloat32 fDilatedReactiveMasks = 0.0f;
""",
     """FfxFloat32 DilateReactiveMasks(FfxInt32x2 iPxPos, FfxFloat32x2 fUv)
{
#if HYRULE_FSR3_NO_REACTIVE
    return 0.0f;
#else
    FfxFloat32 fDilatedReactiveMasks = 0.0f;
"""),
    ("ffx_fsr3upscaler_prepare_reactivity.h",
     """    return fDilatedReactiveMasks;
}

FfxFloat32 DilateTransparencyAndCompositionMasks(FfxInt32x2 iPxPos, FfxFloat32x2 fUv)
{
    const FfxFloat32x2 fUvTransparencyAndCompositionMask = ClampUv(fUv, RenderSize(), GetTransparencyAndCompositionMaskResourceDimensions());
    return SampleTransparencyAndCompositionMask(fUvTransparencyAndCompositionMask);
}
""",
     """    return fDilatedReactiveMasks;
#endif
}

FfxFloat32 DilateTransparencyAndCompositionMasks(FfxInt32x2 iPxPos, FfxFloat32x2 fUv)
{
#if HYRULE_FSR3_NO_REACTIVE
    return 0.0f;
#else
    const FfxFloat32x2 fUvTransparencyAndCompositionMask = ClampUv(fUv, RenderSize(), GetTransparencyAndCompositionMaskResourceDimensions());
    return SampleTransparencyAndCompositionMask(fUvTransparencyAndCompositionMask);
#endif
}
"""),
    ("ffx_fsr3upscaler_prepare_inputs.h",
     """DepthExtents FindDepthExtents(FFX_PARAMETER_IN FfxInt32x2 iPxPos)
{
""",
     """#if HYRULE_FSR3_LDS_DEPTH
FFX_GROUPSHARED FfxFloat32 s_DepthTile[10][10];
#endif

DepthExtents FindDepthExtents(FFX_PARAMETER_IN FfxInt32x2 iPxPos)
{
"""),
    ("ffx_fsr3upscaler_prepare_inputs.h",
     """    // pull out the depth loads to allow SC to batch them
    FfxFloat32 depth[9];
    FfxInt32 iSampleIndex = 0;
    FFX_UNROLL
    for (iSampleIndex = 0; iSampleIndex < iSampleCount; ++iSampleIndex) {

        FfxInt32x2 iPos     = iPxPos + iSampleOffsets[iSampleIndex];
        depth[iSampleIndex] = LoadInputDepth(iPos);
    }
""",
     """    FfxFloat32 depth[9];
    FfxInt32 iSampleIndex = 0;
#if HYRULE_FSR3_LDS_DEPTH
    // (the group's 8x8 pixels and one around them, loaded by its 64 invocations between them; outside the render size 0, as a load there gives)
    const FfxInt32x2 iTileOrigin = FfxInt32x2(gl_WorkGroupID.xy) * FfxInt32x2(8, 8) - FfxInt32x2(1, 1);
    for (FfxUInt32 i = gl_LocalInvocationIndex; i < 100u; i += 64u) {
        const FfxInt32x2 iTile = FfxInt32x2(i % 10u, i / 10u);
        s_DepthTile[iTile.y][iTile.x] = IsOnScreen(iTileOrigin + iTile, RenderSize()) ? LoadInputDepth(iTileOrigin + iTile) : 0.0f;
    }
    FFX_GROUP_MEMORY_BARRIER;
    const FfxInt32x2 iHere = FfxInt32x2(gl_LocalInvocationID.xy) + FfxInt32x2(1, 1);
    FFX_UNROLL
    for (iSampleIndex = 0; iSampleIndex < iSampleCount; ++iSampleIndex) {
        const FfxInt32x2 iAt = iHere + iSampleOffsets[iSampleIndex];
        depth[iSampleIndex] = s_DepthTile[iAt.y][iAt.x];
    }
#else
    // pull out the depth loads to allow SC to batch them
    FFX_UNROLL
    for (iSampleIndex = 0; iSampleIndex < iSampleCount; ++iSampleIndex) {

        FfxInt32x2 iPos     = iPxPos + iSampleOffsets[iSampleIndex];
        depth[iSampleIndex] = LoadInputDepth(iPos);
    }
#endif
"""),
]


def patched(folder):
    """The SDK's upscaler headers with PATCHES, in folder"""
    out = folder / "fsr3upscaler"
    shutil.copytree(GPU / "fsr3upscaler", out)
    for name, old, new in PATCHES:
        text = (out / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        if text.count(old) != 1:
            raise SystemExit("%s: a patch's text is there %d times: the SDK changed, write it again" % (name, text.count(old)))
        (out / name).write_text(text.replace(old, new), encoding="utf-8", newline="\n")
    return out


def command(source, options, folder, out, array):
    args = ["glslangValidator", "-S", "comp"] + ["-I%s" % d for d in (folder, GPU, folder / "fsr3upscaler", GPU / "fsr3upscaler")]
    args += ["-D%s=%s" % kv for kv in options.items()] + ["--target-env", "spirv1.3", "-V"]
    if array:
        args += ["--vn", array]
    return args + [str(SDK / "shaders" / "fsr3upscaler" / ("ffx_fsr3upscaler_%s_pass.glsl" % source)), "-o", str(out)]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with the checked-in headers, write nothing")
    parser.add_argument("--spv", type=Path, help="write SPIR-V there instead of the headers, with the passes the variants stand in for")
    args = parser.parse_args()
    bad = []
    with tempfile.TemporaryDirectory(prefix="fsr3-") as tmp:
        tmp = Path(tmp)
        patched(tmp)
        jobs = {name: (source, {**OPTIONS, **more}) for name, (source, more) in VARIANTS.items()}
        if args.spv:
            args.spv.mkdir(parents=True, exist_ok=True)
            jobs.update({source: (source, OPTIONS) for source, _ in VARIANTS.values()})
        for name, (source, options) in jobs.items():
            out = args.spv / (name + ".spv") if args.spv else tmp / (name + ".h")
            array = None if args.spv else "FSR3_%s_COMP_SPV" % name.upper()
            made = subprocess.run(command(source, options, tmp, out, array), capture_output=True, text=True)
            if made.returncode:
                raise SystemExit("%s:\n%s%s" % (name, made.stdout, made.stderr))
            if args.spv:
                continue
            header = HERE / ("fsr3_%s_comp_spv.h" % name)
            if args.check:
                if not header.exists() or header.read_text(encoding="utf-8") != out.read_text(encoding="utf-8"):
                    bad.append(header.name)
            else:
                header.write_text(out.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
                print("wrote", header.name)
    if bad:
        sys.exit("not what the sources give: " + ", ".join(bad))


if __name__ == "__main__":
    main()
