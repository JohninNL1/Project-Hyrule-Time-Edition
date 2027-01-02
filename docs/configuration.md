# Configuring Project Hyrule

## Picture modes

On Base/Slim with QSSR, **Adaptive 4K** is available for 4K TV modes. It starts at 1080p and follows GPU load in 180-line steps from 720p to 1440p. Output stays at 4K. The frame-generation mode targets 40 rendered frames per second, the other modes 30 or 60. A size change can briefly interrupt play. The setting is off by default and does not change the headset picture or the saved fixed resolution.

The title is built with one profile, `PS5` ([PS5.txt](../PREMADE-PROFILES/PS5.txt), [PS5.ini](../PREMADE-PROFILES/PS5.ini)). The picture is chosen in the settings menu (hold L1 + R1 and click the touchpad), Graphics, **Picture mode**:

| Picture mode | The game draws the 3D at | Output | Frame rate | Tried on a console |
| --- | --- | --- | --- | --- |
| 1080p 60 fps upscaled | 1600×900, AMD FSR 4 to 1920×1080 | 1920×1080 | aiming at 60 | Yes: 60. Drawn at the full 1920×1080 it was 40 to 60 |
| 1440p 30 fps native | 2560×1440; down to 1707×960 while the GPU cannot keep up | 2560×1440 | an even 30 | Not yet |
| 1440p 60 fps framegen | 1707×960, AMD FSR 4 to 2560×1440 | the same | the game at 30, a frame made between each two | Not yet |
| 4K 30 fps upscaled (the default without QSSR) | 1920×1080, AMD FSR 4 to 3840×2160 | 3840×2160 | an even 30 | Yes: a steady 30 in Hyrule Field |
| 4K 60 fps upscaled (only with QSSR) | 1920×1080, QSSR to 3840×2160 | 3840×2160 | aiming at 60 | Yes: 58 in a quiet place, 49 to 56 in busier ones |
| 4K 60 fps framegen (only with QSSR, and then the default) | 1920×1080, QSSR to 3840×2160 | 3840×2160 | the game at 40, and frames made between up to 60 | Yes: 60 shown, with few dips |

The sizes in the second column are where each mode starts. The menu's **Render resolution** row changes them, for each mode on its own and at once ([the graphics rows](menu-settings.md#what-the-ps5-menu-shows)).

A picture smaller than the display is enlarged to it with a plain Catmull-Rom filter. No Picture mode uses FSR1: its output coarsens dark colours. Only the fixed test profiles below still have it.

The game reads its picture size once, at the start. So a new mode applies when the game is started again, and the menu offers to close it. The host reads the saved mode before the renderer starts and sets that mode's switches ([the table](../host/ps5_picture_mode.h), [the start](../host/ps5/picture_mode.c)); a line for one of those switches in `hyrule_env.txt` is not used. All modes share one prepared shader package.

In a [build with QSSR](building.md#qssr-and-pssr-the-consoles-own-upscaler), the console's own upscaler takes the place of AMD FSR 4 in every mode. Tried on a base console at 4K and 30: a steady 30, with 5.5 ms less GPU time a frame than FSR 4 from the same spot. That is what makes 4K at 60 worth a mode. A title without QSSR does not offer it and starts in 4K at 30.

**PS5 Pro (experimental, not tested on a console).** The title uses the Pro's own PSSR in place of QSSR, needs no module for it and ignores one that is there. Every mode starts at the size in the table. In the three 4K modes the **PSSR scale** row takes the place of Render resolution: 33, 42, 50 (the default), 58 or 67% of the picture's width and height, the sizes that the game draws exactly.

"Native" (1440p at 30) means that the game draws every pixel of the picture. AMD FSR 4 then only smooths edges. The automatic step down (`RX_VK_DRS=1`) goes a twelfth of the width at a time, to two thirds at the least, and up again when there is room. Each step can cost a short hitch.

The menu shows only what does something on the PS5 ([the rows](../gpu/vk/ps5_menu_rows.h)). `HOS_FULL_MENU=1` in `hyrule_env.txt` shows all rows. The buttons are the PlayStation's and are not a setting.

## Fixed profiles

Six profiles from before the Picture mode row remain for testing. Each fixes one picture and shows the full menu. Build with `--profile` to use one; the other five are then in the title's `profiles/` folder. Two upscale the 3D with FSR1 to the output; the other four use AMD FSR 4. Two start with frame generation on.

| Profile | 3D | Output | Frame rate | Copy as `hyrule_env.txt` | Copy as `hyrule_options.ini` |
| --- | --- | --- | --- | --- | --- |
| 4K | 1920×1080 | the display's mode (`HOS_PS5_DISPLAY=auto`; 3840×2160 on a 4K TV) | a locked, evenly paced 30 | [4K-FSR1-30.txt](../PREMADE-PROFILES/4K-FSR1-30.txt) | [4K-FSR1-30.ini](../PREMADE-PROFILES/4K-FSR1-30.ini) |
| 1080p | 1280×720 | 1920×1080 | aiming at 60; busy places such as Hyrule Field, Castle Town and Kakariko can run below it | [1080P-FSR1-60.txt](../PREMADE-PROFILES/1080P-FSR1-60.txt) | [1080P-FSR1-60.ini](../PREMADE-PROFILES/1080P-FSR1-60.ini) |
| 1080p, FSR 4 | 1600×900 (83 %, changed live in the menu) | 1920×1080 | aiming at 60; not yet measured on a console | [1080P-FSR4-60.txt](../PREMADE-PROFILES/1080P-FSR4-60.txt) | [1080P-FSR4-60.ini](../PREMADE-PROFILES/1080P-FSR4-60.ini) |
| 1080p, FSR 4, frame generation | 1600×900 (83 %, changed live in the menu) | 1920×1080 | the game at a locked 30, 60 shown; not yet measured on a console | [1080P-FSR4-FG60.txt](../PREMADE-PROFILES/1080P-FSR4-FG60.txt) | [1080P-FSR4-FG60.ini](../PREMADE-PROFILES/1080P-FSR4-FG60.ini) |
| 1440p, FSR 4, frame generation | 1707×960 (67 %, changed live in the menu) | 2560×1440, enlarged by FSR1 to a 4K display | the game at a locked 30, 60 shown; with Frame generation Off in the menu a plain 30; not yet measured on a console | [1440P-FSR4-FG60.txt](../PREMADE-PROFILES/1440P-FSR4-FG60.txt) | [1440P-FSR4-FG60.ini](../PREMADE-PROFILES/1440P-FSR4-FG60.ini) |
| 4K, FSR 4 | 1920×1080 (50 %, changed live in the menu) | 3840×2160 | a locked, evenly paced 30 | [4K-FSR4-30.txt](../PREMADE-PROFILES/4K-FSR4-30.txt) | [4K-FSR4-30.ini](../PREMADE-PROFILES/4K-FSR4-30.ini) |

The builder stages the profile chosen with `--profile 4k30`, `--profile 1080p60`, `--profile 1080p60-fsr4`, `--profile 1080p60-fsr4-fg`, `--profile 1440p60-fsr4-fg` or `--profile 4k30-fsr4` as the title's `hyrule_env.txt` and `hyrule_options.ini`, and copies all pairs into the title's `profiles/` folder. To switch on the console, close the title and copy **both** files of the other pair over those two. Restart after changing profiles. The `.txt` file supplies startup overrides and the `.ini` file seeds the menu settings. Each profile saves its own writable menu settings, so a previously used profile keeps your changes instead of importing the template again.

For every row of the in-game settings menu (opened on PS5 with L1 + R1 + the touchpad click), its values, its default, each profile's starting value and the rows a profile pins, see [in-game settings menu](menu-settings.md).

The FSR 4 profiles need a package that contains `prepared/hyrule_kernels.pack` ([the renderer's own kernels](startup-and-cache.md#the-renderers-own-kernels)). Without it, or while there is no memory for FSR 4's images (66 MB at 1080p), FSR 3.1 draws in its place. If a busy place drops below 60, lower **Render resolution** a step or choose FSR 3.1 in the **Upscaler** row; both change live.

All profiles select the same prepared shader package: they share every shader translation and driver setting (`tests/test_play_profiles.py` checks it). If you use `hyrule_test_env.txt`, use a profile's `.txt` as its base and reapply your overrides.

The frame generation profile holds the game at 30 and shows one made frame between each two. AMD FSR 3.1's frame interpolation makes it from the scene's depth and motion, and the HUD is kept out of it and drawn over it again. The controls answer as at 30, a little later. A frame with no 3D in it is made by the renderer's own interpolation, and a camera cut shows the game's frame alone.

A 60 Hz screen has no refresh to spare for made frames while the game may run at 60. So with a cap of 60 none are made, even where the game runs slower than that, and the menu's Frame generation row says so. `RX_VK_FG_IDLE=0` makes them anyway, which can hold the game at 30. `HOS_FPS_MAX` wins over `HOS_PERF_30`: with `HOS_FPS_MAX=60` the game is not held to 30, and a 60 Hz screen gets no made frames.

`--framegen lossless` (with your Lossless pack) and `--framegen mihawkgen` build in other engines, used at **Frame generation by** Auto. Both make the in-between frame from colour alone, which ghosts visibly at a 30 fps base.

## Where configuration is read

- `hyrule_env.txt` sits beside `eboot.bin`. Use one `NAME=value` per line and `#` for comment lines. An environment value supplied at launch takes precedence. Built-in PS5 defaults fill in unspecified settings. [Environment loader](../host/hos_main.c)
- The title's `hyrule_options.ini` provides initial menu settings. The runtime first uses the writable options file if it already exists and imports the title template on first use. With the 4K profile, the writable file is `user/hyrule_options-4k-fsr1-30.ini` under the [data root](installing.md#where-settings-saves-and-caches-persist). The 1080p profile uses `user/hyrule_options-1080p-fsr1-60.ini`. Without `HOS_OPTIONS_PROFILE`, the default is `user/hyrule_options.ini`. [Options path selection](../host/options_path.c)
- The optional trusted `hyrule_test_env.txt` in `/app0` replaces `hyrule_env.txt` and can carry absolute paths and diagnostics for your own installation. Use a copy of the active `.txt` profile as its base and add only your own overrides. [Custom install and data paths](installing.md#where-settings-saves-and-caches-persist)

## Profile switches

| Settings | Effect |
| --- | --- |
| `HOS_OUTPUT_RES`, `HOS_RES_SCALE=1.0`, `HOS_HANDHELD=0` | Set the internal size and docked game profile. |
| `HOS_DYNRES=menu`, `HOS_RES_SCALE=menu` | Leave the 3D's size to the menu's Render resolution row, live (the FSR 4 profile). A number in `HOS_RES_SCALE` holds it for the run, and so do the console's built-in values when the lines are left out. |
| `HOS_PS5_DISPLAY=auto` or `1920x1080` | Select the output mode: `auto` takes the display's supported mode, a size asks for that one. The console log reports the chosen dimensions and refresh. [Video output](../host/ps5/hos_sdl_ps5.c) |
| `HOS_FPS_MAX=30`, `HOS_PERF_30=1` | Hold the game to an evenly paced 30 (the 4K profile). `HOS_PERF_30=0` without `HOS_FPS_MAX` lets it run up to the display's 60 (the 1080p profile). |
| `RX_VK_FRAMEGEN=0` | Frame generation off, whatever the menu says (the console's default). `1`: the menu's rows decide. |
| `RX_VK_FSR_FG=1` | AMD FSR 3.1 makes the frames at 2x, as with **Frame generation by** at FSR 3.1 FG. |
| `RX_VK_FG_MOTION=0` | With Auto (`RX_VK_FRAMEGEN=1`, the "4K 60 fps framegen" mode) the made frames come from the picture's colour alone, as before. On by default: they come from the scene's own depth and motion, Link's in it, and where those cannot be trusted (a cut, a menu, a frame missing, damaged motion) the game's own picture is shown. |
| `RX_VK_FG_LOAD=0` | Made frames go on however many come after their refresh. By default more than 6 late in 60 gives the game's own pictures for 2 seconds, longer each time it happens again. |
| `RX_VK_PLAY_AHEAD=0` | What play draws for the first time is not kept, and nothing is loaded ahead at the start. By default the pipelines and compute programs play meets are listed in `/download0/cache` (`hyrule_play_pipelines.bin`, `hyrule_play_computes.bin`), and the next start reads them from the package on other processor cores once the game shows pictures. Nothing is compiled. Another build of the shaders begins the lists again. |
| `RX_VK_START_LIST=<programs>` | 4000: how many shader programs of the start list are loaded ahead, after the ones this player's own play met (above). The list is `prepared/hyrule_start_list.bin`, made on the PC by `nx2/start_list.py` from recorded tours of the whole game. They are loaded only while no world is on the screen (titles, menus, loading screens) and only with 2,560 MB free. `0`: none. Without the file nothing changes. With `RX_VK_PLAY_AHEAD=0` the start list is off too. |
| `RX_VK_WORLD_COVER=<seconds>` | 5: how long the black screen with the spinner stays over a world after the game's black loading screen, which they cover too (from a quarter of a second into it). Longer while new shaders are read: until none came for half a second, ten seconds at most. The world runs behind it with its sound, and the controller is held back there. 0: no logo, the game's own loading screen. The logo over the loading screen was seen on the console; the five seconds not yet |
| `RX_VK_FG_HUD=0` | The HUD is left in the picture the made frames come from, as before: it can smear and double. |
| `RX_VK_FG_IDLE=0` | Frames are made even where the screen has no refresh for them. |
| `RX_VK_FG_DISPLAY_PRIO=0` | The display thread's ordinary priority (64 by default). |
| `RX_VK_FSR3FI_HALF_OF=0` | FSR 3.1 looks for motion in the picture itself at the full resolution. Unset: at half of it from 1080p up, which is faster. `1`: at half at every size. |
| `RX_VK_FG_FAST_BARRIER=0`, `RX_VK_FSR3_ZERO_COPY=0`, `RX_VK_FSR3_SCD_TRUST_CAM=0`, `RX_VK_FSR3_NEAR_TUNE=0` | Frame generation's speedups and its milder guard for things near the camera, each off, to find a fault. |
| `RX_VK_TEX_AHEAD=1`, `HOS_SYNC_TABLE_COMPACT=1`, `HOS_VIDEO_WORKER_OFF=0` | Enable bounded learned texture load-ahead, sync table compaction and the movie decode worker in the candidate profile. |
| `RX_VK_GP_TABLE=1` | Request the optimized shader address table when the runtime and a binding meet its requirements. A/B profiles can select `0` for search or `2` for comparison. Changing modes can require [cache preparation](startup-and-cache.md). |
| `HOS_KLOG=1` | Enable console diagnostics for setup and testing. |
| `HOS_LOG_FILE=<path>` | The log into that file as well, for an automatic run. The console's own log has room for one listener. |

## Switches for finding a fault

These parts are on without a line of their own. If something looks or behaves wrong, add **one** line at a time to `hyrule_env.txt` and restart; the line puts that part back as it was. None of them needs a new build or a new package.

| Line | What it puts back |
| --- | --- |
| `RX_VK_FB_OPT=0` | Full waits around the grass and foliage drawn through compute. |
| `RX_VK_FALLBACK_OVERLAP=0` | Those draws one after another. Unset: up to 8 side by side. |
| `RX_VK_STATE_COPY=0` | The whole draw state copied for each draw. |
| `RX_VK_STATIC_MAP_WAIT=0` | An area's fixed shadow maps drawn without waiting for their pipelines: an object can be missing from them until the area loads again. |
| `RX_VK_COUNT_ZERO=0`, `RX_VK_DISPATCH_GATED=1` | The earlier handling of counted draws with a maximum of 0, and of compute work under a condition. |
| `RX_VK_DLSS_ACTOR_TAKEN=0`, `RX_VK_JITTER_TIE_BIAS=0`, `RX_VK_SUN_JITTER_BIAS=0` | The earlier motion of moving characters for the upscaler, and the earlier depth and sun shadow bias. |
| `RX_VK_DLSS_ACTOR_U4=0`, `RX_VK_DLSS_ACTOR_RIGID=0` | Link's hair, face, arms and boots (first), and moving objects such as a held pot, a crate or a door (second), given the camera's motion and not their own. |
| `RX_VK_DLSS_ACTOR_BONES_FALLBACK=0`, `RX_VK_DLSS_ACTOR_PAD_FIX=0` | The earlier reading of a character's bones and weights for that motion. |
| `RX_VK_DLSS_ACTOR_SKIP_STILL=0` | Motion worked out again each frame for characters that stand still. |
| `RX_VK_LENS_FG=0`, `RX_VK_FSR3_SHARE_INPUTS=0` | The earlier treatment of the lens effect in generated frames, and FSR 3.1 frame generation making its own depth and motion when FSR 4 has made them already. |
| `RX_VK_LOD_DRAWN_SHARE=0` | Texture sharpness chosen from the Render resolution row, not from the size really drawn. |
| `RX_VK_FSR3_ACCUM_FP16=0`, `RX_VK_FSR3_SEC_FAST=0` | AMD's own versions of two FSR 3.1 passes. |
| `RX_VK_SUBMIT_THREAD=0` | Work sent to the GPU by the thread that made it. Try this one first for a hang or uneven frames. |
| `RX_VK_RECORDER_FAST=0`, `RX_VK_RECORDER_SLOT_BEGIN=0`, `RX_VK_RECORDER_RETIRED=0`, `RX_VK_DEAD_PAST=0` | The recorder thread's earlier hand-over, its earlier share of a frame's start, and its earlier waits when something is freed. |
| `RX_VK_TEX_DESC_MEMO=0`, `RX_VK_HANDLE_EVAL=0`, `RX_VK_TEX_PREFETCH=0` | A draw's textures looked up in full each time. Try these for a wrong or old texture. |
| `RX_VK_PIPE_FAST=0`, `RX_VK_BANK_WORDS=0`, `RX_VK_DRAW_OVERHEAD_LEAN=0`, `RX_VK_PUSH_WORDS_BULK=0`, `RX_VK_CMD_FAST=0`, `RX_VK_UB_GAP8=0`, `RX_VK_WB_LEARN_FAST=0` | The other short cuts of a draw. The first four also take `2`: both ways are run and a difference is logged (slow). |
| `RX_VK_PART_ADAPTIVE=0`, `RX_VK_FEEDBACK_RUNS=0` | A frame's work sent in parts of one size, and a wait before every draw that reads the picture it draws to. |
| `RX_VK_PRESENT_SETTLED_WAITS=0`, `RX_VK_HANDLE_TABLE_COUNT=0` | The recorder waited for at each displayed frame, and tables of texture handles read whole. |
| `RX_VK_WORKER_NICE=1`, `RX_VK_STREAM_MB=2` | The renderer's workers below the game's priority, and 2 MB for each recording's data at first (1 MB now, more when needed). |
| `RX_VK_DESC_POOL_SPARES=0`, `RX_VK_PIPE_KEEP=0` | No descriptor pools made ahead (saves about 16 MB), and pipelines let go a few areas after their last use, however few there are. |
| `HOS_PS5_SEQ=0`, `HOS_RADV_WAIT_SLEEP_US=0`, `HOS_PS5_CLOCK_WRAP=0` | The driver's own way to follow the GPU's progress, its 1 ms sleeps, and the system's clock calls. |
| `HOS_PS5_GPU_FREE_MS=0`, `HOS_PS5_GRANT=1` | GPU memory given back at once, and the driver's own access call for every import. |
| `RX_VK_ZONE_PURGE=0` | The last area's textures kept while the next one loads. Try it if textures come back late after a dark scene or a small room. |
| `RX_VK_EVICT_SIEVE=0`, `RX_VK_TURN_KEEP=0`, `RX_VK_EVICT_BAND_MB=0` | The earlier choice of which textures go when memory is short. |
| `RX_VK_DEAD_IMPORTS=0`, `RX_VK_POOL_BY_ROOM=0`, `RX_VK_TARGET_SMALL_POOL=0` | Memory kept that the game has let go of, and the earlier size of the render target pool. |
| `RX_VK_STALE_ALIAS=0`, `RX_VK_IMPORT_PS5_FIX=0` | Render targets the game has replaced, and game memory lent to the GPU, kept longer when memory is short. |
| `HOS_PS5_RENDER_MB=2560` with `RX_VK_VRAM_MB=1280` | The earlier limits of the renderer's memory (3072 and 1536 now). Set both. |
| `HOS_PS5_SWAP_WANT_MB=2560` with `HOS_PS5_SWAP_AGE=60` | Unused game memory written to the drive earlier (now it begins slowly at 1792 MB free: [the values](memory-limits.md)). |
| `HOS_PS5_TROUBLE_CLEAR_MB=0`, `HOS_PS5_ROOM_COUNT=0` | The memory guard's emergency lasting for the rest of the run, and free memory counted by walking through it. |
| `HOS_PS5_SWAP_CHECK=0` | Game memory read back from the drive without comparing it with what was written. Leave it on: a difference is logged as `NOT read back as written`. |
| `HOS_PS5_COLD_RUN=0`, `HOS_PS5_PIN_COUNT=0` | Game memory on the drive read back page by page, and the earlier bookkeeping of the pages the GPU still needs. |
| `HOS_NPLN=1` | The game's online service threads started. They are of no use offline, and Longshot Oberon saw crashes in them. |
| `HOS_NVN_REC_LOCKS=0`, `HOS_NVN_CALL_AHEAD=0`, `HOS_FAST_MEMCMP=0` | Three short cuts on the game's side. |
| `RX_VK_GPU_UNSWIZZLE_BC=0`, `RX_VK_ASTC_BATCH=0`, `RX_VK_ALPHA_THREADS=0` | Compressed textures unpacked by the CPU, textures converted one at a time, and large ones searched for transparency by one thread. |
| `RX_VK_FS_PIPE_SKIP=1`, `RX_VK_CHAR_PIPE_SKIP=1`, `RX_VK_DEFER_CHARACTERS=1` | A full-screen effect or a character left out for a moment while its pipeline or texture is on the way. |
| `HOS_VI_SCREEN_RATE=0`, `HOS_MOVIE_SYNC=0` | The earlier pace of the display's signal, and of movies. |
| `HOS_MENU_CHAIN=0`, `HOS_MENU_MORE=0` | The earlier recognition of the game's menus. |
| `HOS_FPCR_SYNC=0` | The processor does not follow the game's setting for very small numbers. The faster occlusion test then leaves its work to the game's own code. |
| `HOS_NATIVE_OCC_RASTER=0` | The game's own occlusion test. `check` runs both and logs a difference (slow). |
| `HOS_SHADOW_SIDE=0`, `HOS_TEXT_FLAGS_ROOM=0`, `HOS_TEXT_ALOUD_PACE=0` | The game's own size of a character's shadow map, room for text flags, and pace of texts read aloud. |
| `HOS_SOUND_QUEUE_LOCK=0`, `HOS_NVN_COPY_READERS=0`, `HOS_REALTIME_STALL=0`, `HOS_PROMPTS_KEEP=0`, `HOS_GUEST_CSRNG=1` | Smaller fixes, in the same order: the sound stop queue's lock, readers of command copies, game time after a stall, button prompt files kept, random numbers by the host. |
| `HOS_AUDIO_NO_EFFECTS=1` | No audio filters (muffled sound, for example). |
| `HOS_AUDIO_CHANNELS=2` | Stereo, also with 5.1 chosen in the menu. |
| `HOS_PS5_HAPTICS=0`, `HOS_PAD_SPEAKER=0`, `HOS_PS5_LIGHT=0`, `HOS_PS5_TRIGGERS=0`, `HOS_PS5_MIC=0` | HD rumble, the controller's speaker, its light, its triggers and its microphone held off for the run, whatever the menu says. |
| `HOS_PS5_HAPTICS_GAIN=2` | The strength of HD rumble, 0.5 to 4. |
| `HOS_PS5_MIC_TYPE=0`, `HOS_MIC_LOG=1` | The microphone asked for as voice chat does, and a line a second in the log while the game listens: its level, never the sound. |
| `HOS_SAVE_KEPT=0` | Saves written without keeping the earlier one until the new one is on the disk. Leave it on. |

These are off, and not yet tried on a console:

| Line | What it does |
| --- | --- |
| `RX_VK_DISPATCH_WAIT=0` | Compute work waits only where the game asks for it. On in `1080P-FSR4-60` only: if the picture flickers there, take this line out first. |
| `RX_VK_BARRIER_LEAN=1` | The GPU keeps its cache between passes. On in `1080P-FSR4-60` only. It fits the pinned driver's source and no other driver. |
| `RX_VK_TURBO=1` | The renderer on a thread and core of its own. No gain by itself, and it can cost frame rate: use it only together with the line below. |
| `RX_VK_OVERLAP2=4` | With the line above: the game goes on with its next frame while the renderer still draws the last one. It pauses under 768 MB free and goes on above 896. It also pauses for 600 frames when the renderer falls behind, as in a slow load; the sixth time it stays off until the next start. The log says which. Take both lines out if the log says `OFF for this session`, or if light scenes get slower. Expected memory: a few MB more; Oberon saw 190 to 300 MB, and we do not know why. On a console (base PS5, 4K 60, one spot in open country with about 4,000 objects): 34 frames a second with these two lines alone, because our own check made the game wait at every frame; 38 to 39 with `RX_VK_CO_HOLD=0` too. `RX_VK_CO_LIVE=0` makes copies of the game's memory for it, as before (about 100 MB more). |
| `RX_VK_CO_HOLD=0` | With both lines above: that check only counts, and the game never waits for it. An object can then be drawn with data the game has already changed for its next frame. We have not checked the picture for that yet. |
| `RX_VK_RUNS=1` to `6` | With `RX_VK_TURBO=1`: an object that is almost the same as the one before is drawn a short way. 1: shadow and depth passes only; 2: objects with colour too; 3: programs that follow pointers too; 4: through small changes of state too, and materials with more than 32 textures and buffers, which the driver cannot take the quick way; 5: also an object that does not follow one of its own material. It compares itself with the normal way as it runs; the third difference turns it off for that kind of object, and the log says so. On a console (base PS5, 4K 60, open country with about 4,000 objects, `4`, with the three lines above): 45.5 frames a second with it, 37.2 without, and no difference in 45,055 comparisons. With `5`, and materials of more than 32 textures and buffers going the short way too: 48 frames a second, and no difference in 418,730. `6`: also an object whose data the game is just writing, for which another variant of its program is used; measured on a base PS5 at 4K: no gain over `5`. |
| `RX_VK_RUNS_TRIAL=1` | With the line above: the short way goes on and off by itself every 60 frames, and the log compares the two: `the short way on and off in turns`. Stand still in one place for a minute. `=2`: the short way stays on, and its newer parts go on and off one after the other, each with a line of its own in the log. Stand still for about four minutes. |
| `RX_VK_QSSR_OPTIONS=<0, 2, 8 or 10>`, `RX_VK_QSSR_SHARPNESS=<0 to 100>` | Developer overrides for metering (2), native sharpening (8), both (10) or neither (0). Either override hides the slider. By default Base/Slim uses both with 20% sharpening. Zero disables sharpening. Native frames skip external sharpening, including at zero. |
| `RX_VK_REACTIVE=1` | Experimental Base/Slim QSSR particle mask, off by default. Uses the high bit of the 8-bit difference between the scene before and after transparent draws. This can include water and glows. It costs a scene copy and a compute pass. Use `RX_VK_REACTIVE_DEBUG=1` to inspect the difference in magenta. |
| `RX_VK_RUNS_TIME=1`, `RX_VK_QSSR_TIME=1` | Only to measure. The first logs where the time of a short draw goes, which objects still go the normal way, where the time of those goes, and now and then a list of their programs with how often, how long and why. The second logs what making QSSR's commands costs (0.08 ms a frame on a console). |
| `RX_VK_MOTION_THREAD=0` or `1` | With `RX_VK_TURBO=1`, what the upscaler has to know about each object that may move is written down on a processor core of its own, and scenery that stands still is left out. 0: on the renderer's core, as before; 1: on its own core, but for every object. A thing that starts to move has the camera's motion alone for its first frame, or up to three when others like it are in view. On a console (base PS5, 4K 60, open country with about 4,040 objects): the renderer needs 1.0 ms a frame less, 51.4 frames a second against 49.1. |
| `RX_VK_ASYNC_PRESENT=0` | With `RX_VK_TURBO=1`, the finished picture is handed to the screen by the thread that sends work to the GPU, and the renderer goes on with the next frame. 0: the renderer waits for it, 1.4 ms a frame in open country at 4K 60. Not with frame generation. On a console, in the same place: 51.5 frames a second against 49.3. |
| `RX_VK_CO_NOWAIT=1`, `RX_VK_CO_DEPTH_OLD=1`, `RX_VK_CO_LATE=1` | With both lines above, to try one after the other: fewer waits for the GPU at a frame's end. The first one gained nothing on a console (4K 60, open country: the wait stayed at 5.2 ms). The other two are not tried yet. The last one can draw a wrong frame now and then. |
| `HOS_HANDHELD_LOD=1`, `HOS_HANDHELD_FOLIAGE=1`, `HOS_HANDHELD_FOG=1` | The handheld mode's level of detail, grass and trees, and fog resolution at the docked picture size. Less work for the GPU, and it shows less. The menu's Shorter draw distance is the first two; a line here is used instead of the row. |
| `HOS_LIGHT_SHADOWS=1` | The menu's Lighter shadows, for the run; `0` holds it off. |
| `RX_VK_DRS=1` | The render scale steps down when the GPU falls behind. Each step makes the game's render targets again, so expect a short hitch. |
| `HOS_PS5_KICK=1` | A helper thread starts the GPU's work. The riskiest switch here: try `2` first, which switches between both ways and compares them in the log. |
| `HOS_PS5_STATS=1` | All statistics of the console part in the log. They cost time, so they are off in play. |
| `RX_VK_FB_PACK=1` | Grass and foliage draws share one buffer, dealt out on the GPU. Needs the prepared package's renderer kernels. |
| `RX_VK_FB_RESUME=1` | A render pass goes on after that compute work without a full wait. It relies on an order Vulkan does not promise: look for flicker. |

## ROMFS overrides and controls

Place a locally supplied ROMFS override in `mods/<name>/romfs/` under the application folder. A name starting with `_` or `-` disables that mod. Use one override per affected game file to avoid conflicts, for example when combining historical shadow or colour adjustments. The builder can generate PlayStation button prompts from your game data. With those assets present, `button_prompts=4` selects them. [ROMFS mod handling](../host/mods.c), [Motion controls](ps5-motion-controls.md)

A fresh public checkout contains an empty `title/mods/` directory. It does **not** include Oberon's enabled `PerfCombo` and `Saturation115` game-derived replacements, or its disabled alternatives. `PerfCombo` reduced sun-shadow reach to 200 m with two cascades and faded NPC shadows over 13–16 m; `Saturation115` enabled the game's colour correction at saturation 1.15 with a neutral tint. The disabled alternatives were `_PerfShadow500`, `_PerfShadow200`, `_PerfShadowLite` and `_Saturation130`. The six configurations contained seven game-derived files in total.

If you have your own copies, place their mod folders under `title/mods/` before building; the worker copies them into the title. `python3 -I ps5/tools/perf_combo.py /path/to/oot.nup --on` makes the `PerfCombo` shadow change from your own game file and puts it in `title/mods/PerfCombo` for the next build. Without `--on` it is written as `_PerfCombo`, which is off. No build runs it by itself. Distant sun and character shadows disappear earlier with it. Without them, the public build uses the game's original shadow and colour settings, so Oberon's measurements and the earlier local candidate's modded appearance do not describe that fresh build. Keep only one shadow configuration and one saturation configuration enabled at a time.
