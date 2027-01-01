# Credits and licenses

**Project Hyrule** is maintained in [JohninNL1/Project-Hyrule-Time-Edition](https://github.com/JohninNL1/Project-Hyrule-Time-Edition). It builds on **Longshot Oberon**, the base-PS5 port by Vladimir ([rimidalv333](https://github.com/rimidalv333)). Oberon's original credits acknowledge development assistance from Claude (Anthropic). Those credits describe the starting port. The [upstream comparison](upstream-differences.md) identifies the changes made on top of it.

## Starting port and upstream

| Project | Contribution |
| --- | --- |
| [Longshot Oberon](https://github.com/rimidalv333/longshot-oberon) · Vladimir (rimidalv333) | Starting source archive, base-console bring-up and stability work, memory guard and cold store, profile-guided builds, packaging and local data patches. |
| [Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot) · MagicBeanDev and contributors | Renderer, runtime, lifter, hot function list and button prompt generator. Oberon merged v3.0.0-rc.4 (`53f96d78`) and credited later ports through nightly-797, including Steam Deck late-readback findings (#238). |
| [Hookshot](https://git.notrexed.dev/Hookshot/Hookshot) · NotRexed and contributors | Longshot's upstream, including the a64-kit lifter and TOTKPort runtime. Oberon credited the OptimizeChangeBank heap retry (`55d68e8cd6`, `65c1998222`). |
| [PS5_Hookshot](https://github.com/mihawk-99/PS5_Hookshot) · Mihawk-99 | Early native console release `ps5-v0.1.0-beta.2`, Oberon's starting PS5 build and linker. |
| [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan) · Mihawk-99 and BlackBearReloaded | Console Vulkan bring-up, RADV link recipe, compiler wrapper, title converter and `libc.prx`. |
| [PS5_Mesa](https://github.com/mihawk-99/PS5_Mesa) · Mihawk-99 and Mesa contributors | RADV for PS5 (Mesa 26.2.0). [The driver manifest](../ps5/driver/manifest.json) names the revision the build is tied to: `25771336e69cad54f8d8a6dacdfa198fd00cf9a9`. |
| [PS5_MihawkGen](https://github.com/mihawk-99/PS5_MihawkGen) · Mihawk-99 | Native interpolation integration and trained network used by the legacy build option. |
| [PS5 payload SDK](https://github.com/ps5-payload-dev/sdk) · John Törnblom and contributors | Platform facilities. The original bundle uses Aleksei Kulaev's SDK fork. |
| [ProjectReLink](https://github.com/pixl27/ProjectReLink) · pixl27 | Oberon credited water-volume draws (`3af2a28`), pipelines by program (`e894874`), sync table (`b63c02a`), off-thread frees (`4decf67`), retired pools (`d2c3497`), shared fallback buffers (`da8b11b`), native lifter floating point (`0a05c24`), sharpening before HUD (0.7.9.3), the neighboring-area rule (0.7.9.4), and the parallel-snapshot idea (#102). |
| [HeyListen](https://github.com/Sacrappy/HeyListen) · Sacrappy | Oberon credited texel copies outside the virtual core (0.4.1), exposure handling (`33873659`, from pixl27's Hookshot `53eb0441`), and retained descriptor pools (`6ed31109`). |
| [Rekarina](https://git.rekarina.dev/rekarina/rekarina) | Oberon credited ideas for reading light-injection uniforms in place and early light results. |
| [totk-pc-recomp](https://github.com/valentderah/totk-pc-recomp) · valentderah | Through Hookshot, virtual-core design and host zstd decoding. |

Oberon's original Longshot port list also credits #341, #391, #446, #472, #637, #903, #910, #923, #924, #936, #943, #952, #977, #1031, #1091, #1150, #1158, #1162, #1167, #1188, #1209, #1220, #1222, #1235, #1241–#1244, #1248, #1250, #1251, #1255, #1256, #1346, #1402, #1418, #1422, #1462, #1478, #1484, #1553, #1555, #1564, #1594, #1603, #1617, #1632, #1635, #1662, #1663, #1683, #1763, #1781, #1814, #1828, #1844, #1866, #1870, #2015, #2194, #2258, #2343 and #2366.

## Later ports and presentation references

| Project | Contribution |
| --- | --- |
| [Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot) | Later renderer and temporal fixes, fixed frame generation timing, sync-table compaction, movie decoding and coherent global loads. The [renderer audit](rendering-parity-audit.md) and [upstream review](reviews/2026-12-03-upstream-renderer.md) record individual commits. |
| [PS5 Longshot Plus](https://github.com/groovy2312/PS5_Longshot_Plus) and [PS5 Longshot](https://github.com/heydemoura/PS5_Longshot) | References for corrected PS5 physical address windows, aligned handle-table reads, zero-before-map, DualSense motion and the optional learned texture path. Credits include JorgeHSantana, morpheus302, Heyde Moura, Hugo Claria and the original Longshot contributors. [Commit-level review](reviews/2026-12-03-plus-ps5.md) |
| [SpaceAnimalsRecomp PS5](https://gitlab.com/johninnld/spaceanimalsrecomp-ps5) · SerenityG4K and contributors | Reference for SDR Lossless integration, protected interpolation slots and separate FSR1 output. Its measurements describe that game. [Frame generation review](reviews/2026-12-03-framegen-driver.md) |
| [ps5-mvfg](https://github.com/Swordpdf/ps5-mvfg) · Swordpdf and contributors | LSFG Vulkan backend source at `ef0ed74bd6dd68153c7f4b1c1eceaa9af883837d`, based on Eden. The copied GPL-3.0-or-later code retains SPDX notices. [Source record](../gpu/third_party/lsfg-vk/SOURCE.txt) |
| VIVR QSSR by JohninNL, a fork of [VIVR](https://github.com/thenayr/vivr) | The made frames at any time between two of the game's, from depth and motion (GPL-3.0-or-later): `gpu/vk/shaders/fg_motion.comp` is made after its `mvfg_classic.comp`, which goes back to Swordpdf's [ps5-mvfg](https://github.com/Swordpdf/ps5-mvfg). The keeping of each frame's motion just after the upscaler read it, the frame numbers on it and the fall back to the real picture follow its DEV.7.; the PS VR2's pictures between two of the game's: `gpu/headset/between.h`, `gpu/headset/world.comp` |
| VIVR QSSR, the same | Both eyes from one picture and its depth: the idea and what to do at the edges (GPL-3.0-or-later): `gpu/headset/world.comp`. |
| [LongshotVR](https://github.com/SqueezyLemonade/LongshotVR) | Where the game keeps its camera's place and view, and that the stick has to turn with the head; how to read what Link does and has drawn, the game's own call that puts it away, and which of its models are his gear and how they lie in his hands (GPL-3.0). |
| OcarinaVR · the ReTraced project | The gestures with the headset's controllers: the strike, over the shoulder, taking hold and throwing; and Link's arms laid to the player's hands (GPL-3.0-or-later). |
| GhostVR and its PS5XR runtime | The PS VR2 link in [`third_party/psvr2`](../third_party/psvr2/PROVENANCE.md) (GPL-3.0-or-later). |
| SpaceAnimalsRecomp PS5 | The order in which the headset is started, watched and let go, and the queue of its pictures (GPL-3.0). |
| [ps5-fsr-framegen](https://github.com/Darkatek7/ps5-fsr-framegen) · Darkatek7 | The idea of the check for damaged motion (its `mv_check.comp`), through VIVR. |
| [Longshot Oberon 4.6.0](https://github.com/rimidalv333/longshot-oberon) · Vladimir (rimidalv333) | Later changes taken one by one, among them: AMD FSR 4 on the base console, the motion of skinned and rigid objects for the temporal upscalers, the shared upscaler inputs for frame generation, the Lens of Truth stamp, and the native 60 fps work on the recorder, the replay and the driver calls. The source comments name each part. |
| [Longshot Oberon pull request 20](https://github.com/rimidalv333/longshot-oberon/pull/20) · mtp-24 | 5.1 surround through the console's 8-channel output, and HD rumble through the DualSense's own audio output. |
| [PS5_Grapnel](https://github.com/morpheus302/PS5_Grapnel) v0.2.1 · morpheus302, [PS5_RetroArch](https://github.com/mihawk-99/PS5_RetroArch) · Mihawk-99, ProsperoCraft · mateo-cogeanu | The DualSense's microphone (GPL-3.0-or-later): the console's calls and when they may be made. It came by way of Longshot Oberon. |
| [The controller speaker branch](https://github.com/chulinx/longshot-oberon/tree/feat/ps5-dualsense-speaker) · chulinx | The game's sounds from the DualSense's speaker, and which sounds those are. |
| [Pulse of Time](https://github.com/Balemuni/pulse-of-time) · Balemuni | Where the trigger feel reads what Link is doing (GPL-3.0), by way of Longshot Oberon 4.6.0, which also has the light bar and the triggers' settings. |
| [AMD FSR SDK 2.4.0](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK) · AMD, [beamng-fsr4-linux](https://github.com/Mob1K7105/beamng-fsr4-linux) · Mob1K7105, [bbport](https://github.com/deadinside28/bloodborne_pc) · deadinside28, [FSR-4.1.1-linux](https://github.com/johnpanos/FSR-4.1.1-linux) · johnpanos, [dxil-spirv](https://github.com/HansKristian-Work/dxil-spirv) · Hans-Kristian Arntzen | FSR 4.1.2 Lite's network and programs, their extraction and translation to SPIR-V, and the code that runs them. Modified for this GPU, not an AMD release. [Notice and licences](../third_party/fsr4_lite/NOTICE.md) |
| [AMD FidelityFX Super Resolution 1](https://github.com/GPUOpen-Effects/FidelityFX-FSR) · AMD and Michal Drobot | MIT-licensed FP32 EASU/RCAS headers, with reference glue from SpaceAnimalsRecomp and header provenance through [mkw-pit-stop](https://github.com/exploitizm/mkw-pit-stop). [License](../gpu/vk/shaders/fsr1/LICENSE.txt) · [Source record](../gpu/vk/shaders/fsr1/SOURCE.txt) |
| [PS5 native app boilerplate](https://github.com/drakmor/ps5-native-app-boilerplate) and [Visual-PS5](https://github.com/RastaFairy/Visual-PS5) | Shell asset validation reference and native ATRAC9 encoder source used for optional local selection audio. [Presentation details](ps5-home-screen-presentation.md) |
| [Playstation 5 Dualsense](https://sketchfab.com/3d-models/playstation-5-dualsense-878c1f882808477ab81c2fe86d5a3936) · [AHarmlessPotato](https://sketchfab.com/AHarmlessPotato) | The DualSense in the settings menu's Button guide (`assets/controllers.png`, the upper two pictures), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Turned, lit and rendered anew, through GHOSTLIGHT. |
| GHOSTLIGHT by JohninNL | The PS VR2 Sense controllers in the same guide (the lower two pictures): its own approximate model, made after product references. |

The icon, the backgrounds and the logo of this title are this project's own pictures. None of them comes from the game, from Nintendo or from another project.
PlayStation, DualSense and PlayStation VR2 Sense are marks of Sony Interactive Entertainment, which has no part in this project.

## License notices

The project carries the [GNU General Public License v3.0](../LICENSE). Vendored components retain their own licenses and notices, including GPL-licensed Eden, suyu, yuzu, sirit and lifter components, MIT-licensed AMD FSR and Dear ImGui, OFL-licensed Libertinus, CC0 Kenney Input Prompts, and the BSD, GPL and LGPL components used for audio, video and decompression. The Vulkan headers, SPIR-V headers, VMA, compiler and Python tool bundle carry their respective licenses. See the [GPU provenance](../gpu/PROVENANCE.md), [host provenance](../host/PROVENANCE.md), and the notices beside each component in `third_party/`. Dependency-bundle recipients can consult its `deps/SOURCES.txt`.

Build the title using a game dump you own and your local inputs. Game-derived files and the private Lossless shader pack are outside the public source distribution.
