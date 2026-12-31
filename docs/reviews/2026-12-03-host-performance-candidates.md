# Host runtime and loading ports

The candidate implements learned texture load-ahead, sync-table compaction and movie decode on a worker. The fourth performance port, coherent global loads, is covered in the [renderer dependency review](2026-12-03-remaining-renderer-dependencies.md). All four were built into the same local candidate. PS5 loading time, CPU cost, movie pacing and long-session memory remain unmeasured.

## Learned texture load-ahead

Adapts [Plus `0680a406`](https://github.com/groovy2312/PS5_Longshot_Plus/commit/0680a4062a69f9eaac8c9d54c79809d138972d03) in `gpu/vk/vk_texture.cpp`, `texture_ahead.h`, the replay hooks and the native NVN/memory callbacks. The renderer learns previously sampled live block-compressed textures and can upload them after a fresh creation announcement during a light frame. It reuses the ordinary cache and upload path.

The candidate bounds admission using the previous frame, current replay work and a look at up to 1,024 commands in the next recording. It declines heavy frames at 200 counted operations and streams it cannot classify. The profile uses a 2 ms start-work allowance, 4 MiB for announced uploads, a separate shared 4 MiB source-inspection cap, and a 64 MiB cushion above current reserves. First-use learning admits up to 1 MiB per frame and stops starting work at 0.25 ms. A single upload, driver call or copy can exceed its threshold.

Source snapshots check the live texture's serial and exact span, storage placement, physical pool identity, GPU write history and CPU-readable backing. The renderer rechecks the full content and lifetime on first demand. Speculative allocations reuse available staging and existing device-local image blocks with both VMA budget and no-growth flags. Contention, pressure, expired mappings, changed content or unavailable capacity return the source to demand loading.

One worker owns reads and complete-file replacement for `cache/hyrule_textures_drawn.bin` (format 4). Presents poll the worker and can request a bounded contiguous snapshot without waiting on filesystem work. Failed replacement leaves the prior complete file available. Ordinary close joins the worker, so a stuck filesystem can delay that close.

Set `RX_VK_TEX_AHEAD=0` for a matched bypass. This path can help repeated visits with newly announced learned resources. Unknown sources, first visits and returns that reuse texture objects without announcing them can still upload on demand. Regression fixtures cover source lifetime, pressure, budgeting, allocator flags, persistence, and frame progress during blocked I/O. [Texture tests](../../tests/test_texture_ahead.py)

## Sync-object table

The port of [Longshot `24a5f409`](https://git.magicbean.dev/MagicBeanDev/Longshot/commit/24a5f4092b146a292e379c5fe6626f7ffc0937df) adapts to Oberon's `host/nn_os_sync.c` and the existing key/alive sidecars, grave delay and multi-wait links. At half-used capacity, a table with fewer than one quarter of slots live can compact in place. Dense live sets and failed scratch allocations use the existing growth path. Live objects keep their addresses. A lock-free lookup that misses during relocation can retry under the table lock. `HOS_SYNC_TABLE_COMPACT=0` bypasses compaction.

In the Linux fixture, 600,000 transient objects and 3,000 live objects left the table at 65,536 slots with compaction and 1,048,576 slots with the bypass. The fixture also covers dense growth, scratch failure, concurrent lookup, stable identity and linked tombstones. Console RAM and gameplay still need separate measurements. [Sync test](../../tests/test_obj_table_bounded.py)

## Movie decoder worker

[Longshot `bf71525c`](https://git.magicbean.dev/MagicBeanDev/Longshot/commit/bf71525cae5915722bb3d094e0b6641c1b7b339d) moves supported FFmpeg and dav1d decode off the guest's Acquire call in `host/nn_video.c`. The adaptation uses owned packets, a condition variable and an eight-picture ring. A synchronous fallback preserves picture order through decode bursts. End-of-stream staging preserves the last picture and its timestamp, including drain without additional output.

Stop and Flush serialize teardown, release the caller's virtual core and join outside the decoder lock. Finalize removes the decoder from lookup before waiting for retained calls. Deferred event delivery avoids scheduling checkpoints under the decoder lock, and worker exit closes its lazy thread-local timer. The worker starts by default on supported threaded builds. `HOS_VIDEO_WORKER_OFF=1`, failed worker creation, and Windows Media Foundation use caller-thread decode.

The native fixture passed 24 cases, including real FFmpeg packets, queue limits, end-of-stream, synchronous fallback, gated teardown, competing lifecycle calls and event/virtual-core ordering. Clang ASan/UBSan and GCC TSan runs covered the final cases. The full TSan run excluded uninstrumented system codec libraries. Review reproduced event checkpoints before the fix and checked that a second submission can be admitted before deferred event delivery. [Movie test](../../tests/test_video_worker.py)

## Other host and UI differences

| Longshot change | Scope |
| --- | --- |
| `d0164fae` · save-commit shutdown wait | Upstream waits for a staged-save/journal transaction. This tree writes saves directly in `host/nn_fs.c`, uses a no-op Commit and waits for active writes at close. Journaling would be a separate feature. |
| `501dc739` · smaller stacks and executable TLS | Upstream reads PT_TLS through Linux/glibc's `dl_iterate_phdr`. The PS5 layer uses direct-memory guarded stacks, `pthread_attr_setstack`, native TLS and its startup TLS check. |
| `47fe51b0` · Lens of Truth sound over 60 fps | A newer game hook fixes actual gameplay above 60 frames/s. The Lossless profile targets 30 real frames/s with interpolation for display. |
| `59c943ba`, `b4d56f52` · newer menu controls | These change Longshot's Rust and TypeScript menus. The local PS5 menu uses ImGui in `gpu/vk/vk_menu.cpp`. |

Use the [console comparison protocol](2026-12-03-runtime-performance-validation.md) to compare the individual bypass settings at the same save, cache state and output mode.
