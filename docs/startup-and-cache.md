# Startup and shader caches

## Launch behavior

**Recorded PS5 demo (December 5):** a recording by the owner reaches the game's title-screen scene roughly **7–8 seconds from video start**, following the custom logo/spinner loader. The title-screen scene appearing is the startup endpoint; waiting through its animation or selecting a save is separate. The video later shows Kokiri Forest gameplay. [Demo evidence and startup comparison](ps5-startup-comparison.md)

**Earlier instrumented build:** b112f10 reached the first valid guest image in about 8.8 seconds, but exited after the opening cutscene. Its prepared package lacked compute bound-buffer search variants, and its checker did not require them. Coverage schema 2 now counts and verifies every reachable compute twin. The repaired package adds them. The supplied demo has no visible build identifier, so its successful gameplay must not be assigned to that earlier executable or a specific repair commit.

PS5 builds require a complete PC-prepared shader and driver package. The console opens the prepared data and enters the game in the same launch. The PS5 guest-shader lowering, translation and SPIR-V emission paths are excluded from the build. Missing or incompatible preparation stops startup with a message identifying the package that needs rebuilding. It does not start a console conversion pass. [Startup admission](../gpu/vk/vk_main.cpp), [PS5 shader guards](../gpu/vk/vk_shader.cpp)

The native loading view shows this project's logo on black with a small white spinner. It starts before game image loading and cache admission. It remains visible until a genuine game image has completed its GPU work and has been presented successfully. Clears, placeholder uploads, empty indirect draws and rejected submissions cannot dismiss it. The former Project Hyrule preparation screen is excluded from the PS5 startup route. [Loading view](../gpu/vk/startup_loading_draw.h), [Submission proof](../gpu/vk/startup_content.h)

Startup verifies the small manifests, indexes, compute metadata and record-digest tables, plus file headers, sizes and target identity. It reads no program-bank or driver-pack payload and no raw seed body. Each selected program or driver record passes its SHA-256 check immediately before decoding or use by Vulkan. The bank stays in the application folder and records are opened on demand. Compute metadata can be inspected without decompressing every variant or creating every shader module. [Admission](../gpu/vk/prepared_program_bank.h), [Record integrity](../gpu/vk/prepared_record_hashes.h), [Program cache](../gpu/vk/vk_progcache.cpp)

SHA-256 uses CPU SHA instructions when available and retains a portable fallback. Complete whole-file verification, record-digest generation, reconstruction and cold pipeline proof run on the PC. Console startup does not repeat those bulk reads. A driver record's cache header is checked when that record is actually loaded. Corruption in an unused payload is detected when it is requested.

The earlier source772 PS5 build spent about176seconds reading both full banks for checksums and reached its first accepted guest presentation at about183seconds. The f980718 hardware capture admitted both banks by3.0seconds and presented the first accepted guest image at9.2seconds. The user confirmed that the intro appeared. That launch then exited at30.0seconds because a prepared graphics binding variant was rejected; startup timing does not establish crash-free gameplay. SpaceAnimalsRecomp's roughly15-second result is specific to its game, cache and driver.

## Building the prepared package

On Linux/WSL, the public builder extracts the owner shader seed, then runs PC preparation before linking the title. This translates the full seed, reconstructs the supported historical graphics bindings, merges records without conflicting variants, and prepares per-program Vulkan driver caches using the matching PS5 compiler model. A separate cold process checks the serialized driver products with compilation forbidden. Completion is published only after both program and driver inventories pass. [PC orchestration](../ps5/prepare_cache.py), [Program producer](../nx2/prepare_program_bank.py), [Driver producer](../nx2/build_offline_driver.py)

The native host and both PC frontends share the initial NVN depth convention. The generation record stores the readable target identity, including depth, alignment and subgroup settings; the runtime logs its actual compilation stamp and driver UUID before admission. First-launch profile settings are imported before the early renderer starts.

Use `--prepared-cache DIR` or `PS5_PREPARED_CACHE` to reuse an already complete bundle. Native Windows builds require this option with a cache prepared on Linux/WSL. Source identity, portable metadata format, translated options, target model, seed, driver archive and pipeline recipe must match. Resolution, frame-generation and loading-artwork changes do not by themselves change the translated program identity. [Building](building.md), [Package validation](../ps5/prepared_cache.py)

For developer preparation after extracting the seed:

```bash
python3 -I -B ps5/prepare_cache.py \
  --seed work/assets/hyrule_shaders.bin \
  --profile PREMADE-PROFILES/4K-FSR1-30.txt \
  --jobs 2 --path-file work/prepared-cache.path
```

The final line and path file identify the complete prepared directory. Intermediate shards and interrupted driver work remain under `work/` for resumption. A program-only bundle is insufficient. Older complete bundles need the record-digest metadata added and resealed on the PC; their compatible shader and driver bytes do not need regenerating. Keep the generated package private. [Record metadata producer](../ps5/record_hashes.py)

## The renderer's own kernels

`prepared/hyrule_kernels.pack` holds machine code for the renderer's own compute and graphics pipelines, compiled on the PC by the same pinned driver as the guest programs. It has one record for each FSR 4 output size (1080p, 1440p, 2160p) and one, `renderer`, for the temporal upscaler chain, the shared FSR 3.1 inputs, FSR 3.1 itself, the reactive mask, FSR1, frame generation (the renderer's own and FSR 3.1's), the mesh fallback's helpers, the stand-in for the game's upscaling networks, the texture converters (ASTC, BC1, BC3, BC7 and the unswizzler) and a few single passes. The PC tool calls the same functions the console calls, so a pipeline is requested the same way in both places. A second, cold process then requests every pipeline with compilation forbidden, and the preparation fails if one is missing. [Format and reader](../gpu/vk/prepared_kernels.h), [Creation](../gpu/vk/host_kernel.h), [Modules](../gpu/renderer_kernels.h), [PC tool](../gpu/offline_driver_kernels.cpp)

The console opens the pack when one of these pipelines is first needed, not at startup, and checks each record's SHA-256 before use. The texture converters and the display's scaling pass can need it before the first game picture. They were compiled on the console at that same moment before, so the start does less work than it did, not more. Nothing else may open it that early. The pack names the shaders and sources it was made from; the title has the same name built in and refuses any other pack.

The pack is optional. Without a matching one, FSR 4 and the other features added with it are not offered, and what an older build already had works as before. `ps5/prepare_cache.py` adds or renews the pack in an otherwise current package and seals the package again, without translating or compiling any guest program.

A new renderer pipeline follows the same rule: create it with `host_kernel(info, out, true)`, add its module to `gpu/renderer_kernels.h` and `RENDERER` in `nx2/fsr4_sets.py`, and let the feature stay off when its pipeline is not in the pack.

## Texture-binding selection and release coverage

The previous PS5 default disabled submit-time capture with `RX_VK_CAPTURE=0`, which also enabled upstream's strict diagnostic shader matcher. PC preparation used normal canonical matching. This mismatch caused the intro exit for graphics key `0ed5737e4ec64d5d` and the game-start mesh exit for `f93c1d64658c850b`, although both shader keys and their compiled code were present.

PS5 now keeps capture off through a separate platform default, leaving the matcher in the canonical mode used by preparation. Manual threaded On and explicit diagnostic overrides retain their meaning. A sealed current-map proof must match the effective runtime policy; incompatible overrides fail at startup. The translator, target model and driver recipe identities stay unchanged.

PC preparation checks all current shader-map entries before expensive driver preparation and repeats the complete check with driver records before publication. The release proof covers every current mapped key/local variant, selectable base domain, owner-seed program, existing record and search twin, compute metadata completion, intentional network substitution and driver entry. The checker requires a search twin for every compute program that the global-table path can reach. A program is reachable when the table mode is on, it is not itself a twin or a substitution, and one of its stages reads global memory without the render area (stage 0, 1 or 5, or a fallback program). This is the runtime predicate in [global_table_eligibility.h](../gpu/vk/global_table_eligibility.h). The twin must be a genuine translation with the search flag, compute metadata and a driver entry. A base record copied under the twin ID is rejected. Coverage schema 2 records `compute_search_expected` and `compute_search_checked`. Console admission refuses proofs that lack those counts or report a difference between them. Console startup only reads its small hash-bound metadata and checks policy and inventories.

The default release scope is `map`. Historical captured bindings are audited and their gaps reported separately, as requested by the owner. Every reconstructable binding mismatch remains release-blocking. The authenticated Fritchii plain recipes are checked as declared unbound preparation states, not described as live captures. A separate `all` native audit requires every historical binding to be reconstructed; old traces with missing or incompatible descriptor evidence cannot pass that audit. [Selection producer](../ps5/selection_coverage.py), [Native checker](../gpu/prepared_selection_check.cpp), [Recipe provenance](../ps5/state_provenance.py), [Runtime admission](../gpu/vk/prepared_selection_policy.h)

The PC repair command [strict_binding_cache.py](../ps5/strict_binding_cache.py) accepts an original sealed package and captured requests with a genuinely translated strict delta. It independently replays the selected requests, checks exact flags, descriptor coordinates and shader bodies, and permits only ordinary fixed texture dimensions to differ. It then cold-checks the corresponding driver-cache aliases with compilation forbidden. It preserves the original bank prefix, driver pack and original compiler proof, updates the historical mappings in place, and seals the composed package with a separate proof. Use `--help` for the required input paths.

[compute_search_cache.py](../ps5/compute_search_cache.py) adds missing compute search twins to a sealed package in the same way. It runs the [twin preparer](../gpu/compute_search_twins.cpp) in parallel parts, using the unchanged seed producer and translator. Each base program is first replayed and must reproduce its stored record byte for byte; only then is the twin translated with search loads forced. The composer then verifies the new records natively, compiles their driver entries in parallel parts, and cold-checks each part in a new process with an empty cache. It appends the bank, index and pack to the base, shifts the new catalog rows, rebuilds the metadata and reseals. `compute-search-proof.json` binds the base prefix, the appended data and the checks. Full preparation ([prepare_cache.py](../ps5/prepare_cache.py)) adds the twins before driver compilation. Adding twins to an existing workspace always recompiles its driver products and never reuses them.

A search twin's driver record must also hold every pipeline of its base's record, including the base's known graphics states. The runtime switches to the twin at whatever state the base is drawn with. The driver frontend compiles known states only for the (key, variant) rows of `known_states.bin`, which name base variants, so twin records lacked them. The checker now requires each twin record to hold as many pipelines as its base's record. [twin_driver_cache.py](../ps5/twin_driver_cache.py) repairs a sealed package. It compiles each affected twin with its base's known states, seeded with the twin's existing record, and cold-checks every part with compilation forbidden. It then rewrites the pack in its original record order with those records replaced; programs, metadata and `known_states.bin` are unchanged. Its proof keeps the base catalog and record digest table, so validation shows that every other record is the base's. A full preparation gives the twins their base's known states while it compiles: each driver chunk reads the package's known states with a row for every search twin in the program bank at its base's states (`preparation_known_rows`), while the package's `known_states.bin` keeps naming base variants and its known-state coverage counts only those rows. The repair remains for packages sealed before this check.

In play, a draw state the package holds no full pipeline for is drawn with the pipeline linked from the program's prepared stage libraries. A full pipeline exists only for states captured before preparation (`known_states.bin`). On PS5, the worker's full build, a cold library's build and the quick build ask the package without compiling (`play_build` in `vk_draw.cpp`). On a miss they keep the linked pipeline and log `not in the prepared package: the linked one is drawn with`. Before this change, such a request was fatal (`prepared shader recipe is not a cache hit`) even though the draw already had a correct linked pipeline. A pipeline whose shaders are absent from the package remains fatal. Each thread keeps its 16 most recently used prepared driver records as pipeline caches, so a new area's first pipelines do not re-read and re-verify one record per pipeline.

Use the complete verified directory with `--prepared-cache`; driver-only proof reuse rejects composed packages because their separate binding proof must be retained. Older supplied caches need the new current-map certificate before staging. The exhaustive audit does not establish coverage for unrecorded bindings or recreate missing historical texture evidence. Console shader generation remains disabled.

During a fresh PC build, program admission verifies the seed and program bank before driver products exist. Only the offline tool can use this program-only admission path. The console continues to require the paired record-digest manifests and tables.

## Installed files and writable data

| File or directory | Purpose |
| --- | --- |
| `hyrule_shaders.bin` beside `eboot.bin` | Owner-derived seed; admission checks it against the prepared inventory. |
| `loading/logo.rgba` | The start-up screen's logo, made from [`assets/logo.png`](../assets/logo.png) by [`ps5/loading_assets.py`](../ps5/loading_assets.py). `PS5_LOADING_ARTWORK=FILE` names another picture. Over the loading screens in the game there is only a spinner. |
| `prepared/completion.json` | Build-time seal covering both completed inventories and their source/target identities. |
| `prepared/programs.manifest` | Actual program stamp, complete seed/record inventory and file digests. |
| `prepared/hyrule_programs.zst.bin` and `.zst.idx` | Compressed translated programs and index, read in place. |
| `prepared/hyrule_programs.meta.bin` and `.meta.idx` | Small, hash-bound compute metadata for selecting variants without loading their shader bodies. |
| `prepared/known_states.bin` | Historical graphics states mapped through verified current bindings. |
| `prepared/driver.manifest` and `.json` | Complete driver inventory, pinned archive, pipeline recipe and program-manifest identity. |
| `prepared/hyrule_driver.pack` and `.pack.idx` | Serialized per-program driver cache products, loaded on demand. |
| `prepared/hyrule_kernels.pack` | The renderer's own prepared pipelines (FSR 4, the temporal chain); optional, opened at first use. |
| `prepared/records.manifest` | Binds the record-digest tables to the original program and driver manifests and records the owner seed's size. |
| `prepared/hyrule_programs.records.sha256` and `hyrule_driver.records.sha256` | SHA-256 digests of indexed payload ranges, checked before each selected record is consumed. |
| Writable `cache/` | Validation records, runtime session data and texture learning under the selected data root. |
| Writable `radv-shader-cache/` | Separate driver disk cache for compatible runtime work. |

The global address-table ABI remains `0x475054420003`, including the corrected PS5 physical and virtual windows. Program format 2 explicitly serializes metadata, avoiding dependence on the PC and PS5 C++ container layouts. The actual translator stamp is compiled into both producers and runtime. Old pinned stamps and experimental baker outputs cannot replace the complete package. [Portable wire format](../gpu/vk/program_info_wire.h), [Translator identity](../nx2/translator_files.py)

The writable folders are in `/download0`, the console's private folder for this title; its own folder is only read. In a homebrew folder used instead of it, title-created files use permissions `0666` and directories `0777`, temporary files have the same before atomic publication, and a failed permission check prevents truncation or writing. Writes outside the chosen data root are refused, as are path aliases and symlink escapes. PS5 can report zero links for ordinary new files; the PS5 permission bridge accepts that value while still rejecting reported multiple links. It does not scan or repair old installations. [Permissions](../host/ps5/file_permissions.c), [Data roots](../host/ps5/data_dir.c), [Install and persistence](installing.md#where-settings-saves-and-caches-persist)

## Texture preparation

The Lossless profiles enable bounded texture load-ahead. It learns eligible resources during play and prepares newly announced, known live sources during light frames. Time, memory, inspection and ownership checks bound this work. First visits and unsupported resources still load on demand. This runs independently of the prepared shader package and does not preload the whole game or promise a particular level-loading time. [Texture implementation](../gpu/vk/vk_texture.cpp), [Regression](../tests/test_texture_ahead.py)
