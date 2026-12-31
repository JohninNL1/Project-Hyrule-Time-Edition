# Longshot Oberon 4.6.0 and upstream Longshot: a verdict for each change

Sources: Longshot Oberon 4.6.0 with its developer notes, and [Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot) from `b4d56f52` to `2ff44de1c` with `docs/dev`. Project Hyrule stays the authority: nothing was rebased or copied over as a whole. Each change was read, given a verdict and ported by hand.

**Nothing here has run on a console yet.** No speed is claimed for this build. Figures marked *Oberon* or *Longshot* come from their own logs or notes. "Checked" means a test, a comparison or a run on a PC or Mac. "Compiled" means that it compiles for the PS5 and that no test reaches it.

Three rules decided many verdicts:

- **The start stays as fast as it is.** The console translates, rewrites and compiles nothing for the first time. New shaders come from the package made on the PC, and are left out when it does not hold them.
- **Our own work stays**: the global page table, descriptor staging, capture order, texture load-ahead, sync table compaction, the movie worker, frame pacing, file permissions and motion input.
- **Oberon's hidden checks are not ported.** Version 4.6.0 has code in several files that stops a modified build. Those files were read and ported piece by piece, without that code.

"Off with" names the switch and the value that gives the old behaviour. [Settings](../configuration.md) describes the ones worth trying first.

## 1. FSR 4 and frame generation

| Change | Verdict | Checked by | Off with |
| --- | --- | --- | --- |
| FSR 4 as the upscaler, shaders prepared on the PC | In. Used by the two FSR 4 profiles | [test_fsr4_room](../../tests/test_fsr4_room.py), kernel package read by a second process that may not compile | another upscaler in the menu |
| FSR 4 without free memory for its 63 MB | In, changed: the picture is stretched. Oberon takes FSR 3.1 there, which needs 96 MB more without asking | same test | - |
| Frame generation uses the upscaler's motion vectors, depth and jitter, also with FSR 4 | In. Before, it had a pass of its own that knew only the camera's motion | read in the code, compiled | `RX_VK_FSR3_SHARE_INPUTS=0` |
| Motion of skinned characters: hair, face, arms and boots | In | [test_dlss_actor](../../tests/test_dlss_actor.py) | `RX_VK_DLSS_ACTOR_U4=0` |
| Motion of models with 2, 3, 6 or 7 bones | In | same test | `RX_VK_DLSS_ACTOR_PAD_FIX=0` |
| Characters that stand still are skipped | In | compiled | `RX_VK_DLSS_ACTOR_SKIP_STILL=0` |
| Motion of held and thrown things, doors and platforms | In | compiled | `RX_VK_DLSS_ACTOR_RIGID=0` |
| Lens of Truth has its own motion | In | compiled | `RX_VK_LENS_FG=0` |
| HUD kept out of the made frames | In | Mac run with a made-up scene: 52 dB with it, 28 dB without | `RX_VK_FG_HUD=0` |
| No copies in and out of the interpolation | In | Mac run: same picture to the bit | `RX_VK_FSR3_ZERO_COPY=0` |
| Barriers that name what they order | In | Mac run: same picture. Metal is no proof for the PS5's caches | `RX_VK_FG_FAST_BARRIER=0` |
| Motion search at half resolution from 1080p (#3374) | In. *Longshot*: the search was 44 % of the pass | Mac run: -0.09 to +0.12 dB | `RX_VK_FSR3FI_HALF_OF=0` |
| Scene changes told by the camera, not the histogram | In | Mac run | `RX_VK_FSR3_SCD_TRUST_CAM=0` |
| Guards for things close to the camera | In | Mac run | `RX_VK_FSR3_NEAR_TUNE=0` |
| Images refused for lack of memory are asked for again | In | [test_framegen_rules](../../tests/test_framegen_rules.py), Mac run | - |
| No made frames where the screen has no room for them | In. At a cap of 60 on a 60 Hz screen they only cost time | [test_framegen_rules](../../tests/test_framegen_rules.py) | `RX_VK_FG_IDLE=0` |
| Frame held in menus and at camera cuts | In | same test | - |
| Priority of the thread that shows the frames | In | compiled | `RX_VK_FG_DISPLAY_PRIO=0` |
| Sun shadows and depth under the upscaler's jitter (#4434, #3699) | In | [test_jitter_bias](../../tests/test_jitter_bias.py) | `RX_VK_SUN_JITTER_BIAS=0`, `RX_VK_JITTER_TIE_BIAS=0` |
| FSR 3.1: accumulation in half precision, cheaper inputs (#4673, #4674) | In, only from the package | compiled for the PS5's GPU | `RX_VK_FSR3_ACCUM_FP16=0`, `RX_VK_FSR3_SEC_FAST=0` |
| Moving HUD parts tracked by themselves | Left out. Speech bubbles move at the game's own rate. Oberon turned it off again under FSR 3.1 | | |
| Full-screen fades modelled in made frames | Left out for now: late refinement | | |
| Inputs for cutscenes without gameplay upscaling | Left out for now: camera motion only | | |
| Interpolation on the async compute queue | Left out. Oberon's own notes contradict each other on whether the queues overlap | | |
| Oberon's own third interpolator, particle motion, effects mask | Left out: replaced by FSR, off at Oberon, or judders by its own notes | | |
| 120 Hz output | Left out: not tested by Oberon itself | | |
| Lossless 3.1 and 4 from the user's DLL | Left out: Oberon translates the DLL's shaders on the console | | |
| Motion of grass and turf (#4044, #4676) | Left out: patches programs at run time | | |

## 2. Reaching 60 fps: the renderer's CPU time

| Change | Verdict | Checked by | Off with |
| --- | --- | --- | --- |
| Compact recorder packets and a short ring (#2968) | In | [test_recorder_fast](../../tests/test_recorder_fast.py) | `RX_VK_RECORDER_FAST=0` |
| Resets and begins of command buffers on the recorder (#3492) | In. *Longshot*: about 0.2 ms a frame | compiled | `RX_VK_RECORDER_SLOT_BEGIN=0` |
| Old images and buffers freed without waiting for the recorder (#3328, part of #4025) | In | [test_recorder_fast](../../tests/test_recorder_fast.py) | `RX_VK_RECORDER_RETIRED=0`, `RX_VK_DEAD_PAST=0` |
| Pipeline looked up by what changed (#2991) | In | [test_draw_fast](../../tests/test_draw_fast.py) | `RX_VK_PIPE_FAST=0` |
| Lean commands and lean admission of a draw (#2949, #3048) | In | same test | `RX_VK_CMD_FAST=0`, `RX_VK_DRAW_OVERHEAD_LEAN=0` |
| Push constants in one piece | In | same test | `RX_VK_PUSH_WORDS_BULK=0` |
| Texture descriptions remembered and fetched ahead | In | same test | `RX_VK_TEX_DESC_MEMO=0`, `RX_VK_TEX_PREFETCH=0` |
| Uniform updates with small gaps joined (#2952) | In | compiled | `RX_VK_UB_GAP8=0` |
| Map of the GPU's writes by chunk (#3001) | In | [test_chunk_map](../../tests/test_chunk_map.py) | - |
| Driver bank words and texture handles by small programs | In | [test_bank_words](../../tests/test_bank_words.py) | `RX_VK_BANK_WORDS=0`, `RX_VK_HANDLE_EVAL=0` |
| Descriptor pools made ahead, after the first picture | In. About 16 MB | compiled | `RX_VK_DESC_POOL_SPARES=0` |
| Pipelines let go by number, not by area alone | In, 2,500. *Oberon*: 481 of 500 waits were for pipelines let go before | compiled | `RX_VK_PIPE_KEEP=0` |
| Submits on a thread of their own | In | [test_submit_queue](../../tests/test_submit_queue.py) | `RX_VK_SUBMIT_THREAD=0` |
| Size of each part by the GPU's backlog (#3903) | In | [test_draw_fast](../../tests/test_draw_fast.py) | `RX_VK_PART_ADAPTIVE=0` |
| Waits of a present settled first (#4025) | In | compiled | `RX_VK_PRESENT_SETTLED_WAITS=0` |
| Priority of the pipeline workers | In | compiled | `RX_VK_WORKER_NICE=1` |
| The renderer on a thread and core of its own | In, **off**. By itself it does not overlap with the game: *Oberon* measured 20.2 ms and 7.8 ms one after the other, and once a loss from 60.6 to 41.7 fps. It needs 290-430 MB more | [test_turbo_reads](../../tests/test_turbo_reads.py) | leave out `RX_VK_TURBO` |
| **Game and renderer overlap** (the console's order of a frame) | In, **off**, only with the item above. No speed is measured yet, and its Vulkan half has run on no GPU. It switches itself off for the session when a program is not in the package, and pauses while less than 768 MB are free | [test_console_order](../../tests/test_console_order.py), [test_console_order_hooks](../../tests/test_console_order_hooks.py) | leave out `RX_VK_OVERLAP2` |
| Wait between dispatches left to the game's own barriers (#4224) | In, off. On in `1080P-FSR4-60` only | [test_dispatch_wait](../../tests/test_dispatch_wait.py) | `RX_VK_DISPATCH_WAIT=1` |
| Lean barriers | In, off. On in `1080P-FSR4-60` only. Read against the pinned driver's source | [test_barrier_lean](../../tests/test_barrier_lean.py) | `RX_VK_BARRIER_LEAN=0` |
| Resolution that follows the load | In, off: each step makes the game's targets again, a short hitch | [test_drs](../../tests/test_drs.py) | leave out `RX_VK_DRS` |
| Order gate between CPU signals and submits | In, off: needs a console first | compiled | leave out `RX_VK_GATE_SIGNAL` |
| Plants' draws in batches of up to 8, with fewer barriers | In | [test_global_table_binding](../../tests/test_global_table_binding.py) | `RX_VK_FALLBACK_OVERLAP=0`, `RX_VK_FB_OPT=0` |
| Plants' draw headers made on the GPU | In, off | [test_fallback_pack](../../tests/test_fallback_pack.py) | leave out `RX_VK_FB_PACK` |
| Summary of written pages (#3611) | Left out after two separate studies. At best 0.1-0.5 ms a frame, about 9 MB more code, stale textures if one writer is missed. Oberon's fastest form lost pages in our test. Look again if the log's `writes collected` is 0.10 ms or more | | |
| Watcher of stopped queues sleeps on an event | Left out: 1.4 % of one core at most (*Oberon*), and a missed wake-up stops the picture | | |
| Mutexes laid out and fetched ahead | Left out: 0.19 ms of one thread (*Oberon*), and it moves the objects our own table compaction moves | | |
| Runs of draws replayed as a whole | Left out: goes past our global page table | | |
| Leaner shader code made while loading | Left out: rewrites shaders on the console | | |
| Parallel replay | Left out. *Longshot* removed it: it lost on nearly every PC | | |
| Occlusion queries | Left out. *Oberon*: they cost 4-5 ms a frame in the Market | | |
| Early fences, presents ahead, scattered flow, deeper batches | Left out: slower or unstable by Oberon's own logs | | |
| Moved textures keep their image (#4485, #4567, #4743) | Next step, not in this port: about 600 lines and five hooks in the game code | | |

## 3. Memory

| Change | Verdict | Checked by | Off with |
| --- | --- | --- | --- |
| GPU progress count read in the right order | In. The race is there in the pinned driver's source | [test_ps5_driver_wraps](../../tests/test_ps5_driver_wraps.py) | `HOS_PS5_SEQ=0` |
| Driver memory freed 20 ms late | In | same test | `HOS_PS5_GPU_FREE_MS=0` |
| No permission call where the GPU has access already | In | same test | `HOS_PS5_GRANT=1` |
| Clock from the processor's counter, shorter wait sleeps | In | same test | `HOS_PS5_CLOCK_WRAP=0`, `HOS_RADV_WAIT_SLEEP_US=0` |
| Submit helper thread in the driver | In, off: high risk | same test | leave out `HOS_PS5_KICK` |
| Imported pages given back under pressure | In | [test_play_submits](../../tests/test_play_submits.py) | `RX_VK_IMPORT_PS5_FIX=0` |
| Imports of dropped pools given back (#3438), overlapping pools (#3435) | In | [test_guest_pool_table](../../tests/test_guest_pool_table.py) | `RX_VK_DEAD_IMPORTS=0` |
| The memory guard's emergency ends again | In | [test_ps5_cold_store](../../tests/test_ps5_cold_store.py) | `HOS_PS5_TROUBLE_CLEAR_MB=0` |
| Cold store: later, less, in longer runs | In | same test: 21 scenes step by step, 28 planted faults, all noticed | `HOS_PS5_COLD_RUN=0`, `HOS_PS5_PIN_COUNT=0` |
| Seven older faults in the cold store, found by that test | Fixed. They were in this port before, and some could change the game's memory: see below | same test | - |
| What is read back from the drive is compared with what was written | New | same test | `HOS_PS5_SWAP_CHECK=0` |
| Free memory known without a walk | In | same test | `HOS_PS5_ROOM_COUNT=0` |
| Textures of the last area let go behind a load's black screen | In, with stricter rules than Oberon's for what counts as a load | [test_area_load](../../tests/test_area_load.py) | `RX_VK_ZONE_PURGE=0` |
| Which textures go first when memory is short (#2810 and Oberon's rules) | In | [test_texture_rules](../../tests/test_texture_rules.py) | `RX_VK_EVICT_SIEVE=0`, `RX_VK_EVICT_BAND_MB=0` |
| Target pool by free memory, dead targets let go (#4175, #3259) | In | same test | `RX_VK_POOL_BY_ROOM=0`, `RX_VK_STALE_ALIAS=0` |
| Limits: textures 1,536 MB, all of the renderer 3,072 MB | In | computed, see [memory limits](../memory-limits.md) | `RX_VK_VRAM_MB=1280`, `HOS_PS5_RENDER_MB=2560` |
| Larger blocks in a heap of their own, heap on 2 MB lines | Left out: a new allocator under everything, for a gain that comes mostly from pipelines we do not compile | | |
| Copies between compressed formats by a draw | Left out: doubles the memory of opaque textures | | |
| Textures up to 1,536 or 2,048 | Left out: 237 MB more; 2,048 crashes by Oberon's notes | | |

The cold store moves game memory that nothing has touched for minutes to a file on the drive. The faults fixed on 2026-12-29:

- 64 KB of memory was lost for each unit moved to make room, when the write after it did not go through. The same for a unit that had been given back and used again in the meantime.
- A read from the drive that failed once came back as zeros. It is tried four times now, and a failure is logged as `FATAL`.
- A unit about to be opened could lose a write, or make a file read fail.
- A unit being read back was reported as empty.
- A thread could wait for ever on a unit, and a late write was taken for a crash.

The test replaces the console's own calls, so errors of the real drive are not covered.

## 4. Textures and pipelines

| Change | Verdict | Checked by | Off with |
| --- | --- | --- | --- |
| Texture encoders from the package | In. They were compiled on the console before | package read without compiling | - |
| Better BC1, BC3 and BC7 encoders | In. +0.4 to +4.6 dB, with one loss: transparency of cut-outs, 45.4 to 43.5 dB | Mac GPU, old against new | - |
| ASTC levels in batches | In. **This code never ran on a GPU** | placement only: [test_texture_rules](../../tests/test_texture_rules.py) | `RX_VK_ASTC_BATCH=0` |
| Compressed textures untiled on the GPU | In | same test runs the shader's text | `RX_VK_GPU_UNSWIZZLE_BC=0` |
| Characters and full-screen passes wait up to 6 ms for a pipeline | In: no white or see-through hero, no flash at the water. Never leads to a compile | compiled | `RX_VK_CHAR_PIPE_SKIP=1`, `RX_VK_FS_PIPE_SKIP=1` |
| Large still shadow maps wait for their pipeline | In: a caster left out stayed missing | compiled | `RX_VK_STATIC_MAP_WAIT=0` |
| Movie scaling and three rare passes from the package | In | [test_pass_kernels](../../tests/test_pass_kernels.py) | - |
| Large textures searched for transparency by three threads | In, without Oberon's cache file | same answer as one thread on 420 textures: [test_alpha_scan](../../tests/test_alpha_scan.py) | `RX_VK_ALPHA_THREADS=0` |
| Real depth layouts | Left out: every depth barrier changes, and no gain is given | | |

## 5. Faults in the picture

| Change | Verdict | Checked by |
| --- | --- | --- |
| Uniform bank taken as current when only its start was compared (#3875): flickering icicles in the ice cave | In | compiled |
| Counted draw with a maximum of 0 drew one (#4244) | In | compiled. `RX_VK_COUNT_ZERO=0` |
| Dispatches under conditional rendering (#4733) | In | compiled. `RX_VK_DISPATCH_GATED=1` |
| Upscaler inputs lost to an eviction (#4735), a stretch into the wrong image (#4813), temporal upscaling at 100 % (#3722) | In | compiled |
| Missing letters (#3679, second half) | In | compiled |
| Light table's length when it does not start at 256 bytes | In | [test_turbo_reads](../../tests/test_turbo_reads.py) |
| Two cache saves at once (#3560) | In | compiled |
| Missing `nvnCommandBufferReportValue` (#4732) | In | [test_nvn_report_value](../../tests/test_nvn_report_value.py) |
| Translator: far trees blink from Death Mountain (#3950), black Phantom Ganon paintings (#3913), red line at the Market's water (#4366), white grass at Lon Lon Ranch (#4187), and #2865, #3039, #3815, #3214 | In. The shaders are translated anew, so the next build needs a full preparation on the PC | each part's own test fails without it |
| Missing walls, a table window at the wrong place | Already right here: our translator, table and package share one layout | |
| Guarded texture write-back (#4499) | Left out: 500 lines at medium to high risk | |

## 6. Gameplay, sound and saves

| Change | Verdict | Checked by | Off with |
| --- | --- | --- | --- |
| Crash in the sound's stop queue, seen in the adult forest (#3474) | In | [test_oot_gameplay_fixes](../../tests/test_oot_gameplay_fixes.py) | `HOS_SOUND_QUEUE_LOCK=0` |
| Trial of the Hero with a full pouch ends the game (#4640) | In | same test | `HOS_TEXT_FLAGS_ROOM=0` |
| Ocarina: note buttons ignored, the frogs and Pierre (#4280, #4749) | In | same test | - |
| Sages' voices cut off by fast text (#3177) | In | same test | `HOS_TEXT_ALOUD_PACE=0` |
| Occlusion culling in host code (#2903) | In | 1,410,000 comparisons with the game's own code, translated and as the original ARM64, none different; [test_oot_occ_raster](../../tests/test_oot_occ_raster.py) | `HOS_NATIVE_OCC_RASTER=0` |
| A character's shadow map keeps one size (#2895) | In. *Oberon*: 71,921 targets made and thrown away in one session | [test_oot_gameplay_fixes](../../tests/test_oot_gameplay_fixes.py) | `HOS_SHADOW_SIDE=0` |
| A save that fails keeps the earlier one (#4553) | In, extended: flushes are checked, and a power cut restores the earlier save | [test_save_kept](../../tests/test_save_kept.py) | `HOS_SAVE_KEPT=0` |
| Gyro aim drifts diagonally (#3443) | In | [test_motion](../../tests/test_motion.py) | - |
| The game runs fast after a hitch (#4387) | In | [test_host_gameplay_fixes](../../tests/test_host_gameplay_fixes.py) | `HOS_REALTIME_STALL=0` |
| An imported console save aborts (#3959) | In | same test | `HOS_GUEST_CSRNG=1` |
| Look-up returned a finished thread (#2457) | In | same test | - |
| A recording freed while a submit reads it (#4051) | In | [test_nvn_copy_readers](../../tests/test_nvn_copy_readers.py) | `HOS_NVN_COPY_READERS=0` |
| Array binds check their whole span (#2018) | In | [test_nvn_bind_span](../../tests/test_nvn_bind_span.py) | - |
| Filter effects on the sound (#3476) | Filter in. Reverb and delay left out | [test_audio_mix_biquad](../../tests/test_audio_mix_biquad.py), not judged by ear | `HOS_AUDIO_NO_EFFECTS=1` |
| Cutscenes follow their movie, steady period of the screen | In | [test_movie_sync](../../tests/test_movie_sync.py) | `HOS_MOVIE_SYNC=0`, `HOS_VI_SCREEN_RATE=0` |
| Save lists, option lists and dialogs count as the pause menu: the renderer took them for an area's load, or made frames of them | In | [test_area_load](../../tests/test_area_load.py) | `HOS_MENU_CHAIN=0`, `HOS_MENU_MORE=0` |
| Online service's thread is not started. *Oberon*: one start in four crashed there | In | compiled | `HOS_NPLN=1` |
| Clock frequency register (#4454) | In, **without effect**: this game never reads it | counted in the game's code | - |
| **Seven more null guards** in the actor jobs and lists: crashes while saving and loading areas | In, 12 places in all. Five of the new ones were run against the original ARM64 code: 200,000 cases with the entry there, none different; with it missing, the original crashes at just these places. The other two were read | the build stops if one is missing (section 7) | - |
| Answer to a wait on a sync that was never fenced (#4729) | Left out: two sources disagree, and no fault is known | | |
| List of ended effects (#4471), owned horse (#3842) | Left out: only reachable with mods | | |
| Host version of the cloth (#2036), menus at 60 fps (#3507) | Left out for now: large, and no gain in play is shown | | |
| 5.1 sound, HD rumble, light bar, trigger feel, controller speaker, microphone | Taken on 2026-12-31, after pull request 20 and Oberon 4.6.0. Each has its own test; none has been tried on a console yet | | |
| Saves per console user, HDR | Left out: features, not speed or faults. HDR changes the renderer, so every shader would have to be prepared again | | |

## 7. The game's own code

A new translation of the game is needed for the changes in section 6 anyway. These go into the same one.

| Change | Verdict |
| --- | --- |
| The build stops when a patch of the game code no longer finds its place | In: 144 counts in `nx2/lift_guard.txt` ([test_lift_guard](../../tests/test_lift_guard.py)). `A64_LIFT_GUARD=0` only prints them |
| Very small numbers count as zero on the game's own threads, as on the Switch | Fixed, not run on a console yet. Since our translation changed on 2026-12-05, the game switched this mode on as each of its threads started, but the processor was not told. Oberon's tool has the same pattern. The build now stops when it is missing. Off: `HOS_FPCR_SYNC=0` |
| Float results stay in vector registers. *Oberon*: 27-33 % of the game's time in the village is such code | In, on. Changes how a result is stored, never how it is computed: 757,619 places in the game. Off when the game is translated: `A64_SCALAR_FP=0` |
| Float helpers as host instructions in the most used functions | In, on. The 680 most used functions shrink from 8.06 to 4.32 million instructions (-46 %), counted in the compiled files; no frame rate measured. All of the game's code: 396 -> 334 MB together with the shared page marks, which [may free memory](../memory-limits.md#the-program-is-smaller-now-about-60-mb-may-go-back-to-the-game) in a later step. Two separate comparisons with real ARM64 instructions found no wrong value (3.0 and 10.5 million runs). The PC side of both ran in an emulator, not on the PS5's kind of processor; 8.4 million of those runs were also compared with the processor manual's rules, and no value differed. In whole functions, 177,055 runs, 90 differ from ARM, 139 before; 4 of them are new and start from a NaN, infinite or huge values. Two things are not ARM's: some bits of a NaN, and 2^-126 where ARM flushes to 0; both as before. Oberon's own version also lost the sign of some NaNs, which this game compares as integers; ours keeps it. Off at build time: `RX_FP_NATIVE=1` |
| Shared page marks in functions with local registers | In: 682,799 of 1,055,522 stores share a mark, 409,305 of 600,943 before ([test_mark_groups_locals](../../tests/test_mark_groups_locals.py)). Off at build time: `A64_MARK_LOCALS=0` |
| Level of detail, foliage and fog of the handheld mode while docked | In, **off**: `HOS_HANDHELD_LOD=1`, `HOS_HANDHELD_FOLIAGE=1`, `HOS_HANDHELD_FOG=1`. It shows less. What it saves is not known. By its source the first one does nothing in Oberon |
| Shorter sun shadows and earlier fading of character shadows, from the user's own game file | In as an option, off: `ps5/tools/perf_combo.py`. It shows less. What it saves is not known ([test_perf_combo](../../tests/test_perf_combo.py)) |
| Compiler profile that fits the present code | In. Our translation change of 2026-12-05 had cost 559 of the 680 most used game functions their profile. [pgo_carry.py](../../ps5/tools/pgo_carry.py) carries the recorded counts over on the PC: 678 of 680 fit again, all of the counted work, and the compiler rejects none. In the ten most used functions the processor takes 12 % fewer jumps than with the old profile (0.805 against 0.913), worked out, not measured. Code gets 4 % larger there, and four of the ten run more instructions. A wrong count can make code slower, never wrong. A new recording needs a console: [steps](../building.md#record-a-new-profile) |

## 8. What each profile takes

| Profile | Changed |
| --- | --- |
| `1080P-FSR1-60`, `4K-FSR1-30` | Only what is on by default. They stay the ones to compare with |
| `1080P-FSR4-60` (new) | FSR 4 from 1600x900, `RX_VK_DISPATCH_WAIT=0`, `RX_VK_BARRIER_LEAN=1`, `RX_VK_RECORDER_SPIN_US=50` |
| `1080P-FSR4-FG60` (new) | FSR 4, 30 frames of the game and 30 made ones, `RX_VK_VRAM_MB=1280` |

Memory is computed, not measured: [what each profile adds](../memory-limits.md). `1080P-FSR1-60` fits, and `4K-FSR1-30` is no worse than before. `1080P-FSR4-60` is tight. `1080P-FSR4-FG60` is not shown to fit: with less than 896 MB free there are no made frames, and it runs at a plain 30.

## 9. First run on a console

Change one thing at a time, in the same place with the same view.

**The driver is newer too.** Since 2026-12-30 the title links PS5_Mesa `25771336e` instead of `0f86253f`: six commits, all for the PS5. Two fix faults of the base PS5's GPU in geometry work and a crash when memory runs out during a pipeline upload; four change how much free memory the driver reports. So `free` figures in the log can differ from older logs at the same place. The SDK is the PS5_PayloadSDK fork `88d6e41ec` (SDK 0.45).

**Firmware 14.xx** is not tested. The title uses no kernel offsets, so nothing in it is tied to a firmware version as far as the source shows; the launcher that starts it must support the firmware.

1. **It starts and reaches play.** On a hang or GPU fault: `HOS_PS5_GRANT=1`, then `HOS_PS5_SEQ=0`, then `RX_VK_SUBMIT_THREAD=0`.
2. **One save.** The log must have no `fs: save:` line.
3. **The package is used**: `vk: renderer kernels: the PC's` is in the log, and no `compiled here` follows.
4. **Memory**: Hyrule Field, the Market, and five warps between them. Look for `memory guard: emergency` and `memory short`. `NOT read back as written` must never appear.
5. **Flicker in plants, fog or shadows** with `1080P-FSR4-60`: take out `RX_VK_DISPATCH_WAIT=0` first, then `RX_VK_BARRIER_LEAN=1`. In every profile: `RX_VK_FALLBACK_OVERLAP=0`, then `RX_VK_FB_OPT=0`.
6. **Made frames**: a smeared HUD is `RX_VK_FG_HUD=0`; blocks or garbage `RX_VK_FG_FAST_BARRIER=0`; wobbling shadows or water `RX_VK_FSR3FI_HALF_OF=0`.
7. **Wrong patches on ground or walls**: `RX_VK_ASTC_BATCH=0`, then `RX_VK_GPU_UNSWIZZLE_BC=0`.
8. **Textures late after a dark scene**: `RX_VK_ZONE_PURGE=0`.
9. **Occlusion culling** (optional): `HOS_NATIVE_OCC_RASTER=check` in Kokiri Forest logs how many calls the host code took and how many it left to the game's own. Its results were compared on a PC already. The line `the occlusion rasterizer left a call to the lifted code` names the reason when it does not take one.
10. **Something moves or behaves wrongly** (jumps, camera, enemies, cloth): `HOS_FPCR_SYNC=0` first. If it stays, build once with `RX_FP_NATIVE=1`. The game does not need a new translation for that, but the compiler profile then fits only 530 of the 680 functions, so do not judge the speed of that build.
11. **More speed at 60: game and renderer at the same time.** Only when everything above is steady, and with `1080P-FSR1-60` first, which has the most free memory. Add one step at a time, same place and view, and note the frame rate, the free memory and `in blocks in use` of the `[ps5] heap` line after each:
    1. `RX_VK_TURBO=1` and `RX_VK_OVERLAP2=4` together. The first one alone gains nothing and can cost frame rate
    2. `RX_VK_CO_NOWAIT=1` and `RX_VK_CO_DEPTH_OLD=1`
    3. `RX_VK_CO_LATE=1`. This one can draw a wrong frame now and then

    The log's `vk: console order` lines come every 600 frames. Good: near 600 frames `let on once its frame was recorded`, and few waited for in full. `PAUSED just now` is normal after a slow load; `OFF for this session` names its reason. A hang, or flicker that goes away without these lines, means: leave them out.

## 10. Commits left out as groups

Read by title and changed files, and left out together: mirrors of discrete GPUs; variable rate shading, which this GPU lacks; other compilers, systems and headsets; ray tracing; upscalers of other makers; output above 4K or 60 fps; preparation on the player's own machine; Steam Deck and PC tuning; the launcher, the mod interface and its menus; keyboard and mouse; diagnostics, tests and refactoring.
