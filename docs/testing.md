# Testing Project Hyrule

Run the focused standalone regressions on Linux or WSL from the repository root. The test scripts use the Python standard library and compile native fixtures where needed. Most tests use synthetic inputs and the full runner works without a game dump or a PS5.

```sh
python3 -I -B tests/run_regressions.py
```

`--jobs N` runs N tests at once. On a Mac, `./build-mac.sh tests` runs everything in the build's Linux container, with Mesa's software Vulkan driver and FFmpeg installed for that run only. It needs the dependencies of `./build-mac.sh deps`; the two tests that link the shader translator also need one earlier build. [Test container](../ps5/container/tests.sh)

The full runner expects these host dependencies.

| Dependency | Used by |
| --- | --- |
| `clang`, `clang++`, `gcc`, `g++`, `c++` | Native fixtures and translator compilation. The translator fixture uses C++23 with `g++`. |
| `pkg-config` and development libraries for `libavcodec`, `libavutil` and `libswscale` | Movie decode fixture. |
| `deps/cpm/vulkanheaders/v1.4.345/include`, `deps/cpm/vulkanmemoryallocator/v3.3.0/include` and SPIR-V headers under `deps/cpm/spirv-headers/<version>/include` | Renderer and translator fixtures. Provision these headers locally. |
| SPIRV-Tools `spirv-val`, `spirv-opt`, `spirv-dis` | SPIR-V validation and FSR1 shader inspection. |
| Vulkan loader `libvulkan.so.1` and a compatible Vulkan 1.3 ICD | Execution fixtures. FSR1 and Lossless select Mesa lavapipe's `/usr/share/vulkan/icd.d/lvp_icd.json` in their scripts. The writeback fixture needs buffer device addresses, maintenance4 and compute subgroup votes. |

Read each fixture's result to determine which paths executed. Lavapipe is a software Vulkan implementation. See [building](building.md) for the separate PS5 cross-build requirements.

## Build entry-point checks

The shared builder has a standalone standard-library suite that does not need a game or SDK. It tests dependency checks, spaced paths, profile/backend selection, incremental worker state and guarded output staging.

```sh
python3 -I -B tests/test_build_title.py
```

## The builder and the rules for this source

The builder for Windows and macOS has its own tests. They need only Go: a stand-in answers in Docker's place, so that a failed download, a step without memory, a Docker that stops and a full disk can be tried in seconds. They run on your own computer, not on GitHub. [`builder/release.py`](../builder/release.py) runs them before it makes the archives, and stops when one fails.

```sh
cd builder && go vet ./... && go test ./...
```

| Test | What it looks at |
| --- | --- |
| [`test_repository_clean.py`](../tests/test_repository_clean.py) | No game file, console module, original artwork or private detail is in the source; the title has its own name and pictures; the former name stands only in credits and origins; every link in the documentation leads somewhere. `builder/release.py` runs it first |
| [`test_container_scripts.py`](../tests/test_container_scripts.py) | The builder's part in the container: sources at one revision, downloads tried again, the early check of the game file, and how far the long steps are |

The full focused runner also includes this entry point. Its fixtures cover worker-managed path rejection, required toolchain files and Windows cross-drive source handling as well as ordinary builds and failures. They do not constitute a complete clean NUP build; real Linux and native Windows setup checks were run separately.

## Focused checks

Run individual scripts directly when changing one area. See each script for compiler overrides and fixture selection.

| Area | Command |
| --- | --- |
| PS5 display mode and guest windows | `python3 -I -B tests/test_ps5_display_mode.py` and `python3 -I -B tests/test_ps5_page_windows.py` |
| PS5 Pro PSSR policy, bridge, packet stream and VR gate | `python3 -I -B tests/test_ps5_pssr.py` |
| DualSense sample ABI and lifecycle | `python3 -I -B tests/test_ps5_motion.py` |
| DualSense and sound features | `python3 -I -B tests/test_ps5_surround.py`, and the same with `test_ps5_haptics.py`, `test_ps5_pad_feel.py`, `test_ps5_pad_speaker.py` and `test_ps5_microphone.py` |
| PS VR2 Sense controllers | `python3 -I -B tests/test_headset_hands.py` |
| First person inside the game: the fade, the sword in the hand, aiming, what is close | `python3 -I -B tests/test_headset_game.py` |
| The Button guide | `python3 -I -B tests/test_button_guide.py`. A folder as its argument: pictures of its pages |
| The pages for players: buttons, settings and messages as the title has them | `python3 -I -B tests/test_player_docs.py`. After a change of a button: `python3 docs/make_controls.py` |
| Link's arms at the player's hands | `python3 -I -B tests/test_headset_arms.py`, `tests/test_link_arms.py`. `HYRULE_ARMS_FILE=<hyrule_arms.bin>` adds the real game's |
| Motion filter and frozen-sensor rearm | `python3 -I -B tests/test_motion.py` and `python3 -I -B tests/test_gyro_rearm.py` |
| Texture preloading and persistence | `python3 -I -B tests/test_texture_ahead.py` |
| Sync table churn and liveness | `python3 -I -B tests/test_obj_table_bounded.py --cc clang` |
| Movie worker and lifecycle | `python3 -I -B tests/test_video_worker.py --cc clang` |
| Address-table coverage and binding | `python3 -I -B tests/test_global_table_coverage.py` and `python3 -I -B tests/test_global_table_binding.py` |
| Address-table shader emission and execution | `python3 -I -B tests/test_global_table_ir.py` |
| FSR1 runtime pixels and presentation transfer | `python3 -I -B tests/test_fsr1_runtime.py` |
| Game code: patches in place, float code, page marks | `python3 -I -B tests/test_lift_guard.py`, `python3 -I -B tests/test_scalarfp.py` (its C part needs an x86-64 system) and `python3 -I -B tests/test_mark_groups_locals.py` |
| Compiler profile carried over | `python3 -I -B tests/test_pgo_carry.py` (needs Clang 18) |
| Game and renderer overlap | `python3 -I -B tests/test_console_order.py` (needs the Vulkan headers) and `python3 -I -B tests/test_console_order_hooks.py` |
| Cold store, console memory under load | `python3 -I -B tests/test_ps5_cold_store.py` |
| FSR 4 room, frame generation rules, settings of each profile | `python3 -I -B tests/test_fsr4_room.py`, `python3 -I -B tests/test_framegen_rules.py` and `python3 -I -B tests/test_play_profiles.py` |
| Occlusion culling on the host | `python3 -I -B tests/test_oot_occ_raster.py` |
| Lossless public validation and failure paths | `python3 -I -B tests/test_lossless_pack.py` and `python3 -I -B tests/test_lossless_runtime.py` |

`tests/test_global_table_ir.py` compiles the real shader translator, validates the emitted SPIR-V and attempts the compute fixtures using the Linux Vulkan loader. It builds missing translator objects itself. A per-kernel unsupported-device result (exit 77) is a skip. The FSR1 runtime test compares Vulkan output against CPU references for scaling, sharpening and presentation encoding. Its SPIR-V inspection test reports a skip when `spirv-opt` or `spirv-dis` is unavailable. For writeback shader execution at the command line, pass the Vulkan header path and `--run`.

```sh
python3 -I -B tests/test_wb_diff_observations_gpu.py \
  --headers deps/cpm/vulkanheaders/v1.4.345/include --run
```

If you have the matching private Lossless pack, these test arguments add its module and interpolation checks. The public fixtures can run without the private pack. Keep the pack and any generated output in local storage.

```sh
python3 -I -B tests/test_lossless_pack.py --pack /path/to/lossless.spvpack
python3 -I -B tests/test_lossless_runtime.py --pack /path/to/lossless.spvpack
```

## Validation evidence

The December 3 integration run passed 46 standalone scripts. The global-table runner validated 17 emitted SPIR-V modules and executed four compute kernels through host Vulkan. The local package inspection passed. Additional local checks used privately prepared inputs, including the actual Lossless pack and a real shader translated by both PC frontends in all three table modes.

Host fixture results cover the paths and inputs exercised. For PS5 results, record the tested build and effective profile, then complete a matched cold and warm startup, scene, movie and controller comparison. [Runtime validation protocol](reviews/2026-12-03-runtime-performance-validation.md).

## Prepared startup and permissions

The runner also covers required PC-cache build/admission, portable program metadata, driver pack/index integrity, source/profile/known-state invalidation, loading painter health, native logo/spinner pixels and successful-producer handoff. The permissions fixture executes native, stdio, Win32 and C++ filesystem writes, including atomic publication, then checks access from another user. It also checks that failed admission preserves existing bytes and that selecting the data root performs no recursive scan.

`test_ps5_driver_cache.py` requires the provisioned pinned host driver compiler and executes a real serialized-cache cold roundtrip. These local compiler inputs are additional prerequisites beyond lavapipe. To inspect the final PS5 object or linked ELF for forbidden guest translator engines, run `python3 -I -B tests/test_ps5_no_translator.py --object PATH`. The full prepared seed and driver package are private owner-input integration checks, separate from the small public fixtures.

## Current shader-map certification

`test_prepared_selection_check.py` builds a native checker against the real host preparer's shared objects; provision those first with `python3 -I -B nx2/build_offline_bank.py --jobs 2`. `./build-mac.sh tests` prepares these objects and the host driver compiler itself and keeps them in its Docker volume: some minutes the first time, after that only what changed. Its fixtures execute canonical and strict selection, mesh/task stage remapping, constant/storage-buffer handle reconstruction, plain recipes, current map domains and incomplete-proof rejection. The capture-policy and runtime-admission tests retain default-off PS5 capture and exercise the actual bounded JSON/digest/policy gate. State-provenance tests authenticate the recipe source rather than treating every missing capture as a recipe.

Full owner-input certification produces `selection-coverage.json`, coverage schema 2. Release scope `map` requires every current map entry and variant domain, seed program, serialized record, driver entry, search twin, compute metadata completion and intentional substitution to pass. Every compute program that the global-table path can reach must also have a genuine search twin (`compute_search_expected == compute_search_checked`). `prepared_selection_check --self-test-compute-search` and `test_compute_search_cache.py` cover the base-only, aliased, failed, missing-driver and accepted cases, and the composition proof. Reconstructable historical matcher failures also block release. Historical evidence gaps are separately reported; they do not count as successful replays. The optional `all` native audit requires those historical replays as well. A `map-programs` preflight runs before driver preparation and cannot serve as a release certificate.

Standalone certification refreshes the incremental reader/translator objects before building its checker. Reusing an existing completed preparation workspace can add a missing or stale certificate without regenerating compatible GPU products. Supplied `--prepared-cache` bundles still require a complete current certificate. [Producer and proof validation](../ps5/selection_coverage.py), [Runtime policy admission](../gpu/vk/prepared_selection_policy.h).
