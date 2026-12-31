# Base PS5 memory limits

The candidate's executable links and passes local SELF inspection. The numbers below are from that link. In-game memory pressure and the rendering profile's frame pacing still need PS5 measurements.

| Check | Candidate | Configured limit |
| --- | --- | --- |
| Zero-filled writable segments (`.bss`) | 171.6 MiB | 176 MiB by default (`PS5_BSS_LIMIT_MB`), about 4.4 MiB of headroom |
| Mapped executable span | 630.2 MiB | 720 MiB flexible pool in `sce_sys/param.json`. The linker subtracts a 2 MiB system allowance, leaving 87.8 MiB above the executable, and requires at least 64 MiB free by default (`PS5_IMAGE_MARGIN_MB`). |
| Optimized shader address table | About 41.2 MiB of additional GPU, CPU and owner storage over the previous physical table | Allocated at runtime when the optimized path is admitted |
| Texture dimension | 1,024 texels for the managed PS5 texture dimension threshold | The runtime clamps this threshold at 1,024, as Oberon did. A 2,048 experiment was reported to crash that console. |

The linker checks the writable segment's zero-filled bytes and the complete loader-mapped span, which also includes code and read-only data. Oberon documented `EXECFAIL 12` and a system-process crash when an executable could not be loaded within the flexible-memory budget. Keep the link guardrails in place. Move large static buffers to bounded heap allocations and verify their fallback behavior before increasing runtime storage. [Linux linker](../ps5/tools/link.sh), [Windows linker](../ps5/tools/link.py), [Title metadata](../ps5/sce_sys/param.json)

### The program is smaller now: about 60 MB may go back to the game

The table above is from a link before this port. Since then the game's code got smaller: 396 MB before, 334 MB now, counted in the compiled files with the same settings (30 December 2026; about 50 MB of it is `RX_FP_NATIVE=2`). It has not been linked yet.

The console keeps `flexibleMemorySize` in [param.json](../ps5/sce_sys/param.json) (720 MiB) apart for the program. What the program does not use there is lost to the game. So after the first good start:

1. Read the linker's line `executable image X MB of 720 MB the title's flexible memory (Y MB spare)`.
2. Read the lowest value in the log's `[ps5] flexible memory: ... free (least so far ...)` after half an hour of play, and note the `direct pool` in the same line.
3. Lower `flexibleMemorySize` by 64 MiB (67108864) and build again. The linker still stops when less than 64 MiB would be spare.
4. Start the game. `direct pool` should be larger by about the same amount. If it is not, or if the console refuses to start the game, put the old number back.

Nobody has tried this yet, Oberon included. That a smaller number makes the direct pool larger is an expectation, not a measurement.

## Runtime memory and rendering

The game, texture pools, driver and renderer share the title's runtime memory. The earlier base PS5 setup reported 12,016 MiB of direct memory for the title. The executable's 87.8 MiB mapping headroom describes the launch check. It cannot predict available GPU memory in a heavy scene. The PS5 defaults include `RX_VK_VRAM_MB=1536` with `HOS_PS5_RENDER_MB=3072` (1280 with 2560 before; not yet measured on a console), `HOS_PS5_TEX_RESERVE_MB=768` and `HOS_PS5_MEM_LOW_MB=384`. These configure texture budgeting and low-memory handling. [Direct memory](../host/ps5/win32_ps5.c), [PS5 defaults](../host/hos_main.c), [Texture limit](../gpu/vk/vk_texture.cpp)

The base PS5 uses compute fallback for mesh and task shading. Higher internal sizes, presentation buffers and larger shadows can increase pressure. The 1080p profile renders the 3D at 720p, which reduces internal render work and memory. [Profile selection](configuration.md#fixed-profiles)

## What each profile adds

These figures are **computed from the code** (image sizes and formats) or taken from Oberon's logs. None has been measured on a console with this build. They are in MB, against the build before this port.

| Profile | Added | Expectation |
| --- | --- | --- |
| `1080P-FSR1-60` | 65–150 | Fits. |
| `4K-FSR1-30` | 65–150 | No worse than before: about as much is given back when memory is short. |
| `1080P-FSR4-60` | 200–290, and 65–225 for the larger 3D | Tight when an area loads. |
| `1080P-FSR4-FG60` | 395–480, and the same for the larger 3D | Not shown to fit. Generated frames start only with 896 MB free. Below that the game runs at a plain 30. |
| `1440P-FSR4-FG60` | about 165 more than `1080P-FSR4-FG60` | Not shown to fit. FSR 4 takes 114 instead of 64, the generated frames about 310 instead of 192. |
| `4K-FSR4-30` | about 365 more than `1080P-FSR4-60` | Not shown to fit. FSR 4 takes 254 instead of 64, the game's own render targets 686 instead of 512. Generated frames at 4K would take about 620 more, so they are off. |

FSR 4 takes about 133 MB: 63 for its layers and history, 38 for its inputs, 32 for the motion of characters and objects. Generated frames take about 192 MB: 64 for the frames, 57 for FSR 3.1's interpolation, 71 to keep the HUD out of them.

`1080P-FSR4-FG60` therefore sets `RX_VK_VRAM_MB=1280`. If generated frames still do not start, `RX_VK_FG_HUD=0` saves 71 MB, at the cost of a less steady HUD in them.

With too little memory for FSR 4 the game's picture is stretched without an upscaler, at the same 3D size, and FSR 4 is tried again every 600 frames. Lines to look for in the log: `AMD FSR 4: … no room`, `fsr3fi: its images … wait for free memory`, and `actor motion: … KB of poses`, which shows how much of the 32 MB for motion is really used.

## Does writing to the drive hold up an area's load?

This is not known yet. The log has two lines a minute for it, with `HOS_KLOG=1`:

- `cold store: this minute … MiB read from the game's package`: how much the game read and how much was written, and the busiest second of each with what the other did in it.
- `cold store: the window's lock held to prepare a chunk …`: how long other threads could not get new memory.

`HOS_PS5_SWAP_WANT_MB` moves the point where writing begins. No profile changes it from 1024:

| Value | Writing begins at | When to try it |
| --- | --- | --- |
| 512 | 1,280 MB free | Stutters on camera turns, and much `read back` next to `written out` in the `cold store` lines |
| 1024 | 1,792 MB free | Built in |
| 1536 | 2,304 MB free | `memory short` or `memory guard: emergency` in the log, or generated frames that do not start. Oberon measured stutters of 19 to 32 ms on camera turns with it |

Oberon's measurement was made at 1,100 to 1,585 MB free, before its store began writing early. 1024 may therefore show such stutters too.

Up to 16 MB a second is written while more than 768 MB are free, up to 64 below that, and up to 128 in the memory guard's emergency (under 384). The build before this port wrote at most 16 between 768 and 384. The 64 are Oberon's.

## Historical Oberon measurements

The older 1536×864 handheld-size test at 1080p output reported 646 MiB minimum free memory, 1,370 MiB median free memory and about 8.4 µs of replay per draw on its tested route. Its docked 1080p trials cost roughly 130–450 MiB more, and higher 1440p internal settings increased pressure further. These measurements describe the original Oberon configuration and test route. The current 1080p and 720p Lossless profiles require fresh measurements. [Performance validation plan](reviews/2026-12-03-runtime-performance-validation.md)
