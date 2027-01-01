# Building Project Hyrule

## The builder (Windows and macOS)

Most people need only this. Download the builder from [Releases](https://github.com/JohninNL1/Project-Hyrule-Time-Edition/releases), put your `.nup` beside it and start it. The [README](../README.md#build-it) shows the steps. Its source is in [`builder/`](../builder), one Go program for both systems.

| Command | What it does |
| --- | --- |
| `hyrule-builder [GAME.nup]` | Builds the title. Without a name it takes the one `.nup` beside it, or asks for it |
| `hyrule-builder check` | Checks this computer, Docker and the files, and builds nothing |
| `hyrule-builder guide` | Shows how to install the finished title on the PS5 |
| `hyrule-builder clean` | Deletes the builder's work in Docker. The finished title stays |

| Option | What it does |
| --- | --- |
| `--qssr FILE` | Your own `libScePsmlMfsr2b.prx`: a dump or a backport, of any size. A PS5 Pro does not use it. A file of that name beside the builder or beside the game is found without this |
| `--out DIR` | Where the title goes. Otherwise the folder `PS5 title` beside the builder |
| `--yes` | Asks nothing: accepts what has to be installed, and Docker's terms. For a start without a person |
| `--jobs N`, `--memory GB` | At most so many files at once, and so much memory. Otherwise it chooses: half of the memory of a computer with 32 GB or less, 40 % of a larger one |

What it does, in this order:

1. **Checks.** Your game file is there and looks right, there is disk space and memory, and Docker runs. If Docker Desktop is missing, it asks once, downloads it from Docker, checks Docker's signature on it and installs it. On a Mac with an Apple chip, Docker has to use Rosetta; the builder switches that on if you allow it.
2. **Tools.** It gets [`johninnl/amdllpc`](https://hub.docker.com/r/johninnl/amdllpc) and makes the Linux image with the compilers ([Dockerfile](../ps5/container/Dockerfile)). All packages come from one fixed day of Ubuntu's archive, so that the driver is the same byte for byte everywhere.
3. **Your game file.** Every part of it that the build reads is compared with the hashes in the file itself. A wrong or damaged file is found now, not after hours.
4. **The renderer's shaders** are compiled for the PS5's graphics chip (gfx1013) with AMD's own compiler, from `johninnl/amdllpc`. This is a check. The title does not use what comes out, because the console's driver takes only programs of its own compiler. [`check-shaders.py`](../ps5/container/check-shaders.py)
5. **SDK, driver and libraries**, from source at fixed revisions. [`deps.sh`](../ps5/container/deps.sh)
6. **The title.** The game's program is translated and compiled, and every shader of the game is compiled with the compiler of the PS5's own driver. [`title.sh`](../ps5/container/title.sh)
7. **The result** is checked and put in its place. An `oot.nup` that you put in the folder before stays there.

Measured on 2026-12-31 on a Mac with 14 cores and 48 GB of memory, of which the build took 20 GB: 27 minutes for steps 1 to 5 with the two Docker images already downloaded, and about 2 and a half hours for the title. That is added up from two runs: the first was stopped in the shader step, and the second went on from there. Docker took 43 GB for the work and 5 GB for the images; the title is 17 GB without the game file. The builder has not done a whole build on Windows yet.

It is made to run alone. A download that fails is tried again. A step that runs out of memory is done again with fewer files at once. In the longest step, the shaders for the PS5, a few parts need 5 to 7 GB each: when memory gets short, the newest of them is ended and compiled again after the others. If the Mac gets short of memory, or another program fills the disk (less than 8 GB free), the build waits and goes on by itself. If Docker stops, it is started again. The computer does not go to sleep meanwhile. Finished work is kept in the Docker volume `project-hyrule-build`, so a build that was stopped goes on where it was. Everything is written to `hyrule-builder.log` beside the builder.

To make the release archives from the source: `python3 -I builder/release.py` on a Mac with Go. The tests: `go test ./...` in `builder/`.

## For developers

`./build.sh --help` on x86-64 Linux or WSL, `./build-mac.sh` on a Mac ([On a Mac](#on-a-mac)), or `build.cmd --help` in a Windows command prompt. These give all choices, and need the tools to be there already. They check the toolchain, build from your own game file and put the title folder `PPSA93339` in `dist/project-hyrule/`.

## Inputs

- Your own *The Legend of Zelda: Ocarina of Time* Switch 2 NUP, version **1.1.1**, title `0400486024DEC000`, update `131072`. A dump that keeps the update as a title of its own (`0400486024DEC800`) beside the game works too. The builder verifies the NUP metadata and hashes for the files it reads, then checks the hashes of the extracted program. Keep the checks enabled for a supported input. [NUP checker](../ps5/tools/check_nup.py)
- A prepared PS5 build bundle in `deps/`, or at a path specified by `--deps DIR` or `PS5_DEPS`. See the table below for the bundle layout. The entry points use Python 3 to run the preflight. The native Windows entry point can also start with the Python in `deps\windows\python\`. [Shared build entry point](../ps5/build_title.py)
- For Lossless frame generation, an owner-supplied native `lossless.spvpack` that matches the exact size and SHA-256 in the runtime header. Supply the path through `--lossless-pack FILE` or `PS5_LOSSLESS_PACK`. The project has no pack generation or download step. [Pack admission](../gpu/vk/lossless_pack.h), [Build-time validator](../ps5/lossless_assets.py)

| Required build input | Location or notes |
| --- | --- |
| Linux host tools | LLVM/Clang and lld in `deps/llvm/`, Python in `deps/python/` with `capstone`, `unicorn`, `numpy`, `zstandard` and `lz4`. The existing local bundle uses LLVM 18.1.8. A clean checkout also needs host `clang++` with native C/C++ headers and libraries to build the AArch64 emitter and ZBIC helper locally. |
| Native Windows host tools | `deps\windows\llvm\`, `deps\windows\python\` and `deps\windows\bin\` with `a64emit.dll`, `zbic.dll` and `ps5-native-tool.exe`. |
| PS5 cross-link environment | `deps/ps5-payload-sdk/` with SDK headers, linker and target libraries, plus `deps/PS5_Vulkan/` with the PS5 RADV link recipe, native tooling, stubs and runtime. Supply the RADV archive whose SHA-256 [the driver manifest](../ps5/driver/manifest.json) names (PS5_Mesa `25771336e`, Mesa 26.2.0), and `runtime/libc.prx` with its matching checksum metadata. |
| PS5 headers and static libraries | Vulkan-Headers `v1.4.345`, SPIRV-Headers `vulkan-sdk-1.4.341.0` and VulkanMemoryAllocator `v3.3.0` under `deps/cpm/`, PS5 FFmpeg with dav1d in `deps/ffmpeg/`, and target zstd in `deps/zstd/`. |
| PC shader preparation on Linux/WSL | Native C++23 compiler, host zstd runtime, Clang/LLD 21.1.8, Meson, Ninja, Git, pkg-config, Python Mako/PyYAML/packaging, and the pinned PS5 Mesa checkout (`PS5_MESA_FORK`). The matching CLC executables and their libraries are local verified inputs (`PS5_HOST_CLC_BIN`, `PS5_HOST_CLC_RUNTIME`). See [driver compiler inputs](../ps5/driver/manifest.json) and [host compiler setup](../ps5/offline_driver.py). A validated existing `--prepared-cache` avoids generation on that PC. |
| Optional MihawkGen backend | The sources and `framegen/models/network.fgw` under `deps/PS5_MihawkGen/` are required for `--framegen mihawkgen`. |

The repository includes helpers for [building target FFmpeg](../ps5/tools/build-ffmpeg.sh) and [building target zstd](../ps5/tools/build-zstd.sh). They require an existing cross toolchain, fetch their pinned source archives as needed, and install to `.local/ps5-deps/`. The public build entry point expects these target libraries in your prepared dependency directory. Only the Mac build makes the full bundle by itself; its [script](../ps5/container/deps.sh) also shows every step for a Linux PC. [Linux worker](../ps5/build_linux.sh), [Windows worker](../ps5/win_build.py), [PS5 build driver](../ps5/build.py)

## On a Mac

`build-mac.sh` does the whole build in an x86-64 Linux container: nothing for Intel runs on the Mac itself. You need Docker Desktop with Rosetta and 24 GB of memory for it (Settings, Resources; the build itself uses at most 40% of the Mac's memory, and stops by itself when the Mac gets short of it), about 60 GB of free disk space, and the three source repositories `PS5_Mesa`, `PS5_Vulkan` and `PS5_PayloadSDK` beside this one (or `PS5_SOURCES=DIR`). They and your game file are only read.

```bash
./build-mac.sh deps                                          # once: the SDK, the driver, FFmpeg, zstd and the headers, from source
./build-mac.sh /path/to/oot.nup                              # the title, in dist/project-hyrule/PPSA93339
```

The second command takes the options of `build.sh`. All work stays in the Docker volume `hyrule-build`: an interrupted build continues, and a later one does only what changed. `docker volume rm hyrule-build` frees the space and starts over. If Docker runs short of memory, use `--jobs 4` and `PS5_PREPARE_JOBS=4`. Without a `logo0.png` in the project folder the loading picture is `assets/hyrule.png`. [Image](../ps5/container/Dockerfile), [dependencies](../ps5/container/deps.sh), [title](../ps5/container/title.sh)

## Another driver version

The shaders are compiled on the PC by the same driver source that is linked into the title, and the title refuses a package from another driver. To move to a newer PS5_Mesa or SDK, change these together, then build the dependencies and prepare again:

1. In `ps5/driver/manifest.json`: `mesa.revision` and `radv_build_id`, `sdk.revision`, and from the new build `artifact.size`, `artifact.sha256` and the two `host_clc` hashes.
2. The archive's SHA-256 in `gpu/vk/prepared_driver_cache.h` and `tests/prepared_records_fixture.py`.
3. `pipeline_cache.uuid`: what the PC driver reports once `ps5/offline_driver.py` has built it.

## Build the title with Lossless

Pass `--check` to verify local tools and the selected backend's assets. This checks the cross toolchain and selected backend without a NUP or compilation; it does not build the pinned host driver compiler. If your game file is the only `.nup` next to the entry point, you can leave its path out of the build command.

On Linux or WSL, use the project root on a Linux filesystem. Put your `.nup` beside `build.sh`, or name it:

```bash
./build.sh --check                                  # tools and dependencies, without a game file
./build.sh "/path/to/oot.nup"                       # the title; its picture is chosen in the game's menu
./build.sh "/path/to/oot.nup" --profile 1080p60     # for testing: one fixed picture, here 1080p with FSR1
./build.sh "/path/to/oot.nup" --profile 1080p60-fsr4   # 1080p with AMD FSR 4
./build.sh "/path/to/oot.nup" --profile 1080p60-fsr4-fg   # the same at 30, 60 shown with AMD's frame generation
```

On native Windows, use Command Prompt.

```bat
build.cmd --check
build.cmd "D:\path\to\oot.nup" --prepared-cache "D:\path\to\prepared"
```

`build.sh` uses `deps/` when it exists and two fewer compile jobs than the PC's processors unless you pass `--jobs N`. The title's `hyrule_env.txt` and `hyrule_options.ini` are the `PS5` profile, whose picture is a [setting in the game](configuration.md#picture-modes). With `--profile` they are one of the [fixed profiles](configuration.md#fixed-profiles), and all fixed profiles are in its `profiles/` folder. AMD FSR 3.1's frame generation and the renderer's own are always built in. Two optional engines are not, unless you ask for one: `--framegen lossless --lossless-pack FILE` (the runtime reads `/app0/lossless.spvpack`) or `--framegen mihawkgen`.

The default output is `dist/project-hyrule/PPSA93339`. `--out DIR` selects the parent of the final `PPSA93339` folder. A rebuild keeps the previous title in a backup folder beside the new one. Use a separate output directory if the existing title holds your NUP or saves. The build prepares each new title in a temporary directory, so an earlier title's caches or backend assets do not enter the new output.

Keep your inputs and output directory outside generated build folders such as `work/game/`, `work/assets/`, `work/romfs/` and `work/romfs-extract/`. The builder rejects overlapping paths before generating new files.

The workers extract the game program, generate lifted C and `image.bin`, generate the shader seed and optionally button prompts, validate or prepare the complete PC shader/driver cache, build the executable, then assemble the title. Linux/WSL prepares missing caches automatically. Native Windows requires `--prepared-cache DIR` from a completed Linux/WSL preparation. The matching profile and owner seed are checked before linking. PC driver preparation additionally needs the pinned Mesa source/compiler dependencies described in [startup and caches](startup-and-cache.md). They reuse completed work under `work/`. Use `--jobs N` to change compile parallelism. Retry with fewer jobs if the compiler runs out of memory. Check `work/logs/`, especially `title.log`, or `build.log` on native Windows.

Developers changing imported lifter modules such as `nx2/oot_shadow.py` must remove `work/lift/.done` before rebuilding. Changes to `nx2/shader_census.py` require removing `work/assets/.done`. The button pictures are made again by themselves when their drawing (`nx2/prompt_*.py`) changes; they are finished on the PC, so the console only reads them ([prompts_fixed.h](../host/prompts_fixed.h)). The inherited incremental markers do not cover every imported generator source.

## Lower-level builds and presentation inputs

`ps5/build.py` assumes the lift and dependency inputs are already present. A full invocation requires `PS5_PREPARED_CACHE` and `PS5_STARTUP_PROFILE`, validates the complete cache and exact pinned driver archive, links the executable and stages the platform files, native loading artwork and prepared cache. It validates and stages the Lossless pack when `PS5_FRAMEGEN=lossless`. `--compile-only` stops after object compilation. The public entry points also place the shader seed, configuration pair, optional prompts, local `title/mods/` overrides into the title. Historical pipeline state lists are PC preparation inputs; they do not trigger a console preparation pass.

The public checkout supplies no game-derived shadow or colour mod files. To reproduce a package that used Oberon's `PerfCombo` and `Saturation115`, provide your own copies under `title/mods/`. See [mod inputs and alternatives](configuration.md#romfs-overrides-and-controls).

The source includes `sce_sys/param.json` for `PPSA93339` with the PS5 display name *Project Hyrule: Time Edition*. The start-up screen shows [`assets/logo.png`](../assets/logo.png), or the picture that `PS5_LOADING_ARTWORK` names. A missing or invalid logo blocks a full build. Each linker optionally copies `icon0.png`, `icon0.dds`, `pic0.dds`, `pic1.dds`, `pic2.dds` and `snd0.at9`. For each such file it checks the repository root first, then `ps5/sce_sys/`. Supply any custom presentation files privately in the expected final formats. [Presentation guide](ps5-home-screen-presentation.md), [Linux linker](../ps5/tools/link.sh), [Windows linker](../ps5/tools/link.py)

Keep `eboot.bin`, `image.bin`, `hyrule_shaders.bin`, `hyrule_arms.bin`, generated prompts, program banks, the NUP and the private Lossless pack local. The public build entry point requires the complete validated prepared bundle; it rejects program-only or incompatible banks. [Install the title](installing.md), [Startup and caches](startup-and-cache.md), [PGO and ThinLTO](../PGO-AND-THINLTO.md)

## QSSR and PSSR: the console's own upscaler

Base PS5 and Slim use QSSR (`libScePsmlMfsr2b.prx`, the owner's module). PS5 Pro uses its system PSSR (`libScePsml.sprx`, the `scePsmlMfsr2*` exports) exclusively; the QSSR module and its settings are ignored on a Pro. **PSSR on a PS5 Pro is experimental and not tested on a console**: it was written from the system library of firmware 14.42 and has only been checked on a computer, with stand-ins for the console ([`tests/test_ps5_pssr.py`](../tests/test_ps5_pssr.py)). Both draw in place of FSR 4 wherever the Upscaler row has FSR 4, and everything else stays as with FSR 4 (the default 3D size and texture detail). Frame generation is still FSR 3.1's. When the model's native upscaler cannot draw, FSR 4 does.

The title tells the model by the direct memory it is given: Base below 13056 MiB, Pro at or above, unknown outside 8 to 16 GiB (then FSR 4 draws). The native path is compiled in with `PS5_QSSR=1` (the builder always sets it). On PS5 Pro the system library is loaded at run time only when PSSR is used and its exports are resolved by NID; it is not a mandatory startup import, so an older Base/Slim firmware without `libScePsml.sprx` still reaches QSSR normally. The QSSR module is Base/Slim only.

| Setting | What it does |
| --- | --- |
| `PS5_QSSR=1` | Compiles the native path in ([`gpu/vk/vk_qssr_ps5.cpp`](../gpu/vk/vk_qssr_ps5.cpp)): Base QSSR around the pinned shared bridge in [`third_party/qssr`](../third_party/qssr/PROVENANCE.md) (API v1 with optional particle masks, pinned in [`ps5/qssr_assets.py`](../ps5/qssr_assets.py)), and PS5 Pro PSSR through [`gpu/pssr/pssr_vulkan_bridge.cpp`](../gpu/pssr/pssr_vulkan_bridge.cpp). `PS5_QSSR_BRIDGE=DIR` names another folder for the Base bridge. |
| `PS5_QSSR_PRX=FILE` | Puts your own Base/Slim module in the title folder, as `psml/libScePsmlMfsr2b.prx`. Any copy will do: a dump, a backport for another firmware, wrapped already or not, with a packager's padding. Its size and checksum are no condition. The build looks for the eight functions that the title calls, at the places where it calls them. When they are not there, it says so and makes the title without the module: FSR 4 upscales on Base/Slim. Your file is only read. The console's loader refuses a dump as it is (`0x80020008` on firmware 13.590.001), so the title gets a copy with the two version numbers a title's modules have, wrapped by `ps5-native-tool`. No code in it differs. Only the module of firmware 13.60 was played with; the build says when yours is another version. `--check` tests the file without building, and so does `python3 ps5/qssr_assets.py FILE`. |

```bash
PS5_QSSR=1 PS5_QSSR_PRX=/path/to/libScePsmlMfsr2b.prx ./build-mac.sh /path/to/oot.nup
```

A title with one of the two offers [4K at 60](configuration.md#picture-modes). Base/Slim without QSSR stay on FSR 4 and start in 4K at 30. On a PS5 Pro the menu's **PSSR scale** row sets the size the 3D is drawn at in the 4K modes: 33, 42, 50, 58 or 67% (default 50%, the modes' own size). Every other mode, and the VR picture, keeps its own size. Saved QSSR options are ignored on a Pro, which has fixed settings for PSSR (metering and sharpening, detail 15).

`RX_VK_QSSR=0` in `hyrule_env.txt` leaves QSSR out on Base/Slim for the run; it is ignored on a Pro. From one spot at 4K and 30 fps, a base PS5 (firmware 13.60, 2026-12-30) took 13.3 ms of GPU time a frame with QSSR and 18.8 ms with FSR 4; set **FPS counter** to Breakdown to see it.

The log says which one draws:

- `vk: Base PS5 QSSR on the chain, in place of FSR 4: 1920x1080 -> 3840x2160, ...` or `vk: PS5 Pro PSSR on the chain, in place of FSR 4: ...`: the native upscaler draws.
- `vk: Base PS5 QSSR: ...: FSR 4 draws from now on` or `vk: PS5 Pro PSSR: ...`, with the reason: the module is missing or refused, the driver did not take its commands, or three frames in a row failed.
- On a Pro the frame chain's own lines still say `Base PS5 QSSR`. Their source is part of what the prepared shaders are bound to, so the name stays until those are made again.
- `vk: Base PS5 QSSR: ... MB free, no room for its ... MB now: FSR 4 draws, asked again in 600 frames` (then twice as long each time, to 9600): it needs 48 MB at 1080p, 79 MB at 1440p and 166 MB at 4K, and 512 MB must stay free beside that.

PS VR2 needs the model's native upscaler: QSSR on Base/Slim, PSSR on Pro. Without it VR stays off and the TV keeps FSR 4; there is no FSR VR fallback. The headset thread starts only after a native-upscaled frame has succeeded, not merely when the module is present.

Their commands go into the frame's own command buffer, without a wait: [`gpu/vk/qssr_stream.h`](../gpu/vk/qssr_stream.h) says how. For that the link puts one function in front of the driver's `ac_emit_cp_write_data`. The commands also write over the two registers in which the driver keeps its compute scratch memory, which some of the game's shaders use, so each frame ends by loading them back: the title's hook on `sceAgcDriverSubmitDcb` copies the driver's values from each submit before it is sent.

## Carry the profile over after a change

`ps5/profiles/vk.profdata` tells the compiler which code runs most. It fits only code whose shape has not changed since. After a change to the game translation or the renderer you can carry its counts over on the PC, without a PS5. Do it last: the next change makes the result out of date again. A build with an old profile still works; it is only less well optimised.

You need two source folders that each have a translation in `work/lift`: this one, and the one the counts were recorded with (commit `e5d17c0`). A build leaves its translation there, so start a build of each once, with the same game file. You also need `llvm-profdata` of LLVM 18 in `deps/llvm/bin/`.

1. See how much of your code the profile fits. The command ends with 1 when that is below 60 %:

   ```bash
   python3 -I ps5/tools/pgo_carry.py --check --renderer --at-least 60
   ```

2. Take the recorded profile from git. Always start from that one, not from a profile that was carried over before:

   ```bash
   git show e5d17c0:ps5/profiles/vk.profdata > recorded.profdata
   ```

3. Carry it over. This takes one to two minutes:

   ```bash
   python3 -I ps5/tools/pgo_carry.py --renderer --old /path/to/old-tree --profile recorded.profdata --out vk-new.profdata
   ```

   The tables say how many counts are recorded and how many are guessed. A wrong count can make the code slower, never wrong. So far the tool has only been run on a Mac with Clang 18, not on Linux or WSL.
4. Replace `ps5/profiles/vk.profdata` with the result, or build with `PS5_PGO=$PWD/vk-new.profdata PS5_VK_PGO=$PWD/vk-new.profdata`.

## Record a new profile

The profile in `ps5/profiles/vk.profdata` tells the compiler which code runs most. It fits only code whose shape has not changed since it was recorded. Recording a new one needs a PS5 and a second title that counts what it runs. Record it after the last change to the game translation or the renderer.

You need `llvm-profdata` of LLVM 18, the same major version as the bundled compiler. The preflight does not check that `deps/llvm/bin/` has it.

1. Build the counting title into a folder of its own, with your usual arguments. On Linux or WSL:

   ```bash
   PS5_PGO=gen PS5_VK_PGO=gen PS5_BUILD_DIR=work/ps5-count \
     ./build.sh /path/to/oot.nup --profile 1080p60-fsr4 --out dist/count
   ```

   The log must contain "the game counts its branches" and "the renderer counts its branches".
2. Back up your saves, then install this title in place of your normal one.
3. Copy its `hyrule_env.txt` to `hyrule_test_env.txt` in the title folder and add one line. Use the folder that your console log names after `[ps5] runtime data:`.

   ```ini
   HOS_PGO=/download0/vk.profraw
   ```

4. Start the title. The log must contain `[ps5] profile: the renderer's counters go to`. If the title does not start, the counters may not fit in memory: build with only one of the two `gen` settings, and record the game and the renderer in two runs.
5. Load a save. When you can play, create an empty file `vk.profraw.reset` in that folder, for example over FTP. The title deletes it within a second and starts counting from zero, so loading is left out.
6. Play what should be fast: Hyrule Field, Kakariko, the Market, a dungeon, a fight and the pause menu, some minutes each.
7. Create an empty file `vk.profraw.dump` in the same folder. When it has disappeared, `vk.profraw` is complete. Copy it to the PC.
8. Convert it, and check that it holds both parts:

   ```bash
   deps/llvm/bin/llvm-profdata merge -o vk-new.profdata vk.profraw
   deps/llvm/bin/llvm-profdata show --all-functions vk-new.profdata | grep -c '^  f_'            # the game: about 680
   deps/llvm/bin/llvm-profdata show --all-functions vk-new.profdata | grep -c '^  vk_draw.cpp'   # the renderer: thousands
   ```

   After two separate runs, give both `.profraw` files to the one `merge` command.
9. Build your normal title with it, from the same source:

   ```bash
   PS5_PGO=$PWD/vk-new.profdata PS5_VK_PGO=$PWD/vk-new.profdata ./build.sh /path/to/oot.nup --profile 1080p60-fsr4
   ```

   To make it the default, replace `ps5/profiles/vk.profdata` with it.
10. Install the normal title again and delete `hyrule_test_env.txt` and the `vk.profraw` file from the console.
