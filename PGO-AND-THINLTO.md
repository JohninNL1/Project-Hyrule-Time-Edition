# Profile-guided optimization and ThinLTO

The Linux and Windows wrappers select `ps5/profiles/vk.profdata` for the renderer and the lifted game's hot chunks by default, and enable renderer ThinLTO. The lower-level driver takes these build-time controls from its environment. [Build setup](docs/building.md), [PS5 build driver](ps5/build.py)

| Control | Effect |
| --- | --- |
| `PS5_VK_PGO=/path/to/file.profdata` | Use Clang instrumentation PGO for the renderer's own files. Eden's recompiler, sirit and Dear ImGui are outside that renderer scope. `gen` builds counters for a new profile. |
| `PS5_PGO=/path/to/file.profdata` | Use PGO for the lifted game's hot chunks. `gen` instruments those chunks. The historical Project Hyrule hot list supplies about 680 hot functions. |
| `PS5_VK_LTO=thin` | Optimize the renderer's own LLVM bitcode at link time. Use an lld version at least as new as Clang. Leave this unset when invoking `ps5/build.py` directly for a build without ThinLTO. |
| `PS5_GAME_OPT`, `PS5_HOT_OPT` | Set lifted C optimization levels. The driver defaults to `O1` for the rest of the game and `O2` for hot chunks. |

The wrappers default `PS5_VK_PGO` to the bundled profile even when an empty value is supplied. For a renderer build without PGO, invoke `ps5/build.py` directly with the lifted game, matching dependency paths and `PS5_VK_PGO` unset. Keep `PS5_PGO_ALL` at its default unless measuring instrumentation memory. Oberon documented that a whole-game counting build did not launch because of its counter storage.

## Record a new profile

The steps are in [Building](docs/building.md#record-a-new-profile): one counting title for the game and the renderer together. For the renderer alone, use `PS5_PGO= PS5_VK_PGO=gen` in the first step and give the new file to `PS5_VK_PGO` only.

A profile fits only functions whose shape has not changed since it was recorded. The bundled one was recorded by Longshot Oberon, before this port changed how the game is translated (2026-12-05). Counted on 2026-12-29 by how often each block ran, not by time: 12 % of the hot game functions' work and 87 % of the renderer's still gets it. The rest is compiled without a profile, and the build does not say so.

Oberon's historical replay experiment measured 11.2–11.6 µs per draw without PGO, 10.7 µs with its console profile and 10.1 µs with the profile plus ThinLTO. These results belong to the older build and workload. [Counter runtime](host/pgo_rt.c)
