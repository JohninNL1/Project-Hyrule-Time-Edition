# Longshot renderer source review · 2026-12-03

The audit used [Longshot at `b4d56f52644993466a894bd75e60d69ed0f0bf73`](https://git.magicbean.dev/MagicBeanDev/Longshot/commit/b4d56f52644993466a894bd75e60d69ed0f0bf73). It inspected 120 commits touching `gpu/`, `host/` and `nx2/` since November 24. Mechanical checks covered 63 fix diffs, and semantic review covered 36 renderer, DLSS and profiler candidates. This page records the dispositions after local integration. The [main audit](../rendering-parity-audit.md) pairs applied behavior with tests.

## Adapted here

| Commits | Oberon adaptation |
| --- | --- |
| `f886c407`, `563c1fc1`, `86714a2e` | Storage-pointer tracing excludes Boolean IR. Texture metadata, variant selection and descriptor lookup carry explicit handle shifts. Early tests honor the game fragment flag in live and offline emission. |
| `17437745`, `95475b67`, `28cb22b9` | Replay and collection keep capture order. The existing shadow path remains in use, and SPIR-V write-back preserves adjacent CPU data by patching only changed vectors. |
| `b6e38a13` | View resolution checks depth formats, restores cached formats and supplies supported fallback shapes. Local code retains lit defaults and only retries allocation at serial recording starts. |
| `856e3e34`, `eccb787c` | Camera cuts reset existing temporal and FSR prepare histories. FSR upscaling and AA use the upstream mip LOD offset. |
| `4c8a84c4`, `c7cb5eab` | Counters stop at the log threshold. Spares accept useful returned sizes under the existing budget and reservation rules. |
| `645d58e6`, `6438c2ef`, `02a2e4f0`, `a845154d` | Fixed interpolation uses a game-present clock and fit-to-refresh logic through the PS5 handoff and display owner. [Frame generation review](2026-12-03-framegen-driver.md) |
| `382a3d67`, `70d22cf1` | Idle interpolation cleanup adapted to the local replay owner and FSR's narrower 2× route. [Frame generation review](2026-12-03-framegen-driver.md) |
| `367140e9`, `24a5f409`, `bf71525c` | Subsequent review and implementation added coherent global loads, sync-table compaction and movie decode. [Global loads](2026-12-03-remaining-renderer-dependencies.md) · [Host changes](2026-12-03-host-performance-candidates.md) |
| `bca5fab9` | Checks acceleration along with gyro when detecting frozen sensors. [DualSense bridge](../ps5-motion-controls.md) |

## Changes that depend on other infrastructure

| Commit | Scope in the inspected source |
| --- | --- |
| `796fdb0b` · Program cache stamp | Upstream changes its Program ABI stamp policy. Our `vk_shader.cpp` and `vk_progcache.cpp` still use PS5-specific layout and cache handling, now including the global-table ABI, layout and mode. |
| `9ce61633`, `8efea586` · shared SPIR-V store | Upstream reference/compaction rules concern external SPIR-V store IDs and offsets. Our program cache serializes SPIR-V inline in `vk_progcache.cpp`. |
| `455b0837`, `dec32f72` · HUD inputs | The reduced-output FSR marking and NGX HUD-less recovery depend on upstream's newer HUD mask and upscaler plumbing. The local SDR FSR1 output uses its own post-interpolation path. |
| `3e8105eb`, `4908cc6d` · turf, grass distance | These target newer foliage controls or map-specific replacements. Oberon's compute fallback for mesh/task programs follows a different path. |
| `dae49479`, `a436f642` · present ownership and probe | These address upstream held swapchain/probe paths. They are separate from the fixed-rate timeline now adapted to the local presentation owner. |
| `9b7aaea4` · moving temporal history across bloom | Upstream tracks a pre/post-bloom placement transition. Our `vk_temporal.cpp` has one gameplay upscale route. |
| `4380fe96`, `6b0f7b15`, `3f94da5d` · scene and interpolation precision | HDR feature groups remain pending. The current profiles use SDR. [Format and preparation dependencies](2026-12-03-remaining-renderer-dependencies.md) |
| `86fdb213`, `9a23e32e` · lens aspect and HDR surface choice | The lens correction primarily affects non-16:9 projections. The HDR format preference addresses a desktop surface ordering issue. PS5 evidence for those cases remains open. |

## Driver and desktop triggers

| Commit | Disposition for the PS5 build |
| --- | --- |
| `13786f13`, `75659447` | Sparse unbind already uses bounded 2 MiB zero mappings in the pinned PS5 RADV source. The pin omits `VK_AMD_anti_lag`. [Driver verification](2026-12-03-framegen-driver.md#pinned-driver) |
| `2ca7d4f7`, `c88b4f3d`, `3b699a6c` | Streamline sandbox logging and DLSS 5 shutdown or presets apply to desktop NVIDIA runtime paths. |
| `fcaa2dd7`, `9eabf8bc` | Windows GCN workarounds and the upstream shared warp policy concern different drivers and shader-lowering infrastructure. |
| `bd7bcb52` | BC4 pass split uses a Linux NVIDIA Maxwell device gate. |
| `01539efd` | Unwind guard changes a Linux profiler excluded from the PS5 build. |
| `5253b019` | Device-loss fallback addresses a Windows Qualcomm submit result. |

The initial file inventory found 115 differing top-level Vulkan files and 104 Longshot-only files. That inventory includes reorganized modules and desktop features. The commit review above records applicability at the behavior level. For host and UI differences outside the original renderer census, see the [host review](2026-12-03-host-performance-candidates.md).
