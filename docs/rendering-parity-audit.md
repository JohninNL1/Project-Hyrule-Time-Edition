# Rendering parity audit

The audit compared the starting Longshot Oberon archive with the [Longshot and PS5 Longshot Plus snapshots](upstream-differences.md#comparison-sources). The current candidate contains the ports below. Its local checks cover shader translation, replay and host memory behavior. A PS5 picture comparison is still pending, including the report that Link's hair initially appears white and acquires its correct texture seconds later.

## Changes integrated

| Reference | Local implementation and adaptation | Focused evidence |
| --- | --- | --- |
| Longshot `f886c407` (#2939) | Stop storage-buffer pointer search at Boolean IR values in `global_memory_to_storage_buffer_pass.cpp`. Only pointer operands should contribute to tracking through a select. This covers the upstream Gerudo Valley light-probe case. | [Pointer tracking](../tests/test_storage_buffer_track.py) |
| Longshot `86714a2e` (#2796) | Honor fragment control byte `+0x5b` in vertex and mesh paths, excluding depth-writing programs. Live translation, `nx2/bake_ds/bake_ds.cpp` and `gpu/shaderbatch.cpp` agree on early tests and the kill-switch cache distinction. | [Live and baker](../tests/test_early_fragment_tests.py) · [Shader batch](../tests/test_shaderbatch_early_tests.py) |
| Longshot `17437745` (#3000), `95475b67` (#1083) | Order captured-write reports when replay takes them, protect collection's clear/re-mark window from capture scans, and refresh mirror → shadow with a transfer barrier. Preserves Oberon's shadow implementation. Usual PS5 settings keep capture disabled. | [Pending capture](../tests/test_wb_pending_capture.py) · [Collection window](../tests/test_vk_collect_window.py) |
| Longshot `28cb22b9` (#2863) | Update the GLSL and embedded SPIR-V so write-back copies only changed 16-byte vectors. Newer CPU data beside a changed vector survives. | [Executed SPIR-V](../tests/test_wb_diff_observations_gpu.py) |
| Longshot `563c1fc1` (#2866) | Carry explicit single-word texture-handle shifts through translator metadata, program variants, live descriptors and offline descriptor answers. | [Handle forms and offline helper](../tests/test_shifted_texture_handle.py) |
| Longshot `b6e38a13` (#3032) | Restore cached view formats and use valid depth comparisons and 1D/2D/cube fallback views. Keeps the default depth-1 lit fallback. If required view creation fails, reject that descriptor. Only serial recording starts may retry initialization. | [Fallback and retry](../tests/test_dummy_views.py) · [Cached format](../tests/test_cached_depth_view.py) |
| Plus `43e0e63f`, `9e99573c` | Correct the second physical guest window and read shifted handles from the actual aligned SSBO binding origin. The existing raw live-count header recognition retains its own origin. | [Shared windows](../tests/test_ps5_page_windows.py) · [Aligned binding](../tests/test_storage_binding_start.py) |
| Longshot and Plus material policy | Bypass upload deferral for layer arrays and for surfaces wider and taller than 1024. Keeps the ordinary PS5 budget, format checks and texture limits. | [Upload decisions](../tests/test_upload_deferral.py) |
| Plus `2d8a4fcf` | Zero fresh physical pages through a private alias before publishing the guest mapping. Failed mapping rolls back the reservation, and pending private unmap cleanup can retry. | [Publication and failure paths](../tests/test_ps5_zero_first.py) |
| Longshot `856e3e34`, `eccb787c` | Reset temporal history on camera cuts through the existing upscale and FSR prepare paths, and apply the FSR 3/4 mip LOD offset including Auto/native AA. | [History resets](../tests/test_temporal_history.py) · [LOD policy](../tests/test_upscale_lod_bias.py) |
| Longshot `4c8a84c4`, `c7cb5eab` | Bound mesh log counters and admit useful returned capture sizes by displacing redundant spares. Preserve reservation caps and destruction outside the lock. | [Bounded counters](../tests/test_mesh_log_counters.py) · [Capture allocations](../tests/test_capture_spare_admission.py) |
| Longshot fixed pacing and idle cleanup | Carry game-present timing to display sets, cap fixed FIFO output to the refresh budget, and retire shared and FSR interpolation allocations safely after inactivity. Lossless also resets its optical-flow history on camera cuts. | [Pacing, idle and SDR pipeline](reviews/2026-12-03-framegen-driver.md) |
| Longshot `367140e9` | Port coherent global loads with physical and virtual alias tracking, ordered table updates, local search shaders and comparison. Preserve descriptor stores, atomics and write-back ownership. | [Table ABI, review and executed shaders](reviews/2026-12-03-remaining-renderer-dependencies.md) |

The [host performance review](reviews/2026-12-03-host-performance-candidates.md) covers the related learned-texture, sync-table and movie-worker changes. The [Plus source review](reviews/2026-12-03-plus-ps5.md) records the DualSense adaptation and distinguishes already inherited policies from later ports.

## Investigating delayed materials on PS5

Oberon's regular profile sets `RX_VK_UPLOAD_BUDGET_MS=20`. Once the budget is spent, `upload_defer()` can leave an eligible unresolved texture using a placeholder until upload. The decision has no maximum deferral age. The current evidence has yet to identify the hair's texture handle or establish that this decision causes the observed delay.

Run the same save, camera movement and pose in two launches with the same executable, profile, cache state and logs. In the second launch set `RX_VK_UPLOAD_BUDGET_MS=0` in the active `hyrule_env.txt`. Change only that setting. Keep texture limits, reserves and eviction settings constant. Removing the budget can lengthen an upload-heavy frame.

If the delay changes, correlate the sampled handle with upload and placeholder use. If it persists, trace the handle, resolved view, readiness, lighting inputs and temporal history. The same candidate comparison can cover Gerudo Valley lighting, Fire and Forest Temple flames, lock-on particles, fog occlusion, and depth-comparison scenes. See the [runtime comparison protocol](reviews/2026-12-03-runtime-performance-validation.md).

## Verification and boundaries

The locally linked candidate passed 46 focused scripts, validation of 17 emitted SPIR-V modules and execution of four host Vulkan compute kernels. The final package inventory matched 117 source inputs and 515 object keys. The link kept 171.6 MiB of BSS below the 176 MiB guard and left 87.8 MiB after the image allowance. Runtime heap headroom, controller behavior, visual artifacts, output cadence and startup still need PS5 measurements. A later transfer verified completion and sizes.

The translator stamp includes the text of the changed translation inputs and distinguishes the new global-table layout and mode. The candidate uses a raw shader seed. A prepared PS5 bank requires matching translator, device and serialization inputs plus validation against the live loader. The old experimental host bank, with a different layout and ABI, is excluded. See [startup and cache](startup-and-cache.md).

This audit also recorded desktop platform triggers, conditional Plus changes and deferred HDR groups. See [upstream renderer coverage](reviews/2026-12-03-upstream-renderer.md) and [remaining renderer dependencies](reviews/2026-12-03-remaining-renderer-dependencies.md).
