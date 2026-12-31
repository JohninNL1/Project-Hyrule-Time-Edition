# Frame generation and pinned PS5 driver

## Fixed pacing and resource lifetime

The fixed-rate path in `gpu/vk/vk_framegen.cpp` now carries a game-present timestamp and wait time through the replay job into the display set. It uses a fixed clock while the capped game keeps up, falls back under load, and skips synthetic frames that cannot fit a FIFO refresh. The adaptation follows four Longshot changes as one group.

| Longshot change | Contract carried into the PS5 route |
| --- | --- |
| `645d58e6` | Give interpolation phases their own presentation times, account for GPU delay, and prepare the next set with bounded slot ownership. |
| `6438c2ef` | Extend fixed-rate behavior to FIFO, bound set size and handle unknown refresh. |
| `02a2e4f0` | Omit synthetic phases the refresh cannot show and keep game pacing independent of those skipped phases. |
| `a845154d` | Use game-thread present timing, with a smoothed handover lag, below-cap detection and hitch rules. |

The replay/present owner runs idle cleanup after it queues current work. Adapting Longshot and Plus `382a3d67` and `70d22cf1`, 120 unused presents can release shared interpolation images and an idle backend context. Busy sets and queued GPU work drain before destruction. FSR's use is tracked independently, including its 2×-only eligibility in this tree. Thus a switch to another multiplier can retire unused FSR allocations. `framegen_on()` remains a read-only predicate, so the display thread does not enter the cleanup wait.

The native checks cover [fixed game timing](../../tests/test_framegen_fixed_pace.py), [FIFO capacity](../../tests/test_framegen_fifo_cap.py), [idle policy](../../tests/test_framegen_idle.py) and [display/GPU ownership](../../tests/test_framegen_idle_lifetime.py). They include mid-record Off and 2×→Auto/3×/4× transitions.

## SDR Lossless + FSR1

The optional Lossless build adapts SpaceAnimalsRecomp's protected history and slot model and ps5-mvfg's Vulkan backend. Optical flow takes consecutive real SDR images as input. On a pause, cut, gap or invalid history it can present the real frame while generation restarts. Next, FSR1 EASU/RCAS can scale both real and synthetic output before the output-size overlays when the display extent is larger than the source. Same-size output skips EASU/RCAS. Native 1080p and optional 720p profiles target 30 real to 60 displayed frames/s. Auto mode prefers a supported 16:9 mode at or above 59 Hz, then larger area up to 3840×2160, then refresh closest to 60 Hz at equal area. A display can expose lower modes. See [configuration](../configuration.md).

Local integration lives in `vk_lossless.cpp`, `vk_fsr1.cpp`, `vk_framegen.cpp`, `host/ps5/hos_sdl_ps5.c` and the associated loaders. Format/entry-point/allocation admission can leave the ordinary real-frame and scaling path available. The runtime loads a verified local native shader pack for Lossless. The DLL is never executed on PS5. Public FSR1 code carries its own source notices. [LSFG source](../../gpu/third_party/lsfg-vk/SOURCE.txt) · [FSR1 adaptation](../../gpu/vk/shaders/fsr1/ADAPTATION.md)

The SpaceAnimalsRecomp PS5 working files were audited while its checkout was at `6c34c495` and later published at `5b47bdc4`. Its earlier console run measured mean GPU costs of 0.7416 ms for generation and 1.4448 ms per 1080p→4K FSR1 output image. Those measurements omit normalization, presentation and CPU/game work, and that run included pauses and backoff. Project Hyrule has no equivalent console timing or demonstrated 30→60 cadence. [SpaceAnimalsRecomp evidence](https://gitlab.com/johninnld/spaceanimalsrecomp-ps5/-/blob/5b47bdc4d9a22c513157d058608fa62ca66b0950/ps5/evidence/fsr1-output-2026-12-03.txt)

## Pinned driver

The candidate linked the bundled PS5_Vulkan fallback archive `deps/PS5_Vulkan/.deps/native/radv-release/lib/libvulkan_radeon.ps5.a` at Mesa revision `0f86253f674c425052948eb3cb116c81e646a734`, built with SDK pin `b83202be73e930050e00de0f1b4d9ec46c0391bf`. The archive SHA-256 `33c1bb3206e10472645a08edd0dcf7a7c5ff75d657a9e864df510f39fa98f450` matches the bundle's provenance record. The review used the pinned Mesa source instead of its later working tree. [PS5 Mesa revision](https://github.com/mihawk-99/PS5_Mesa/tree/0f86253f674c425052948eb3cb116c81e646a734)

| Upstream fix | Pin-specific finding |
| --- | --- |
| `13786f13` · sparse unbind | The reported desktop fault involves Linux GEM_VA2 and its zero buffer. PS5 `radv_ps5_bo.c` routes unbind to `radv_ps5_vrange_unbind()` in `radv_ps5_platform.c`, which maps pieces bounded by `RADV_PS5_LARGE_BYTES`, the size of its 2 MiB zero block. |
| `75659447` · Anti-Lag mutex and PRESENT stage | This build of `radv_physical_device.c` omits `VK_AMD_anti_lag`. The renderer gates its driver calls on that extension. The upstream lock/stage change has no active route with this pin. |

The HDR path is a separate format group. See [remaining renderer dependencies](2026-12-03-remaining-renderer-dependencies.md) for the MihawkGen RGBA8 requirement and the missing 10-bit and scene-target work.
