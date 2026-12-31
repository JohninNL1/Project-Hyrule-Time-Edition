# Native FSR1 output

Project Hyrule uses AMD's public FP32 EASU and RCAS shaders as an SDR spatial output stage after frame generation. Both real and generated images use the output path before output-sized overlays. FSR1 needs no motion vectors or private neural weights. The separately selected Lossless backend still needs its own compatible private pack.

Select `upscaling=3` in the matching runtime options and a supported display mode. The supplied Lossless profile pairs target 1080p or 720p internal rendering with automatic supported display output, including 4K. Display selection and pacing are handled by this port's presenter. This module does not independently request 120 Hz. See [configuration](../../../../docs/configuration.md) and [presentation architecture](../../../../docs/architecture.md).

`vk_fsr1.cpp` and its loader own the native resources. Unsupported formats, HDR, invalid slots or unavailable resources retain the ordinary presentation path. Equal source/output extents need no upscaling. Output transfer handles the actual UNORM or sRGB swapchain and CRT sampling requirements; changing size or disabling the stage respects queued GPU ownership.

The public shader source is embedded in `shaders.h`. From the project root:

```sh
python3 gpu/vk/shaders/fsr1/compile_shaders.py --check
python3 gpu/vk/shaders/fsr1/compile_shaders.py
```

The first command checks source freshness without modifying generated headers. Regeneration needs the compiler named in the script. Pixel fixtures exercise edges, sharpening, linear/sRGB transfer and presentation fallbacks. [Testing](../../../../docs/testing.md) distinguishes host Vulkan execution from pending PS5 output and timing measurements.

[Source and pins](SOURCE.txt) retain the AMD and reference-port attribution. [LICENSE.txt](LICENSE.txt) carries AMD's MIT license. [Adaptation](ADAPTATION.md) records the local integration.
