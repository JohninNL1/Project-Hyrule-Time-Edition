# Project Hyrule architecture

Project Hyrule builds native code from the game executable supplied at build time. The runtime implements the Horizon OS and NVN interfaces the lifted game calls. The package uses the matching `image.bin` for guest program data and `oot.nup` for game content. See the [build guide](building.md) and [installation guide](installing.md) for the inputs and package layout.

## Launch and platform services

[The host entry point](../host/hos_main.c) establishes the guest address space, reads the image at the expected guest address, initializes memory and services, and enters the guest's initialization routines and main thread. The lifted code and image must come from the same build. The PS5 platform shim supplies direct-memory mapping, controller input, audio output, and a Vulkan display surface. The [PS5 loader shim](../host/ps5/win32_ps5.c) resolves the linked renderer and RADV through the same module interface used by the desktop host.

The Linux and Windows hosts load a separate Vulkan module. PS5 links the renderer into the native executable. [`MkwVkHost` and `MkwVkRenderer`](../gpu/vk/vk_api.h) define the calls across this boundary.

## NVN recording, replay and presentation

1. [`host/nvn_native.c`](../host/nvn_native.c) implements the guest's NVN entry points. It records commands and publishes resource creation, mapping and release information through the `rx_*` bridge.
2. At submission the renderer can capture changed guest pages for the ranges its asynchronous replay needs, including mirrored pools and known texture storage. The replay reads the captured bytes and reconciles late pages with GPU writeback. Imported guest memory, device-local mirrors and readbacks have their own lifetime and ordering rules. [Memory implementation](../gpu/vk/vk_memory.cpp).
3. [`vk_replay.cpp`](../gpu/vk/vk_replay.cpp) decodes the recorded state and work into Vulkan draws, dispatches, transfers, and synchronization. Separate upload recording can put transfers and initialization before graphics work. Eden's recompiler and sirit produce SPIR-V, and the renderer builds Vulkan pipelines for the active device and bindings. [Vulkan renderer reference](../gpu/vk/VULKAN.md).
4. For global-table candidates, descriptor preflight proves the bindings or selects a search variant. The preflight can create views or import buffers. It stages image ownership, writer history and buffer writeback effects until pipeline admission. A skipped or failed candidate discards those effects. [Descriptor write staging](../gpu/vk/descriptor_writes.h).
5. The renderer resolves the game's window texture and crop, hands off finished frames to the presenter, and submits to the selected display mode. With the Lossless build and its 2× SDR profile, the generator makes one midpoint from consecutive color images. The presenter applies FSR1 EASU and RCAS to eligible real and generated output images. A cut, cadence break, or first frame resets interpolation history. An unavailable generator can fall through to built-in interpolation when history and options permit, or show real frames. FSR1 falls through to the ordinary scaling and present path when its inputs or output format are ineligible or setup fails. [Frame generation and output](../gpu/vk/VULKAN.md#frame-generation-and-output).

The current performance candidate defaults to 1920×1080 internal with a 1280×720 option. Its target is 30 real frames per second with 60 displayed frames per second using 2× generation. The output follows the selected display mode, including 3840×2160 where supported. See [configuration](configuration.md) for the profiles and [validation](reviews/2026-12-03-runtime-performance-validation.md) for measurement status.

## PS5 GPU address translation

PS5 physical windows span 16–24 GiB and 60–64 GiB. The virtual alias window spans 1 TiB through 1 TiB + 4 GiB. Each interval excludes its upper endpoint. The CPU table and emitted SPIR-V share one 4 KiB page index layout. Desktop physical windows are 64–72 GiB and 508–512 GiB. [Shared window layout](../gpu/vk/eden/shader_recompiler/backend/spirv/guest_page_layout.h).

The NVN host keeps a physical pool identity for each owned virtual block. Mapping-generation enumeration publishes aliases even before a descriptor references them. Finalizing or remapping a pool invalidates its old ownership. The renderer keeps a CPU page image with physical entries, alias indexes, dirty masks and binding proofs, and records ordered updates into the Vulkan page table. Command buffers retain the page values they recorded. Compare [NVN ownership](../host/nvn_native.c) and [renderer page image](../gpu/vk/global_page_table.h).

| `RX_VK_GP_TABLE` | Effective shader path |
| --- | --- |
| `0` | Original descriptor search and supported pointer-following rules. |
| `1` | Table lookup for proved aligned global loads, including eligible mesh and task compute fallback shaders. An uncovered binding uses its search shader variant, and misaligned vectors use search rules. |
| `2` | Diagnostic comparison for eligible vertex, fragment and compute stages. The shader returns the reference load and reports aligned table differences. Mesh and task paths use search. |

Stores and atomics retain descriptor search, ownership, synchronization and writeback. Host memory import, buffer device addresses, shader Int64, pointer following and serialized recording gate the optimized path. Comparison needs the relevant vertex and fragment store and atomic capabilities. Missing allocations or capabilities select search. Recorded table updates submit in order. An allocation failure retries the same immutable submission once, and persistent failure terminates replay before more consumers can submit.

ABI tag `0x475054420003`, effective mode and all three base/size pairs enter the translator and program cache identity. Offline translation for PS5 uses `RX_VK_GP_LAYOUT=ps5` and the target `RX_VK_GP_TABLE` value. Keep generated program banks and device caches matched to their source, layout and mode. Mode 1 can also cache search variants. [Startup and cache compatibility](startup-and-cache.md).

The optimized path adds about 41.2 MiB over the former physical table, including an 8 MiB GPU-table enlargement, CPU state and the host owner index. CPU and owner allocations use runtime heap storage, with no BSS increase from these arrays. Comparison buffers add runtime allocation in mode 2. [Memory limits](memory-limits.md).

## Load and playback work

- **Learned texture load-ahead** uses prior first-demand observations to try known, newly announced live sources in light frames. The existing texture cache receives successful uploads. Physical-pool lifetime, CPU access and content are checked again, and ordinary demand handles unknown or rejected candidates. A worker handles learned-cache reads and writes outside the present path. [Texture admission](../gpu/vk/VULKAN.md#textures-and-load-ahead).
- **Sync-object compaction** preserves live object identity while reclaiming tombstones in a sparse, heavily used table. Dense live sets and failed scratch allocations use the existing growth path. [Sync implementation](../host/nn_os_sync.c).
- **Movie decode** copies submitted packets to owned storage and uses a native decode worker with bounded picture delivery on supported FFmpeg and dav1d builds. Stop and Flush serialize teardown, and Acquire cannot take a picture from a cancelled decoder generation. Synchronous decoding remains available. [Movie implementation](../host/nn_video.c).

PS5 startup requires both complete PC-prepared program and driver inventories. The native loading view starts before game image loading and remains until a genuine submitted image is successfully presented. Guest shader generation is excluded from the PS5 build; missing preparation stops startup with a rebuild message. See [startup and cache](startup-and-cache.md).
