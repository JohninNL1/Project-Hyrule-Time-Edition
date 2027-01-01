"""Exercise the shared PS5 build entry point without the PS5 toolchain or a game dump."""

import hashlib
import importlib.util
import ntpath
import os
import re
import runpy
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PACK_BYTES = b"fixture-only pack"


def run_cli(root, *args, env=None):
    return subprocess.run(
        ["bash", str(root / "build.sh"), *map(str, args)],
        cwd=root.parent,
        env=env,
        capture_output=True,
        text=True,
    )


@unittest.skipUnless(sys.platform == "linux", "runs the Linux shell entry point")
class BuildTitleTest(unittest.TestCase):
    def test_public_help_lists_setup_without_a_game(self):
        result = run_cli(ROOT, "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for option in ("--check", "--deps", "--framegen", "--profile", "--lossless-pack", "--out", "--prepared-cache"):
            self.assertIn(option, result.stdout)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "build checkout"
        self.root.mkdir()
        shutil.copy(ROOT / "build.sh", self.root)
        (self.root / "ps5").mkdir()
        for filename in ("build_title.py", "lossless_assets.py", "qssr_assets.py"):
            source = ROOT / "ps5" / filename
            if source.is_file():
                shutil.copy(source, self.root / "ps5")
        for directory in ("PREMADE-PROFILES", "ps5/profiles", "title", "gpu/vk", "work"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / "gpu/vk/shaders/fsr1", self.root / "gpu/vk/shaders/fsr1")
        for filename in ("hyrule_env.txt", "hyrule_options.ini"):
            shutil.copy(ROOT / "title" / filename, self.root / "title")
        for profile in (ROOT / "PREMADE-PROFILES").glob("*.*"):
            shutil.copy(profile, self.root / "PREMADE-PROFILES")
        for name in ("vk.profdata", "hot_funcs_hyrule_v3.txt"):
            (self.root / "ps5/profiles" / name).write_bytes(b"fixture")
        digest = hashlib.sha256(PACK_BYTES).hexdigest()
        (self.root / "gpu/vk/lossless_pack.h").write_text(
            f'pack_bytes = {len(PACK_BYTES)};\npack_sha256[] = "{digest}";\n', encoding="utf-8"
        )
        self.game = self.root / "my own game.NUP"
        self.pack = self.root / "my own file.spvpack"
        self.pack.write_bytes(PACK_BYTES)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("PS5_")}
        self.env.pop("RADV_ARCHIVE", None)
        self.deps = self.root / "provisioned dependencies"

    def provision(self):
        # Stub the cross-compilation boundary. Build planning, preflight, real pack validation,
        # Python subprocess argument handling, profile writes, and final directory replacement still run.
        paths = (
            "llvm/bin/clang", "llvm/bin/ld.lld", "llvm/bin/llvm-config", "ps5-payload-sdk/bin/prospero-lld",
            "llvm/bin/llvm-ar", "llvm/bin/llvm-nm", "llvm/bin/llvm-objcopy", "llvm/bin/clang++",
            "ps5-payload-sdk/bin/llvm-ar", "ps5-payload-sdk/bin/llvm-nm", "ps5-payload-sdk/bin/llvm-objcopy",
            "ps5-payload-sdk/bin/prospero-llvm-config", "ps5-payload-sdk/ldscripts/elf_x86_64.x",
            "ps5-payload-sdk/target/include/c++/v1/vector", "ps5-payload-sdk/target/lib/libps5platform.a",
            "ps5-payload-sdk/target/lib/libc++.a", "ps5-payload-sdk/target/lib/libc++abi.a",
            "ps5-payload-sdk/target/lib/libunwind.a", "PS5_Vulkan/tools/radv-link.sh",
            "PS5_Vulkan/tooling/prospero-clang18", "PS5_Vulkan/tooling/native/app_crt.cpp",
            "PS5_Vulkan/tooling/native/app-symbols.map", "PS5_Vulkan/build/host/ps5-native-tool",
            "PS5_Vulkan/tooling/psbc/ps5-pie-unwind.ld",
            "PS5_Vulkan/vendor/ps5/sdk/stubs/agc_canary_link_stub.c",
            "PS5_Vulkan/vendor/ps5/sdk/stubs/agc_driver_canary_link_stub.c",
            "PS5_Vulkan/.deps/native/radv-release/lib/libvulkan_radeon.ps5.a",
            "PS5_Vulkan/runtime/libc.prx", "PS5_Vulkan/runtime/libc.prx.sha256", "ffmpeg/include/libavcodec/avcodec.h",
            "ffmpeg/include/libswscale/swscale.h",
            "ffmpeg/lib/libavcodec.a", "ffmpeg/lib/libdav1d.a", "ffmpeg/lib/libavutil.a", "ffmpeg/lib/libswscale.a",
            "zstd/include/zstd.h", "zstd/lib/libzstd.a", "cpm/vulkanheaders/v1.4.345/include/vulkan/vulkan.h",
            "cpm/vulkanheaders/v1.4.345/include/vulkan/vulkan_core.h",
            "cpm/spirv-headers/vulkan-sdk-1.4.341.0/include/spirv/unified1/spirv.hpp",
            "cpm/vulkanmemoryallocator/v3.3.0/include/vk_mem_alloc.h", "python/bin/python3",
        )
        for path in paths:
            file = self.deps / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            file.chmod(0o755)
        clang = self.deps / "llvm/bin/clang"
        clang.write_text('''#!/bin/sh
case "$1" in
    --version) echo 'clang version 18.1.8' ;;
    --print-resource-dir) printf '%s/../resources\n' "$(dirname -- "$0")" ;;
    *) exit 2 ;;
esac
''', encoding="utf-8")
        (self.deps / "llvm/bin/ld.lld").write_text("#!/bin/sh\necho 'LLD 18.1.8'\n", encoding="utf-8")
        (self.deps / "llvm/bin/llvm-config").write_text("#!/bin/sh\necho 18.1.8\n", encoding="utf-8")
        (self.deps / "ps5-payload-sdk/bin/prospero-llvm-config").write_text(
            '#!/bin/sh\nexec "$LLVM_CONFIG" "$@"\n', encoding="utf-8"
        )
        (self.deps / "ps5-payload-sdk/bin/prospero-lld").write_text(
            '#!/bin/sh\nexec "${LLVM_CONFIG%/*}/ld.lld" "$@"\n', encoding="utf-8"
        )
        builtins = self.deps / "llvm/resources/lib/linux/libclang_rt.builtins-x86_64.a"
        builtins.parent.mkdir(parents=True)
        builtins.touch()
        runtime = self.deps / "PS5_Vulkan/runtime"
        digest = hashlib.sha256((runtime / "libc.prx").read_bytes()).hexdigest()
        (runtime / "libc.prx.sha256").write_text(f"{digest}  libc.prx\n", encoding="utf-8")
        for path in ("fg_common.cpp", "fg_vulkan.cpp", "fg_neural.cpp", "fg_splat.cpp"):
            file = self.deps / "PS5_MihawkGen/framegen/src" / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        framegen = self.deps / "PS5_MihawkGen/framegen"
        (framegen / "include").mkdir()
        (framegen / "include/framegen.h").touch()
        for name in ("fg_neural.h", "fg_splat.h"):
            (framegen / "src" / name).touch()
        (framegen / "src/shaders").mkdir()
        for name in ("blend", "mvwarp", "repeat", "nn_conv", "nn_downsample", "nn_field", "nn_final", "nn_motion",
                     "nn_pool", "nn_prep", "nn_static", "nn_tiles", "nn_update", "sp_clear", "sp_depth", "sp_down",
                     "sp_fill", "sp_final", "sp_gather", "sp_up", "sp_vec"):
            (framegen / "src/shaders" / f"{name}.comp.h").touch()
        (framegen / "models").mkdir()
        (framegen / "models/network.fgw").write_bytes(b"network")
        (self.root / "ps5/build_linux.sh").write_text(
            r'''set -eu
[ "$2" = --jobs ] && [ "$3" = 2 ]
printf '%s' "$1" > work/game-observed
printf '%s' "$PS5_DEPS" > work/deps-observed
[ -f work/lift-marker ]
if [ -f work/fail-worker ]; then exit 23; fi
app="$PS5_DIST/PPSA93339"
mkdir -p "$app/sce_sys" "$app/sce_module"
mkdir -p "$app/loading" "$app/prepared"
touch "$app/loading/logo.rgba"
for file in completion.json programs.manifest hyrule_programs.zst.bin hyrule_programs.zst.idx hyrule_programs.meta.bin hyrule_programs.meta.idx driver.manifest driver.manifest.json known_states.bin hyrule_driver.pack hyrule_driver.pack.idx records.manifest hyrule_programs.records.sha256 hyrule_driver.records.sha256 hyrule_start_list.bin; do
    touch "$app/prepared/$file"
done
touch "$app/eboot.bin" "$app/image.bin" "$app/hyrule_shaders.bin" "$app/sce_sys/param.json" "$app/sce_module/libc.prx"
if [ "$PS5_FRAMEGEN" = lossless ]; then
    cp "$PS5_LOSSLESS_PACK" "$app/lossless.spvpack"
elif [ "$PS5_FRAMEGEN" = mihawkgen ]; then
    mkdir "$app/framegen"
    cp "$PS5_DEPS/PS5_MihawkGen/framegen/models/network.fgw" "$app/framegen/network.fgw"
fi
''', encoding="utf-8"
        )
        (self.root / "work/lift-marker").write_text("existing lift", encoding="utf-8")

    def run_build(self, *args):
        return run_cli(self.root, *args, env=self.env)

    def test_check_reports_missing_dependency_files_without_reading_a_game(self):
        result = self.run_build("--check", "--deps", self.deps, "--lossless-pack", self.pack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("clang", result.stderr)
        self.assertIn(str(self.deps), result.stderr)
        self.assertNotIn("no game file", result.stderr)
        self.assertFalse((self.root / "work/game-observed").exists())

    def test_check_succeeds_without_reading_a_game_or_building(self):
        self.provision()
        self.env.update(PS5_DEPS=str(self.deps), PS5_LOSSLESS_PACK=str(self.pack))
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "work/game-observed").exists())
        self.assertFalse((self.root / "dist").exists())

    def test_missing_or_wrong_pack_blocks_the_build_before_lifting(self):
        self.provision()
        self.game.touch()
        for path in (self.root / "absent.spvpack", self.pack):
            with self.subTest(path=path):
                if path.exists():
                    path.write_bytes(b"not the pinned file")
                result = self.run_build(self.game, "--deps", self.deps, "--lossless-pack", path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Lossless", result.stderr)
                self.assertFalse((self.root / "work/game-observed").exists())

    def qssr_module(self):
        """A stand-in for the console's module; the worker stages it as ps5/build.py does"""
        worker = self.root / "ps5/build_linux.sh"
        worker.write_text(worker.read_text(encoding="utf-8") + r'''
if [ -n "${PS5_QSSR_PRX:-}" ] && [ ! -f work/forget-qssr ]; then mkdir "$app/psml"; cp "$PS5_QSSR_PRX" "$app/psml/libScePsmlMfsr2b.prx"; fi
''', encoding="utf-8")
        module = self.root.parent / "shipped module.prx"
        module.write_bytes(runpy.run_path(str(ROOT / "tests/test_ps5_qssr_package.py"))["module"]() + bytes(12))   # (with a packager's padding)
        return module

    def test_the_qssr_module_is_in_the_title_only_when_asked_for(self):
        self.provision()
        self.game.touch()
        module = self.qssr_module()
        placed = self.root / "dist/project-hyrule/PPSA93339/psml"
        result = self.run_build("--jobs", "2", "--deps", self.deps)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(placed.exists())
        self.env["PS5_QSSR_PRX"] = os.path.relpath(module, self.root.parent)   # (named from the folder the build is started in)
        result = self.run_build("--jobs", "2", "--deps", self.deps)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((placed / "libScePsmlMfsr2b.prx").read_bytes(), module.read_bytes())
        self.assertIn("QSSR module", result.stdout)
        (self.root / "work/forget-qssr").touch()
        result = self.run_build("--jobs", "2", "--deps", self.deps)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("psml/libScePsmlMfsr2b.prx", result.stderr)

    def test_a_missing_qssr_module_stops_the_build_before_lifting(self):
        self.provision()
        self.game.touch()
        self.env["PS5_QSSR_PRX"] = str(self.root / "absent.prx")
        for args in ((self.game,), ("--check",)):
            with self.subTest(args=args):
                result = self.run_build(*args, "--deps", self.deps)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("QSSR", result.stderr)
                self.assertFalse((self.root / "work/game-observed").exists())

    def test_another_file_than_the_qssr_module_is_left_out_and_said(self):
        self.provision()
        self.game.touch()
        module = self.qssr_module()
        module.write_bytes(b"\x7fELF another file")
        self.env["PS5_QSSR_PRX"] = str(module)
        result = self.run_build("--jobs", "2", "--deps", self.deps)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, "QSSR module: .*not used: .*FSR 4")
        self.assertFalse((self.root / "dist/project-hyrule/PPSA93339/psml").exists())

    def test_ambiguous_nup_requires_explicit_path(self):
        self.provision()
        self.game.touch()
        (self.root / "another.nup").touch()
        result = self.run_build("--deps", self.deps, "--lossless-pack", self.pack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("more than one .nup", result.stderr)
        self.assertFalse((self.root / "work/game-observed").exists())

    def test_default_profile_leaves_the_picture_to_the_menu(self):
        self.provision()
        self.game.touch()
        result = self.run_build("--jobs", "2", "--deps", self.deps)
        self.assertEqual(result.returncode, 0, result.stderr)
        app = self.root / "dist/project-hyrule/PPSA93339"
        self.assertEqual((app / "hyrule_env.txt").read_bytes(), (ROOT / "PREMADE-PROFILES/PS5.txt").read_bytes())
        self.assertEqual((app / "hyrule_options.ini").read_bytes(), (ROOT / "PREMADE-PROFILES/PS5.ini").read_bytes())
        self.assertFalse((app / "profiles").exists())   # (nothing to copy by hand)

    def test_a_fixed_4k_profile_is_staged_with_the_others_and_without_frame_generation(self):
        self.provision()
        self.game.touch()
        result = self.run_build("--jobs", "2", "--deps", self.deps, "--profile", "4k30")
        self.assertEqual(result.returncode, 0, result.stderr)
        app = self.root / "dist/project-hyrule/PPSA93339"
        env = (app / "hyrule_env.txt").read_text()
        self.assertIn("HOS_OUTPUT_RES=1920x1080", env)
        self.assertIn("HOS_OPTIONS_PROFILE=4k-fsr1-30", env)
        self.assertIn("RX_VK_FRAMEGEN=0", env)
        self.assertIn("output_res=1920x1080", (app / "hyrule_options.ini").read_text())
        self.assertFalse((app / "lossless.spvpack").exists())
        self.assertFalse((app / "framegen").exists())
        for name in ("4K-FSR1-30.txt", "4K-FSR1-30.ini", "1080P-FSR1-60.txt", "1080P-FSR1-60.ini", "1080P-FSR4-60.txt", "1080P-FSR4-60.ini"):
            self.assertEqual((app / "profiles" / name).read_bytes(), (ROOT / "PREMADE-PROFILES" / name).read_bytes())
        self.assertEqual((self.root / "work/game-observed").read_text(), str(self.game))
        self.assertEqual((self.root / "work/deps-observed").read_text(), str(self.deps))

    def test_switch_backend_keeps_previous_title_and_reuses_work(self):
        self.provision()
        self.game.touch()
        (self.root / "a second game.nup").touch()
        external_game = self.root.parent / "external game folder" / "my own game.nup"
        external_game.parent.mkdir()
        external_game.touch()
        out = self.root.parent / "other output folder"
        app = out / "PPSA93339"
        args = ("--nup", external_game, "--out", out, "--jobs", "2", "--deps", self.deps, "--profile", "1080p60")
        lossless = self.run_build(*args, "--lossless-pack", self.pack)
        self.assertEqual(lossless.returncode, 0, lossless.stderr)
        self.assertIn("HOS_OPTIONS_PROFILE=1080p-fsr1-60", (app / "hyrule_env.txt").read_text())
        self.assertIn("output_res=1280x720", (app / "hyrule_options.ini").read_text())
        self.assertEqual((self.root / "work/game-observed").read_text(), str(external_game))
        (app / "cache").mkdir()
        (app / "cache/cached-programs").write_bytes(b"old bank")
        legacy = self.run_build(*args, "--framegen", "mihawkgen")
        self.assertEqual(legacy.returncode, 0, legacy.stderr)
        self.assertEqual((app / "framegen/network.fgw").read_bytes(), b"network")
        self.assertFalse((app / "lossless.spvpack").exists())
        self.assertFalse((app / "cache").exists())
        self.assertIn("RX_VK_FRAMEGEN=0", (app / "hyrule_env.txt").read_text())
        self.assertIn("HOS_OPTIONS_PROFILE=1080p-fsr1-60", (app / "hyrule_env.txt").read_text())
        self.assertIn("output_res=1280x720", (app / "hyrule_options.ini").read_text())
        self.assertEqual((self.root / "work/lift-marker").read_text(), "existing lift")
        (backup,) = out.glob(".PPSA93339-previous-*/PPSA93339")
        self.assertEqual((backup / "cache/cached-programs").read_bytes(), b"old bank")
        self.assertEqual((backup / "lossless.spvpack").read_bytes(), PACK_BYTES)

    def test_clean_checkout_reports_missing_native_cxx_compiler(self):
        self.provision()
        (self.deps / "llvm/bin/clang++").unlink()
        host_bin = self.root / "host tools"
        host_bin.mkdir()
        commands = ("bash", "dirname", "tar", "sha256sum", "awk", "sed", "sort", "comm", "find", "cp", "realpath", "readlink", "stat", "nproc")
        for name in commands:
            (host_bin / name).symlink_to(shutil.which(name))
        (host_bin / "python3").symlink_to(sys.executable)
        self.env["PATH"] = str(host_bin)
        self.env["EMSDK"] = str(self.root / "no emsdk")
        result = self.run_build("--check", "--deps", self.deps, "--lossless-pack", self.pack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("clang++", result.stderr)

    def test_check_requires_sdk_wrappers_and_mihawkgen_headers(self):
        self.provision()
        paths = ("ps5-payload-sdk/bin/prospero-llvm-config", "ps5-payload-sdk/ldscripts/elf_x86_64.x",
                 "PS5_MihawkGen/framegen/include/framegen.h", "PS5_MihawkGen/framegen/src/shaders/nn_tiles.comp.h")
        for name in paths:
            with self.subTest(name=name):
                file = self.deps / name
                saved = file.with_name(file.name + ".saved")
                file.rename(saved)
                result = self.run_build("--check", "--deps", self.deps, "--framegen", "mihawkgen")
                saved.rename(file)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
                self.assertFalse((self.root / "work/game-observed").exists())

    def test_check_rejects_an_older_lld_even_when_llvm_config_matches(self):
        self.provision()
        (self.deps / "llvm/bin/ld.lld").write_text("#!/bin/sh\necho 'LLD 17.0.0'\n", encoding="utf-8")
        result = self.run_build("--check", "--deps", self.deps, "--lossless-pack", self.pack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lld", result.stderr)

    def test_output_with_owner_game_or_saves_is_rejected_before_building(self):
        self.provision()
        self.game.touch()
        out = self.root / "existing output"
        app = out / "PPSA93339"
        app.mkdir(parents=True)
        for name in ("oot.nup", "user"):
            with self.subTest(name=name):
                owned = app / name
                owned.write_bytes(b"my data")
                result = self.run_build(self.game, "--jobs", "2", "--deps", self.deps,
                                        "--lossless-pack", self.pack, "--out", out)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("contains game data or saves", result.stderr)
                self.assertEqual(owned.read_bytes(), b"my data")
                self.assertFalse((self.root / "work/game-observed").exists())
                owned.unlink()

    def test_worker_rejects_game_paths_resolving_into_generated_work(self):
        self.provision()
        scratch = self.root / "work/game"
        scratch.mkdir()
        game = scratch / "owner.nup"
        game.write_bytes(b"my game dump")
        self.game.symlink_to(game)
        for game_args in (("--nup", game), ()):
            with self.subTest(game_args=game_args):
                result = self.run_build(*game_args, "--jobs", "2", "--deps", self.deps, "--lossless-pack", self.pack)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("generated build path", result.stderr)
                self.assertEqual(game.read_bytes(), b"my game dump")
                self.assertFalse((self.root / "work/game-observed").exists())

    def test_worker_rejects_expendable_pack_profile_and_dependencies(self):
        self.provision()
        self.game.touch()
        pack = self.root / "work/assets/private.spvpack"
        profile = self.root / "work/romfs/owner.profdata"
        moved_deps = self.root / "work/romfs-extract/deps"
        for path in (pack, profile, moved_deps):
            path.parent.mkdir(parents=True, exist_ok=True)
        pack.write_bytes(PACK_BYTES)
        profile.write_bytes(b"owner profile")
        shutil.copytree(self.deps, moved_deps)
        for option, deps, pack_input, extra_env in (
            ("--lossless-pack", self.deps, pack, {}),
            ("--deps", moved_deps, self.pack, {}),
            ("PS5_PGO", self.deps, self.pack, {"PS5_PGO": str(profile)}),
        ):
            with self.subTest(option=option):
                result = run_cli(self.root, self.game, "--jobs", "2", "--deps", deps, "--lossless-pack", pack_input,
                                 env={**self.env, **extra_env})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(option, result.stderr)
                self.assertIn("generated build path", result.stderr)
                self.assertFalse((self.root / "work/game-observed").exists())
        self.assertEqual(pack.read_bytes(), PACK_BYTES)
        self.assertEqual(profile.read_bytes(), b"owner profile")
        moved_clang = moved_deps / "llvm/bin/clang"
        self.assertTrue(moved_clang.is_file())
        clang = self.deps / "llvm/bin/clang"
        clang.unlink()
        clang.symlink_to(moved_clang)
        result = self.run_build(self.game, "--jobs", "2", "--deps", self.deps, "--lossless-pack", self.pack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dependency input", result.stderr)
        self.assertIn("generated build path", result.stderr)
        self.assertFalse((self.root / "work/game-observed").exists())

    def test_worker_rejects_overlapping_output_and_managed_subtrees(self):
        self.provision()
        self.game.touch()
        nested_out = self.root / "work/assets/prior output"
        outer_out = self.root / "prior output"
        (outer_out / "PPSA93339/managed build path").mkdir(parents=True)
        nested_out.mkdir(parents=True)
        for output, extra_env in (
            (nested_out, {}),
            (outer_out, {"PS5_BUILD_DIR": str(outer_out / "PPSA93339/managed build path")}),
        ):
            with self.subTest(output=output):
                result = run_cli(self.root, self.game, "--jobs", "2", "--deps", self.deps, "--lossless-pack", self.pack,
                                 "--out", output, env={**self.env, **extra_env})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--out", result.stderr)
                self.assertIn("generated build path", result.stderr)
                self.assertFalse((self.root / "work/game-observed").exists())

    def test_linux_worker_reuses_validated_inputs_and_stages_only_at_requested_output(self):
        self.provision()
        shutil.copy(ROOT / "ps5/build_linux.sh", self.root / "ps5")
        self.game.write_bytes(b"not a real NUP")
        game_stat = self.game.stat()
        mark = f"{game_stat.st_size} {int(game_stat.st_mtime)} {self.game}"
        lift_sources = ("nx2/lift.py", "nx2/cmpflags.py", "nx2/fastvec.py", "nx2/guest_locals.py", "nx2/vecfp.py",
                        "nx2/fastfp.py", "nx2/fpxkeep.py", "nx2/ran_funcs.txt", "nx2/oot_site_fixes.py", "nx2/oot_patches.py", "nx2/split_hot.py",
                        "ps5/profiles/hot_funcs_hyrule_v3.txt")
        (self.root / "nx2").mkdir()
        for name in lift_sources[:-1]:
            (self.root / name).write_bytes(b"fixture source")
        hashes = "".join(f"{hashlib.sha256((self.root / name).read_bytes()).hexdigest()}  {name}\n"
                         for name in lift_sources)
        lift_hash = hashlib.sha256(hashes.encode()).hexdigest()[:16]
        markers = {
            "work/.nup-checked": mark + "\n",
            "work/lift/.done": f"{mark} {lift_hash}\n",
            "work/lift/sa/gen/a64_table.c": "existing lift C",
            "work/lift/sa/image/image.bin": "existing lift image",
            "work/assets/.done": mark + " fixture-stamp\n",
            "work/assets/hyrule_shaders.bin": "existing seed",
            "work/assets/prompts/Common.bntx": "the game's textures",
            "work/assets/prompts/ps5/textures.bin": "the buttons' blocks",
            "work/assets/prompts/ps5/Common.bntx.zs": "finished textures",
            "dist/PPSA93339/eboot.bin": "legacy binary",
        }
        for name, value in markers.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding="utf-8")
        (self.root / "title/mods").mkdir()
        (self.deps / "python/bin/python3").write_text(
            r"""#!/bin/sh
set -eu
case "$*" in
    *'import capstone'*) exit 0 ;;
    *'nx2/prompt_assets.py --stamp') echo fixture-stamp; exit 0 ;;
    *'nx2/nup.py'*' --only romfs '*) mkdir -p work/romfs-extract/game/romfs; exit 0 ;;
    *'nx2/link_arms.py --game '*' --assets '*) printf 'his arms' > work/assets/hyrule_arms.bin; exit 0 ;;
    *'nx2/prompt_assets.py --romfs '*' --fixed ps5') mkdir -p work/assets/prompts/ps5; printf 'drawn again' > work/assets/prompts/ps5/Common.bntx.zs; exit 0 ;;
    *'ps5/prepare_cache.py'*) printf '%s\n' "$PS5_DIST/fixture-prepared" > work/logs/prepared-cache.path; exit 0 ;;
    *'ps5/prepared_cache.py'*) exit 0 ;;
    *'ps5/build.py'*) ;;
    *'nx2/start_list.py'*) for list; do :; done; touch "$list/hyrule_start_list.bin"; exit ;;
    *) printf 'unexpected extraction step: %s\n' "$*"; exit 23 ;;
esac
[ -z "${PS5_PROGRAM_BANK:-}" ]
app="$PS5_DIST/PPSA93339"
mkdir -p "$app/sce_sys" "$app/sce_module"
mkdir -p "$app/loading" "$app/prepared"
touch "$app/loading/logo.rgba"
for file in completion.json programs.manifest hyrule_programs.zst.bin hyrule_programs.zst.idx hyrule_programs.meta.bin hyrule_programs.meta.idx driver.manifest driver.manifest.json known_states.bin hyrule_driver.pack hyrule_driver.pack.idx records.manifest hyrule_programs.records.sha256 hyrule_driver.records.sha256; do
    touch "$app/prepared/$file"
done
touch "$app/eboot.bin" "$app/image.bin" "$app/sce_sys/param.json" "$app/sce_module/libc.prx"
cp "$PS5_LOSSLESS_PACK" "$app/lossless.spvpack"
""", encoding="utf-8"
        )
        self.env["PS5_PROGRAM_BANK"] = str(self.root / "obsolete bank")
        out = self.root / "new output"
        result = self.run_build(self.game, "--jobs", "2", "--deps", self.deps, "--lossless-pack", self.pack, "--out", out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("checked already", result.stdout)
        self.assertEqual(result.stdout.count("done already, from this file"), 2)
        self.assertEqual((out / "PPSA93339/hyrule_shaders.bin").read_text(), "existing seed")
        for name, value in markers.items():
            self.assertEqual((self.root / name).read_text(), value)
        self.assertEqual((out / "PPSA93339/hyrule_arms.bin").read_text(), "his arms")
        prompts = out / "PPSA93339/prompts"   # (the finished pictures alone, not what a PC makes them from)
        self.assertEqual([str(f.relative_to(prompts)) for f in prompts.rglob("*") if f.is_file()], ["ps5/Common.bntx.zs"])
        # pictures drawn by an older version: they are made again, the shader list stays (the stand-in knows no step that makes one)
        (self.root / "work/assets/.done").write_text(mark + "\n")
        result = self.run_build(self.game, "--jobs", "2", "--deps", self.deps, "--lossless-pack", self.pack, "--out", out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("done already, from this file"), 1)
        self.assertEqual((prompts / "ps5/Common.bntx.zs").read_text(), "drawn again")
        self.assertEqual((out / "PPSA93339/hyrule_shaders.bin").read_text(), "existing seed")
        self.assertEqual((self.root / "work/assets/.done").read_text(), mark + " fixture-stamp\n")
        self.assertFalse((self.root / "work/romfs").exists())

    def test_worker_missing_record_integrity_metadata_is_not_published(self):
        self.provision()
        self.game.touch()
        worker = self.root / "ps5/build_linux.sh"
        complete = worker.read_text()
        for name in ("records.manifest", "hyrule_programs.records.sha256", "hyrule_driver.records.sha256", "hyrule_start_list.bin"):
            with self.subTest(name=name):
                worker.write_text(complete.replace(" " + name, ""))
                out = self.root / ("missing-" + name)
                result = self.run_build(self.game, "--jobs", "2", "--deps", self.deps,
                                        "--lossless-pack", self.pack, "--out", out)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("prepared/" + name, result.stderr)
                self.assertFalse((out / "PPSA93339").exists())

    def test_worker_failure_is_returned_and_leaves_prior_title_intact(self):
        self.provision()
        self.game.touch()
        (self.root / "work/fail-worker").touch()
        out = self.root / "existing output"
        app = out / "PPSA93339"
        app.mkdir(parents=True)
        (app / "eboot.bin").write_bytes(b"existing binary")
        result = self.run_build(self.game, "--jobs", "2", "--deps", self.deps, "--lossless-pack", self.pack, "--out", out)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual((app / "eboot.bin").read_bytes(), b"existing binary")
        self.assertEqual(list(out.iterdir()), [app])


class WindowsCompilePathTest(unittest.TestCase):
    def test_external_source_on_another_drive_reaches_compiler_as_absolute_path(self):
        spec = importlib.util.spec_from_file_location("ps5_build_driver", ROOT / "ps5/build.py")
        compiler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(compiler)
        external = r"D:\PS5 dependencies\PS5_MihawkGen\framegen\src\fg_common.cpp"
        checkout = r"C:\Project Hyrule checkout"
        windows_os = SimpleNamespace(**{**vars(os), "path": ntpath, "sep": "\\"})

        def compile_fixture(command, **options):
            self.assertEqual(options["cwd"], checkout)
            self.assertEqual(command[command.index("-c") + 1], external)
            Path(command[command.index("-o") + 1]).write_bytes(b"object")
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as temp:
            output = str(Path(temp) / "mihawk.o")
            with patch.object(compiler, "os", windows_os), patch.object(compiler, "ROOT", checkout), \
                    patch.object(compiler, "key_of", return_value="fixture-key"), \
                    patch.object(compiler, "cc_wrapper", return_value=["clang"]), \
                    patch.object(compiler, "subprocess", SimpleNamespace(run=compile_fixture)):
                self.assertEqual(compiler.in_tree(checkout + r"\gpu\vk\vk_framegen.cpp"), "gpu/vk/vk_framegen.cpp")
                try:
                    compiled, error, _ = compiler.compile_one((external, output, [], "digest"))
                except ValueError as failure:
                    self.fail(f"the compile must accept a dependency on another drive: {failure}")
                self.assertIsNone(error)
                self.assertEqual(compiled, external)


if __name__ == "__main__":
    unittest.main()
