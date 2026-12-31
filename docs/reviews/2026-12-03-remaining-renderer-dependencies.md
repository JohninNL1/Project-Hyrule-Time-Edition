# Global loads and remaining renderer dependencies

The PS5 candidate now has the coherent virtual/global page table adapted from [Longshot `367140e9`](https://git.magicbean.dev/MagicBeanDev/Longshot/commit/367140e9f77b2428d08c08cbdd70966d7d980882). Native HDR interpolation and scene-target precision remain separate feature groups. The [renderer audit](../rendering-parity-audit.md) covers the earlier material, depth and write-back fixes.

## Physical and virtual address table

The table covers three ranges on PS5. These are 16–24 GiB for the guest heap, 60–64 GiB for the top-down guest allocations, and 1 TiB–1 TiB + 4 GiB for virtual-pool addresses. The desktop physical windows remain 64–72 GiB and 508–512 GiB. Live and offline translation use `guest_page_layout.h` and ABI tag `0x475054420003`. The stamp also includes the effective mode and all base/size pairs.

| Mode | Behavior |
| --- | --- |
| `RX_VK_GP_TABLE=0` | Original descriptor search with the physical page fallback. |
| `RX_VK_GP_TABLE=1` | Reads aligned scalar and vector words from proved table pages. Unproved work selects a search variant. Misaligned vectors use search rules. |
| `RX_VK_GP_TABLE=2` | Returns reference results and counts differences for eligible vertex, fragment and compute loads. Mesh/task stages in the compute fallback retain their search path in comparison mode. |

The PS5 gate checks host-memory import, buffer device addresses, shader Int64, pointer following and serialized recording. Immediate host table writes and parallel replay with multiple workers select search. Comparison also requires vertex and fragment stores and atomics. An unavailable table, CPU shadow, backing address or physical-pool owner index disables the optimized path.

`host/nvn_native.c` records live mapping ownership. `gpu/vk/global_page_table.h` and `vk_memory.cpp` account for physical pages, virtual aliases, changed entries and already recorded values. An alias can be reached through a pointer before any descriptor has named it. Pool finalization revokes its ownership and an address reused by another pool gains a new lifetime. Admission proves the descriptor buffer, offset, device address and covered pages, with generation-scoped memoization and conflict refusal.

Table updates are copied into the main command buffer in barrier-ordered chunks of at most 65,536 bytes outside a render pass. An already recorded buffer keeps its update data. `vk_replay.cpp` retries an allocation-failed submission once under the queue lock with the same data and synchronization. Persistent failure ends replay before a later consumer can submit. Device loss follows the terminal path. [Vulkan submission contract](https://docs.vulkan.org/refpages/latest/refpages/source/vkQueueSubmit2.html)

Data written by a shader, including atomics, still uses descriptor search, writeback and local ownership rules. `vk_draw.cpp` stages image and buffer writer effects until a usable pipeline is ready. That staging also applies to writable compute. Search twins use the original variant's texture questions and answers. Unaccepted work can discard its staged effects. Both PC entry points accept `RX_VK_GP_LAYOUT=ps5` and `RX_VK_GP_TABLE=0|1|2` for target emission. Full PC-to-PS5 program-bank equivalence remains unverified.

## Review and evidence

| Review finding | Integrated behavior |
| --- | --- |
| An already recorded consumer could outlive a failed predecessor submission. | Queue-locked retry retains the same submission. Persistent failure stops later consumers. [Submit fixture](../../tests/test_global_table_submit.py) |
| Table-only vector reads could round a pointer-only address differently from search. | Misaligned vectors use the search helper. Descriptor hits retain their alignment rule. Pointer-only page hits preserve the original word offset when the full vector fits. [Executed kernels](../../tests/test_global_table_ir.py) |
| Skipped pipeline work could publish image and buffer writes. | Stage writer effects until the chosen pipeline is ready, then publish once. [Descriptor writer fixture](../../tests/test_global_table_descriptor_writes.py) |
| A search twin could guess a different texture shape when a slot was unbound. | Replay the original variant's texture questions and portable answers under scoped emitter state. [Twin fixture](../../tests/test_global_table_twin.py) |
| An unbound virtual target could depend on an unrelated earlier draw. | Enumerate all live owned aliases on generation changes. Remap, unmap and finalized or reused pools refresh ownership. [Binding](../../tests/test_global_table_binding.py) · [Coverage](../../tests/test_global_table_coverage.py) · [Pool lifetimes](../../tests/test_global_table_pool.py) |
| Ordinary page misses could count as value mismatches. | Separate miss and comparison storage. An executed deliberate mismatch counts one differing value and returns the reference result. [IR and Vulkan checks](../../tests/test_global_table_ir.py) |
| The descriptor writer header was hidden in the desktop compile. | Include the shared definitions on both platforms. The complete desktop `vk_draw.cpp` translation unit passes syntax validation. [Descriptor writer fixture](../../tests/test_global_table_descriptor_writes.py) |
| High-index block probes could overwrite comparison counters. | The probe and comparison ranges are now separate. An executed case checks blocks 3968 and 4000 plus a single mismatch in the comparison range. [IR and Vulkan checks](../../tests/test_global_table_ir.py) |

The mapped Vulkan table is 32 MiB, 8 MiB over the prior table. The CPU image, dirty bits and indexes measured about 32.7 MiB in the layout fixture. The physical-pool owner array adds 0.5 MiB. Total extra persistent storage is about 41.2 MiB. Comparison allocates another 4 MiB normally or 17 MiB with explicit block probes. Search variants and temporary writer staging can add cache and heap costs.

Host tests exercised all three modes, including remaps, page tails and both descriptor and pointer-only vectors. Both PC tools emitted a sample compute program in each mode, and all six sample modules passed Vulkan 1.3 SPIR-V validation. The final regression runner validated 17 emitted modules and ran four host Vulkan kernels. Preparation time, gameplay throughput, memory headroom and the white-hair symptom remain unmeasured on PS5. [Console protocol](2026-12-03-runtime-performance-validation.md)

## Deferred HDR format groups

| Source change | Dependencies |
| --- | --- |
| `4380fe96` + `6b0f7b15` · RGBX16F scene targets | Upstream selectively promotes eligible R11G11B10F light, bloom and refraction targets for Native HDR with PsychoV35. Here `scene_tonemap_on()` and `hos_scene_rgba16f` control scene-output selection. The NVN builder still sizes its original texture description. A port needs a description-scoped format decision through size/alignment and Initialize, matching view remaps, and prepared pipeline variants. It must keep incompatible aliases, multisampling, packaged textures and other modes on their original formats. The upstream sizing fixture doubled one 2560×1440 target from 15 to 30 MiB. Console budget and format-switch behavior remain unverified. |
| `3f94da5d` · 10-bit Native HDR interpolation | Local shared history, output and copy/synthesis kernels still use RGBA8. Adapting the 10-bit path requires capability checks, format-aware resize, drain and recreate, PQ copy/synthesis shaders and presentation format propagation. The pinned MihawkGen backend accepts only `VK_FORMAT_R8G8B8A8_UNORM`. Lossless and FSR1 currently admit SDR, so a future Native HDR route needs compatible engines or an explicitly verified conversion. |
| `9a23e32e` · HDR swapchain format preference | The desktop issue concerns format ordering on gamescope/NVIDIA. The pinned PS5 VideoOut stack has its own formats and the reported failure has yet to be demonstrated there. |

## Other references inspected

The source audit used the checked-out revisions below alongside Longshot and Plus. The [credits](../credits.md) identify material carried into this port.

| Reference | What the audit established |
| --- | --- |
| [PS5 payload SDK `6dfb63e8`](https://github.com/ps5-payload-dev/sdk/tree/6dfb63e80473652badecb1bbe56897a884fd0733) | Generic payload/kernel facilities. The PS5 title continues to use its bundled SDK fork. |
| [PS5 native app boilerplate `470695e0`](https://github.com/drakmor/ps5-native-app-boilerplate/tree/470695e0c557f99ff2df0e36e4df713c5e636526) | CPU framebuffer registration and scanout reference, also used to check local shell assets. |
| [EVO-PLAYER-PS5 `687727f7`](https://github.com/sainsaji/EVO-PLAYER-PS5/tree/687727f7577e463b62e70352cf1f61563513d8ad) | AGC reference for source resolution → EASU → RCAS → visible scanout and inter-pass synchronization. |
| [PS5_VulkanTemplate `91179df7`](https://github.com/mihawk-99/PS5_VulkanTemplate/tree/91179df760df1e6c6f2d4d172bc435319d79ff3c) | Platform and deterministic screenshot reference. The inspected revision had a general Vulkan presentation path. |
| [ps5-mvfg `ef0ed74b`](https://github.com/Swordpdf/ps5-mvfg/tree/ef0ed74bd6dd68153c7f4b1c1eceaa9af883837d) | LSFG backend source. The game's NVN/AGC hooks, motion/depth calibration and later weather work target PPSA38500. The follow-up through `cf83a59b` adds a menu timing window and pre-input pacing tied to that game's read and submission order. The updated hooks are specific to its target title. |
| [SpaceAnimalsRecomp PS5 `5b47bdc4`](https://gitlab.com/johninnld/spaceanimalsrecomp-ps5/-/tree/5b47bdc4d9a22c513157d058608fa62ca66b0950) | Protected interpolation slots, history reset and separate FSR1. The audited checkout was based on `6c34c495`. The two native wrapper files at the published PS5 revision match the original audit hashes. |

See the [Plus review](2026-12-03-plus-ps5.md#different-or-conditional-paths) for env and screenshot differences, and the [pinned driver review](2026-12-03-framegen-driver.md#pinned-driver) for sparse unbind and Anti-Lag applicability.
