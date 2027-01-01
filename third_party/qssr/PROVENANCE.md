# Vulkan bridge for the PS5's own upscaler

`qssr_vulkan_bridge.cpp` and `qssr_vulkan_bridge.h`, API v1: source code that lets a Vulkan program on a base PS5 call the
console's own upscaler module (`libScePsmlMfsr2b.prx`). They were written for the runtime of
<https://github.com/mihawk-99/PS5_Vulkan> (`runtime/qssr/`) and offered to it as a pull request; they stand here so that this
repository builds without it.

Hyrule extends API v1 to pass a caller-owned R8_UNORM particle mask into the dispatch. The probe tested the original unmasked path. The local SHA-256 values are

- `qssr_vulkan_bridge.cpp` `b603ba73129ce80adfc6504fed5cdf3ca7de548bc25bcdab2919d798b684d3d5`
- `qssr_vulkan_bridge.h` `6713ec9af383580ca985dcafd511a008352884e4c0583b0eb4ee5442a5673b3a`

`ps5/qssr_assets.py` checks both before it compiles them, and `tests/test_ps5_qssr_package.py` holds the same numbers. A changed
bridge needs new numbers there, on purpose. `gpu/vk/qssr_stream.cpp` and `gpu/vk/vk_qssr_ps5.cpp` are this project's own callers.

**The module itself is not here and is not offered by this project.** It belongs to Sony. A build uses the copy that you took from
your own console, and only when you name it (`docs/building.md`, "QSSR").

Licence: MIT.

```
Copyright (C) 2026 Mihawk

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
