# PC preparation and PS5 startup

**Shaders prepared on PC. PS5 title screen in under 10 seconds.**

In the owner's recorded PS5 demo, the game's title-screen scene appears roughly **7–8 seconds from video start**. The custom Zelda logo and spinner are the loading phase. Once the game's own title-screen scene appears, the startup wait has ended. The video later shows Link in Kokiri Forest, movement and dialogue.

Project Hyrule prepares the translated shader bank, program mappings and matching driver caches on the PC. The console checks their identity, opens prepared records as needed and hands off from the custom loading view in the same launch. Preparing for the fixed base-PS5 target and pinned driver moves the bulk shader work into the build process. Players receive the resulting prepared title folder.

## Compared with the three named ports

Reviewed **2026-12-05**, at the default-branch commits below. These are source and documentation comparisons of the PS5 workflows, not matched timing benchmarks. This port builds on their work; the distinction here is where shader preparation happens and how startup reaches the game.

| Project | Reviewed PS5 preparation workflow | Startup behavior |
| --- | --- | --- |
| Project Hyrule (this project) | The PC produces a required program bank and matching PS5 driver package. Console guest-shader translation is excluded. | Custom logo/spinner, package admission and handoff to the game in the same launch. The supplied demo reaches the title-screen scene in under 10 seconds. |
| heydemoura/PS5_Longshot, `ff8272071c04dc8789a574981c9a8be599a7d4e3` | The PC builder creates the shader seed and pipeline-state lists. Its PS5 pipeline explicitly leaves pipeline preparation to the console's first start. | Retains the preparation screen and a PS5 restart after preparation. [Builder](https://github.com/heydemoura/PS5_Longshot/blob/ff8272071c04dc8789a574981c9a8be599a7d4e3/ps5/builder/pipeline.py#L473) · [Shader lists](https://github.com/heydemoura/PS5_Longshot/blob/ff8272071c04dc8789a574981c9a8be599a7d4e3/ps5/builder/shader_lists.py#L3) · [Preparation and restart](https://github.com/heydemoura/PS5_Longshot/blob/ff8272071c04dc8789a574981c9a8be599a7d4e3/gpu/vk/vk_main.cpp#L1746) |
| groovy2312/PS5_Longshot_Plus, `34426ba7f4e2408d7834a4b0b22903f96d3026cf` | The PS5 builder likewise stages shader and pipeline-state lists for preparation on the console. | Retains the preparation screen and PS5 restart path. [Builder](https://github.com/groovy2312/PS5_Longshot_Plus/blob/34426ba7f4e2408d7834a4b0b22903f96d3026cf/ps5/builder/pipeline.py#L507) · [Shader lists](https://github.com/groovy2312/PS5_Longshot_Plus/blob/34426ba7f4e2408d7834a4b0b22903f96d3026cf/ps5/builder/shader_lists.py#L3) · [Preparation and restart](https://github.com/groovy2312/PS5_Longshot_Plus/blob/34426ba7f4e2408d7834a4b0b22903f96d3026cf/gpu/vk/vk_main.cpp#L1746) |
| rimidalv333/longshot-oberon, `987bc2a97c610ac019beb4b7490718199ddfb610` | Its README documents first-start shader translation on the console, taking about 1.5 hours in its reported run, then cache reuse. | The preparation launch closes by default to release its memory; the player starts the title again. [First start](https://github.com/rimidalv333/longshot-oberon/blob/987bc2a97c610ac019beb4b7490718199ddfb610/README.md#L214) · [Close after preparation](https://github.com/rimidalv333/longshot-oberon/blob/987bc2a97c610ac019beb4b7490718199ddfb610/gpu/vk/vk_main.cpp#L1299) |

The reviewed PS5 workflows therefore support this distinction: **this port requires PC preparation of both translated programs and the target driver caches, and starts directly from that package.** None of the three reviewed PS5 build/startup paths uses that same required preparation contract. This is a dated comparison of these workflows, not a claim that no other project anywhere has offline preparation or that every subsequent launch of another port is slow.

The heydemoura and Plus trees also contain desktop shader-preparation documentation. Running a PC game against the PC's own GPU driver is different from generating a package for the PS5 driver. Their PS5-specific builder paths above establish where their console preparation runs. All three ports already compile the game's CPU program ahead of time; that alone is not this port's differentiator.

## What runs on each machine

On the PC, [prepare_cache.py](../ps5/prepare_cache.py) orchestrates shader translation, mapping checks and driver-cache production. The [driver producer](../nx2/build_offline_driver.py) uses the matching PS5 compiler model and cold-checks serialized products with compilation forbidden. The [selection checker](../gpu/prepared_selection_check.cpp) verifies coverage of current mappings and required fallback variants.

On PS5, [started_up](../gpu/vk/vk_main.cpp) selects the native loading route and requires the paired prepared inventories. [Shader guards](../gpu/vk/vk_shader.cpp) exclude guest translation. The [loading view](../gpu/vk/startup_loading_draw.h) remains until a real game image is presented. Missing or incompatible preparation produces a rebuild message.

Offline preparation does not mean every payload is read into RAM at startup. Indexes and metadata identify prepared records; shader and driver payloads are read and checked on demand. The console still loads game assets, creates Vulkan objects and links prepared pipeline libraries for draw states. Avoid claims of zero runtime GPU work, zero pipeline linking, zero stutter or exhaustive coverage of every possible game state. [Startup and cache details](startup-and-cache.md)

## Demo timing evidence

The owner supplied a private screen recording on 2026-12-05 and confirmed the endpoint: the game's title-screen scene appearing counts as loaded. The custom loading logo is not that endpoint.

| Item | Observation |
| --- | --- |
| Recording | 1920×1080 H.264 video, 162.579075 seconds; timestamps start at zero. |
| Starting point | Video start, with the custom loading view in the opening footage. The recording does not establish the earlier Shell launch or process-start timestamp. |
| Endpoint | The game's title-screen scene becomes recognizable roughly 7–8 seconds into the video, after the loading view and dark transition. Waiting for the overlaid title logo or user menu selection is excluded. |
| Method | Visual inspection of extracted frames: overview, first 12 seconds, then the transition at quarter-second and tenth-second sampling. The result is deliberately approximate. |
| Later footage | Title menu, save selection, then Link in Kokiri Forest and dialogue. This supports reaching gameplay in this demo, without changing the startup endpoint. |
| Build and cache state | No visible executable identifier or proof of a cleared cache. This is one recorded run, not a cold/warm launch study. |

The video is private and is not part of this source repository.

Earlier instrumented logs recorded 8.818 seconds from process start to first accepted game image for b112f10. That build later exited; those timings use a different clock origin and are separate evidence. The new video shows a successful route into gameplay but does not identify which repair commit it runs.

## Wording for announcements

Use the headline with its demo caption:

> **Shaders prepared on PC. PS5 title screen in under 10 seconds.**
>
> Recorded PS5 demo: roughly 7–8 seconds from video start to the game's title-screen scene, following our custom loading screen. Shader translation and target driver preparation run on the PC before installation.

An alternative headline is **Prepare on PC. Launch on PS5.** It emphasizes the preparation workflow when a particular startup time is not the focus.

Keep the timing attached to the recorded demo. A general first-launch guarantee needs repeated, identified launches with the initial cache state recorded. Broader claims such as “the only port” or “the fastest port” need a wider comparison and matched measurements. Recheck the upstream workflows before publishing a new comparison.
