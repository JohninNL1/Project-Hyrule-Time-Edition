"""Public CLI for building and staging the Project Hyrule homebrew title."""

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TITLE_ID = "PPSA93339"
# The play profiles (PREMADE-PROFILES/<name>.txt and .ini); all but the release's own (PS5: the
# picture is chosen in the settings menu) are staged with each other in the title's profiles/ folder.
PROFILES = {"ps5": "PS5", "4k30": "4K-FSR1-30", "1080p60": "1080P-FSR1-60", "1080p60-fsr4": "1080P-FSR4-60",
            "1080p60-fsr4-fg": "1080P-FSR4-FG60", "1440p60-fsr4-fg": "1440P-FSR4-FG60", "4k30-fsr4": "4K-FSR4-30"}
FRAMEGENS = ("none", "lossless", "mihawkgen")
PYTHON_IMPORTS = "import capstone, unicorn, numpy, zstandard, lz4"
COMMON_DEPS = (
    "ps5-payload-sdk/bin/prospero-lld",
    "ps5-payload-sdk/ldscripts/elf_x86_64.x",
    "ps5-payload-sdk/target/include/c++/v1/vector",
    "ps5-payload-sdk/target/lib/libps5platform.a",
    "ps5-payload-sdk/target/lib/libc++.a",
    "ps5-payload-sdk/target/lib/libc++abi.a",
    "ps5-payload-sdk/target/lib/libunwind.a",
    "PS5_Vulkan/tools/radv-link.sh",
    "PS5_Vulkan/tooling/native/app_crt.cpp",
    "PS5_Vulkan/tooling/native/app-symbols.map",
    "PS5_Vulkan/tooling/psbc/ps5-pie-unwind.ld",
    "PS5_Vulkan/vendor/ps5/sdk/stubs/agc_canary_link_stub.c",
    "PS5_Vulkan/vendor/ps5/sdk/stubs/agc_driver_canary_link_stub.c",
    "PS5_Vulkan/runtime/libc.prx",
    "PS5_Vulkan/runtime/libc.prx.sha256",
    "ffmpeg/include/libavcodec/avcodec.h",
    "ffmpeg/include/libswscale/swscale.h",
    "ffmpeg/lib/libavcodec.a",
    "ffmpeg/lib/libdav1d.a",
    "ffmpeg/lib/libavutil.a",
    "ffmpeg/lib/libswscale.a",
    "zstd/include/zstd.h",
    "zstd/lib/libzstd.a",
    "cpm/vulkanheaders/v1.4.345/include/vulkan/vulkan.h",
    "cpm/vulkanheaders/v1.4.345/include/vulkan/vulkan_core.h",
    "cpm/spirv-headers/vulkan-sdk-1.4.341.0/include/spirv/unified1/spirv.hpp",
    "cpm/vulkanmemoryallocator/v3.3.0/include/vk_mem_alloc.h",
)
LINUX_TOOLS = (
    "llvm/bin/llvm-ar", "llvm/bin/llvm-nm", "llvm/bin/llvm-objcopy",
    "ps5-payload-sdk/bin/llvm-ar", "ps5-payload-sdk/bin/llvm-nm", "ps5-payload-sdk/bin/llvm-objcopy",
    "ps5-payload-sdk/bin/prospero-llvm-config",
    "PS5_Vulkan/tooling/prospero-clang18", "PS5_Vulkan/build/host/ps5-native-tool",
)
WINDOWS_TOOLS = (
    "windows/llvm/bin/llvm-ar.exe", "windows/llvm/bin/llvm-nm.exe",
    "windows/llvm/bin/llvm-objcopy.exe", "windows/bin/a64emit.dll", "windows/bin/zbic.dll",
    "windows/bin/ps5-native-tool.exe",
)
MIHAWKGEN_INPUTS = (
    "include/framegen.h", "models/network.fgw", "src/fg_common.cpp", "src/fg_vulkan.cpp",
    "src/fg_neural.cpp", "src/fg_neural.h", "src/fg_splat.cpp", "src/fg_splat.h",
) + tuple(f"src/shaders/{name}.comp.h" for name in (
    "blend", "mvwarp", "repeat", "nn_conv", "nn_downsample", "nn_field", "nn_final", "nn_motion",
    "nn_pool", "nn_prep", "nn_static", "nn_tiles", "nn_update", "sp_clear", "sp_depth", "sp_down",
    "sp_fill", "sp_final", "sp_gather", "sp_up", "sp_vec",
))


def positive_int(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("expected a positive number")
    return n


def options(argv):
    parser = argparse.ArgumentParser(description="Build Project Hyrule from your own Ocarina of Time 1.1.1 NUP.")
    game = parser.add_mutually_exclusive_group()
    game.add_argument("game", metavar="NUP", nargs="?", help="game file, or place one .nup beside the builder")
    game.add_argument("--nup", metavar="FILE", help="name the game file explicitly")
    parser.add_argument("--check", action="store_true", help="check local tools and backend inputs without reading a NUP")
    parser.add_argument("--deps", metavar="DIR", help="provisioned dependency bundle (default: PS5_DEPS or deps/)")
    parser.add_argument("--lossless-pack", metavar="FILE", help="owner-supplied native shader pack (or PS5_LOSSLESS_PACK)")
    parser.add_argument("--prepared-cache", metavar="DIR", help="reuse a complete PC-prepared package (or PS5_PREPARED_CACHE)")
    parser.add_argument("--profile", choices=PROFILES, default=os.getenv("PS5_PROFILE") or "ps5",
                        help="startup profile: ps5 (the picture is chosen in the settings menu, 4K at 30 fps at first; default); or one fixed "
                             "picture: 4k30 (3D at 1080p, FSR1 to 4K, 30 fps), 1080p60 (3D at 720p, "
                             "FSR1 to 1080p, aiming at 60 fps), 1080p60-fsr4 (3D at 900p, FSR 4 to 1080p, aiming at 60 fps), "
                             "1080p60-fsr4-fg (the same at a locked 30, 60 shown with AMD's frame generation), "
                             "1440p60-fsr4-fg (that at 1440p, the 3D at 960p) or 4k30-fsr4 (3D at 1080p, FSR 4 to 4K, 30 fps); "
                             "those are staged together in the title's profiles/ folder")
    parser.add_argument("--framegen", choices=FRAMEGENS, default=os.getenv("PS5_FRAMEGEN"),
                        help="frame generator built in (default: none, or lossless when a Lossless pack is given); "
                             "the profiles keep frame generation off")
    parser.add_argument("--jobs", type=positive_int, metavar="N", help="number of parallel compile jobs")
    parser.add_argument("--out", metavar="DIR", help="parent directory for PPSA93339 (default: dist/project-hyrule/)")
    parser.add_argument("--skip-hash-check", action="store_true", help="skip NUP and extracted program verification (unsupported)")
    args = parser.parse_args(argv)
    if args.framegen is None:
        args.framegen = "lossless" if args.lossless_pack or os.getenv("PS5_LOSSLESS_PACK") else "none"
    if args.framegen not in FRAMEGENS:
        parser.error("PS5_FRAMEGEN must be none, lossless or mihawkgen")
    return args


def nup_file(explicit):
    if explicit:
        game = Path(explicit).expanduser().resolve()
    else:
        matches = sorted(p for p in ROOT.iterdir() if p.suffix.lower() == ".nup" and p.is_file())
        if len(matches) > 1:
            raise ValueError("more than one .nup beside the builder; select one with --nup FILE")
        if not matches:
            raise ValueError("no game file; pass --nup FILE or place your own .nup beside the builder")
        game = matches[0].resolve()
    if not game.is_file():
        raise ValueError(f"game file not found: {game}")
    return game


def profile_text(name):
    profile = ROOT / "PREMADE-PROFILES" / PROFILES[name]
    return profile.with_suffix(".txt").read_bytes(), profile.with_suffix(".ini").read_bytes()


def check_process(*command, env):
    result = subprocess.run(command, env=env, capture_output=True, text=True, errors="replace", timeout=30)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError(f"{command[0]} failed: {detail or result.returncode}")
    return result.stdout.strip()


def preflight(deps, framegen, pack, windows, env, managed):
    if platform.machine().lower() not in ("x86_64", "amd64") or not (windows or sys.platform == "linux"):
        raise ValueError("use x86-64 Linux, WSL or native Windows for the PS5 build")
    tools = deps / "windows" if windows else deps
    extension = ".exe" if windows else ""
    llvm = tools / "llvm/bin"
    python = tools / ("python/python.exe" if windows else "python/bin/python3")
    clang = llvm / f"clang{extension}"
    lld = llvm / f"ld.lld{extension}"
    llvm_config = llvm / f"llvm-config{extension}"
    files = [deps / p for p in COMMON_DEPS + (WINDOWS_TOOLS if windows else LINUX_TOOLS)]
    files += [python, clang, lld, llvm_config, ROOT / "ps5/profiles/hot_funcs_hyrule_v3.txt"]
    if env.get("PS5_PREPARED_CACHE"):
        prepared = Path(env["PS5_PREPARED_CACHE"])
        files += [prepared / name for name in ("completion.json", "programs.manifest", "driver.manifest")]
    for name in ("PS5_PGO", "PS5_VK_PGO"):
        if env[name] and env[name] != "gen":
            files.append(Path(env[name]))
    if framegen == "mihawkgen":
        files += [deps / "PS5_MihawkGen/framegen" / p for p in MIHAWKGEN_INPUTS]
    local_archive = deps / "radv/lib/libvulkan_radeon.ps5.a"
    bundled_archive = deps / "PS5_Vulkan/.deps/native/radv-release/lib/libvulkan_radeon.ps5.a"
    archive_override = env.get("RADV_ARCHIVE")
    archive = Path(archive_override).expanduser().resolve() if archive_override else (
        local_archive if local_archive.is_file() else bundled_archive
    )
    files.append(archive)
    for path in files:
        protect_input("dependency input", path, managed)
    errors = [f"missing {p}" for p in dict.fromkeys(files) if not p.is_file()]
    if not windows:
        paths = os.pathsep.join((str(llvm), env.get("PATH", "")))
        commands = ("bash", "tar", "sha256sum", "awk", "sed", "sort", "comm", "find", "cp", "realpath", "readlink",
                    "stat", "nproc")
        errors += [f"missing host command {name}" for name in commands if shutil.which(name, path=paths) is None]
        emitter = ROOT / "third_party/a64-kit/lift/liba64emit.so"
        emitter_stamp = emitter.with_suffix(".so.sha1")
        emsdk = Path(env.get("EMSDK") or Path.home() / "emsdk") / "upstream/bin/clang++"
        if not (emitter.is_file() and emitter_stamp.is_file()) and not (
            os.access(emsdk, os.X_OK) or shutil.which("clang++", path=paths)
        ):
            errors.append("missing host clang++ to build the AArch64 emitter; install it or place it on PATH")
    if framegen == "lossless":
        if pack is None:
            errors.append("Lossless requires --lossless-pack FILE or PS5_LOSSLESS_PACK")
        else:
            try:
                runpy.run_path(str(ROOT / "ps5/lossless_assets.py"))["verify_pack"](pack)
            except (OSError, ValueError) as error:
                errors.append(f"Lossless shader pack {pack}: {error}")
    if errors:
        raise ValueError(f"incomplete build setup in {deps}:\n  " + "\n  ".join(errors) +
                         "\nUse --deps DIR or PS5_DEPS for your prepared local toolchain bundle.")

    runtime = deps / "PS5_Vulkan/runtime"
    expected = (runtime / "libc.prx.sha256").read_text(encoding="ascii").split()
    digest = hashlib.sha256((runtime / "libc.prx").read_bytes()).hexdigest()
    if not expected or expected[0].lower() != digest:
        raise ValueError(f"runtime checksum mismatch: {runtime / 'libc.prx'}")
    env["PATH"] = os.pathsep.join((str(llvm), str(python.parent), env.get("PATH", "")))
    env["RADV_ARCHIVE"] = str(archive)
    check_process(python, "-I", "-B", "-c", PYTHON_IMPORTS, env=env)
    check_process(sys.executable, "-I", "-B", ROOT / "gpu/vk/shaders/fsr1/compile_shaders.py", "--check", env=env)
    compiler = check_process(clang, "--version", env=env)
    env["LLVM_CONFIG"] = str(llvm_config)
    sdk_bin = deps / "ps5-payload-sdk/bin"
    version_probe = llvm_config if windows else sdk_bin / "prospero-llvm-config"
    link_probe = lld if windows else sdk_bin / "prospero-lld"
    llvm_version = check_process(version_probe, "--version", env=env)
    linker = check_process(link_probe, "--version", env=env)
    cc_major = re.search(r"version (\d+)\.", compiler)
    config_major = re.match(r"(\d+)\.", llvm_version)
    ld_major = re.search(r"LLD (\d+)\.", linker, re.IGNORECASE)
    if not (cc_major and config_major and ld_major) or min(int(config_major[1]), int(ld_major[1])) < int(cc_major[1]):
        raise ValueError("the selected bundle needs a matching clang, llvm-config and lld for ThinLTO")
    builtins = Path(check_process(clang, "--print-resource-dir", env=env)) / "lib/linux/libclang_rt.builtins-x86_64.a"
    protect_input("compiler builtins", builtins, managed)
    if not builtins.is_file():
        raise ValueError(f"missing compiler builtins for the PS5 link: {builtins}")
    return python, tools


def inside(path, directory):
    return path == directory or directory in path.parents


def overlaps(first, second):
    return inside(first, second) or inside(second, first)


def protect_input(label, path, managed):
    resolved = path.resolve()
    for generated in managed:
        if inside(resolved, generated):
            raise ValueError(f"{label} {path} overlaps generated build path {generated}; use a separate folder")


def protect_output(out, managed, inputs):
    destination = out / TITLE_ID
    for generated in managed:
        if inside(out, generated) or overlaps(destination, generated):
            raise ValueError(f"--out {out} overlaps generated build path {generated}; use a separate folder")
    for label, path in inputs:
        if overlaps(destination, path):
            raise ValueError(f"--out {out} would overlap {label} {path}; use a separate folder")
    return destination


def ensure_build_destination(destination):
    if not destination.exists() and not destination.is_symlink():
        return
    if destination.is_symlink() or not destination.is_dir():
        raise ValueError(f"build output is not a regular directory: {destination}")
    for item in destination.iterdir():
        if item.name.lower() in ("user", "save", "saves") or item.suffix.lower() == ".nup":
            raise ValueError(f"output contains game data or saves ({item}); choose another --out DIR")


@contextmanager
def build_lock():
    path = ROOT / "work/.title-build.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("another build may be using this checkout's work directory") from error
        yield


def publish_title(staged, destination):
    ensure_build_destination(destination)
    backup = None
    if destination.exists():
        folder = Path(tempfile.mkdtemp(prefix=f".{TITLE_ID}-previous-", dir=destination.parent))
        backup = folder / TITLE_ID
        destination.rename(backup)
    try:
        staged.rename(destination)
    except OSError:
        if backup:
            backup.rename(destination)
        raise
    if backup:
        print(f"Previous title kept at {backup}")


def main(argv):
    args = options(argv)
    windows = os.name == "nt"
    env = dict(os.environ)
    env.setdefault("PS5_HOST_PATH", env.get("PATH", ""))
    try:
        deps = Path(args.deps or env.get("PS5_DEPS") or ROOT / "deps").expanduser().resolve()
        out = Path(args.out or ROOT / "dist/project-hyrule").expanduser().resolve()
        pack_input = args.lossless_pack or env.get("PS5_LOSSLESS_PACK")
        pack = Path(pack_input).expanduser().resolve() if pack_input and args.framegen == "lossless" else None
        profile = ROOT / "ps5/profiles/vk.profdata"
        env.setdefault("PS5_PGO", str(profile))
        env["PS5_VK_PGO"] = env.get("PS5_VK_PGO") or str(profile)
        env.setdefault("RX_FP_NATIVE", "2")   # (nx2/fp_native.py: the float helpers as host instructions; 1: the level before)
        build_dir = (ROOT / (env.get("PS5_BUILD_DIR") or "work/ps5")).resolve()
        work = ROOT / "work"
        managed = [p.resolve() for p in (
            work / "game", work / "assets", work / "romfs", work / "romfs-extract", work / "lift",
            work / "logs", work / ".nup-checked", work / ".title-build.lock", build_dir,
        )]
        if windows:
            managed.append((ROOT / "build.log").resolve())
        inputs = [("--deps", deps)]
        prepared_input = args.prepared_cache or env.get("PS5_PREPARED_CACHE")
        if prepared_input:
            prepared = Path(prepared_input).expanduser().resolve()
            inputs.append(("--prepared-cache", prepared))
            env["PS5_PREPARED_CACHE"] = str(prepared)
        if pack is not None:
            inputs.append(("--lossless-pack", pack))
            env["PS5_LOSSLESS_PACK"] = str(pack)
        for name in ("PS5_PGO", "PS5_VK_PGO", "PS5_ORDER", "RADV_ARCHIVE", "PS5_QSSR_PRX"):
            value = env.get(name)
            if value and not (name in ("PS5_PGO", "PS5_VK_PGO") and value == "gen"):
                path = Path(value).expanduser().resolve()
                inputs.append((name, path))
                env[name] = str(path)
        env.update(PS5_DEPS=str(deps), PS5_FRAMEGEN=args.framegen, OOT_WORK=str(work / "lift"),
                   PS5_BUILD_DIR=str(build_dir))
        env.pop("PS5_PROGRAM_BANK", None)
        if not args.check:
            game = nup_file(args.nup or args.game)
            inputs.append(("--nup", game))
        for label, path in inputs:
            protect_input(label, path, managed)
        destination = protect_output(out, managed, inputs)
        python, tools = preflight(deps, args.framegen, pack, windows, env, managed + [destination])
        startup, menu = profile_text(args.profile)
        print(f"Build setup ready: profile {PROFILES[args.profile]}, frame generation built in: {args.framegen}, "
              f"dependencies at {deps}")
        qssr = ()
        if env.get("PS5_QSSR_PRX"):   # (the console's own upscaler module beside the game: off unless its file is named)
            assets = runpy.run_path(str(ROOT / "ps5/qssr_assets.py"))
            module = assets["read_prx"](env["PS5_QSSR_PRX"])
            print(f"QSSR module: {env['PS5_QSSR_PRX']}: {assets['described'](module)}")
            if module["problem"]:   # (the build goes on without it)
                del env["PS5_QSSR_PRX"]
            else:
                qssr = (assets["PRX_NAME"],)
        if args.check:
            return 0
        if windows and not env.get("PS5_PREPARED_CACHE"):
            raise ValueError("native Windows builds need --prepared-cache DIR; prepare shaders on Linux/WSL first")
        ensure_build_destination(destination)
        if windows:
            command = [python, "-I", "-B", "-u", ROOT / "ps5/win_build.py", game, "--tools", tools,
                       "--log", ROOT / "build.log"]
        else:
            command = ["bash", ROOT / "ps5/build_linux.sh", game]
        if args.jobs is not None:
            command.extend(("--jobs", str(args.jobs)))
        if args.skip_hash_check:
            command.append("--skip-hash-check")
        with build_lock():
            out.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=f".{TITLE_ID}-build-", dir=out) as stage:
                env["PS5_DIST"] = stage
                startup_path = Path(stage) / "startup-profile.txt"
                startup_path.write_bytes(startup)
                env["PS5_STARTUP_PROFILE"] = str(startup_path)
                result = subprocess.run(command, cwd=ROOT, env=env)
                if result.returncode:
                    return result.returncode if result.returncode > 0 else 128 - result.returncode
                app = Path(stage) / TITLE_ID
                required = ("eboot.bin", "image.bin", "hyrule_shaders.bin", "sce_sys/param.json", "sce_module/libc.prx",
                            "loading/logo.rgba", "prepared/completion.json", "prepared/programs.manifest",
                            "prepared/hyrule_programs.zst.bin", "prepared/hyrule_programs.zst.idx",
                            "prepared/hyrule_programs.meta.bin", "prepared/hyrule_programs.meta.idx",
                            "prepared/driver.manifest", "prepared/driver.manifest.json", "prepared/known_states.bin",
                            "prepared/hyrule_driver.pack", "prepared/hyrule_driver.pack.idx",
                            "prepared/records.manifest", "prepared/hyrule_programs.records.sha256",
                            "prepared/hyrule_driver.records.sha256", "prepared/hyrule_start_list.bin") + {
                    "none": (), "lossless": ("lossless.spvpack",), "mihawkgen": ("framegen/network.fgw",)}[args.framegen] + qssr
                for name in required:
                    if not (app / name).is_file():
                        raise ValueError(f"build worker did not stage {name}")
                (app / "hyrule_env.txt").write_bytes(startup)
                (app / "hyrule_options.ini").write_bytes(menu)
                if args.profile != "ps5":   # (that one chooses in the menu; else to switch on the console: copy a pair over the two files above)
                    (app / "profiles").mkdir(exist_ok=True)
                    for stem in PROFILES.values():
                        for suffix in (".txt", ".ini"):
                            shutil.copyfile(ROOT / "PREMADE-PROFILES" / (stem + suffix), app / "profiles" / (stem + suffix))
                publish_title(app, destination)
        print(f"Built {destination}\nSee docs/installing.md for console setup. Keep the title and game data private.")
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"build: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
