# December 3 runtime performance validation

The performance candidate combines learned texture load-ahead, sync-object table compaction, the movie decode worker, and the PS5 virtual-pool/global-load table. The selected profile uses Lossless generation and FSR1 output, with 1080p internal by default and a 720p option. It targets 30 real to 60 displayed frames per second on the supported connected display mode, including 4K. Measured console cadence, visual quality, memory pressure and startup and level-load latency remain open.

## Local integration results

| Check | Result |
| --- | --- |
| Release build | 217 affected files compiled with zero failures. |
| Focused suite | 46 standalone scripts passed. The global-table checks validated 17 SPIR-V modules and executed four compute kernels through host Vulkan. |
| Independent local shader inputs | Both PC frontends translated one real compute sample from a locally prepared raw seed in search, table, and comparison mode. All six emitted modules validated. The actual private 25-module Lossless pack also passed its host checks. |
| Native package | SELF inspection passed. Package verification matched 117 production source hashes and 515 object keys and checked both resolution profiles, assets and feature toggles. |
| Executable footprint | 171.6 MiB BSS of the 176 MiB limit. Mapped executable occupied 630.2 MiB of the 720 MiB allocation, leaving 87.8 MiB after linker allowance. The address path adds about 41.2 MiB over the former physical table in runtime allocations. |
| File deployment | The candidate was transferred to a console package source folder over FTP and later copied to a removable drive. Both follow-ups checked file sizes and metadata. The last observed registered console entry still carried the former title and lacked selection audio. |

The suite exercised descriptor-write deferral on skipped programs, search-twin texture questions, never-bound virtual aliases, vector page crossings, and ordered retry on allocation failure. It also checked that a gated texture-cache read or write leaves presents progressing, compaction preserves live object identities, and concurrent decoder events and Flush preserve ordering.

The December 3 candidate retained console preparation. The corrected PS5 source requires the complete PC-prepared program/driver package and uses the native loading view. Hardware startup timing and cache reuse must be measured with that corrected package. Earlier timing and frame-rate claims describe older builds and cannot be carried forward to this candidate. See [startup and cache](../startup-and-cache.md).

## Console comparison

Use the same executable, firmware, display mode and refresh rate, internal resolution, options, shader seed, save and route in each run. Keep cold writable caches and previously warmed caches comparable across runs. A change to `RX_VK_GP_TABLE` requires a separate complete PC-prepared program and driver bundle for that mode, assembled into a matching title package. Prepare and validate each mode with its exact startup profile before the console comparison; changing only the installed override is rejected by strict admission. Keep these packages and their writable caches isolated and record each actual translator stamp and mode. The executable can remain the same when the other build inputs match. Restart after changing compatible runtime overrides. See [configuration](../configuration.md).

| Run | Profile overrides |
| --- | --- |
| Candidate | `RX_VK_TEX_AHEAD=1`, `HOS_SYNC_TABLE_COMPACT=1`, `HOS_VIDEO_WORKER_OFF=0`, `RX_VK_GP_TABLE=1`. |
| Texture bypass | `RX_VK_TEX_AHEAD=0`, with the other candidate settings. |
| Compaction bypass | `HOS_SYNC_TABLE_COMPACT=0`, with the other candidate settings. |
| Decoder bypass | `HOS_VIDEO_WORKER_OFF=1`, with the other candidate settings. |
| Shader search | Separate matching mode 0 package (`RX_VK_GP_TABLE=0`), with the other candidate settings. |
| Matched baseline | Separate matching mode 0 package with all four bypass settings. |
| Load diagnostic | Separate matching mode 2 package (`RX_VK_GP_TABLE=2`), with the other candidate settings. Use for correctness tours and inspect comparison coverage and counters. |

Record process start, first visible loading frame, prepared-cache admission completion, first guest presentation and first playable input as distinct events. Compare a cold start with a warm restart. For texture learning, include a first area load, a repeated load in the same process, and a repeated load after restart. On returns without eligible fresh announcements, expect ordinary demand uploads. Review time, inspected and uploaded bytes, misses and headroom because a single work item can outlast the nominal 2 ms admission window.

Tour Kokiri Forest, Hyrule Field, Market, Kakariko, Lost Woods, Death Mountain, Zora and Lake Hylia. Include the scene where Link's hair initially appears white. Capture static screenshots and camera movement. Check level transitions, a movie including its final frame, repeated Stop and Flush transitions, a long session with transient sync objects, and a DualSense reconnect. [Motion hardware check](../ps5-motion-controls.md#verify-on-ps5).

Collect wall times, real and generated frame counts, displayed cadence and presentation intervals, resident and direct memory, largest available allocation, texture load-ahead timings, sync compaction frequency and maximum hold, movie decode time/skips/gaps, and table mismatch, refusal and fallback counts. Record the active frame generator and scaling path to distinguish a fallback run from the selected profile. Repeat with the 720p profile and with a supported 4K output mode. Report console measurements with the build identity and effective options from the same run.
