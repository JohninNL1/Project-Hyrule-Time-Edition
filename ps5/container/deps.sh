#!/bin/bash
# Inside the build's container (builder/, build-mac.sh): the PS5 SDK, the driver, FFmpeg, zstd and the packaging tool from source, into
# /b/deps. The revisions are those of ps5/driver/manifest.json. Work that is complete is kept: run it again after an interruption.
set -euo pipefail
source /proj/ps5/container/sources.sh
want=$(pin artifact sha256) jobs=${JOBS:?}
V=/b/PS5_Vulkan D=/b/deps R=/b/deps-work A=.deps/native/radv-release/lib/libvulkan_radeon.ps5.a
mkdir -p "$V" "$D" "$R" /b/cache
step(){ printf '\n==> %s\n' "$*"; }
made=$( (cat /proj/ps5/driver/manifest.json /proj/ps5/container/{deps,sources}.sh /proj/ps5/tools/build-{zstd,ffmpeg}.sh; echo "${PS5_VULKAN_REVISION:-}") | sha256sum | cut -c1-64)
if [[ $(cat "$D/.complete" 2>/dev/null) == "$made" ]]; then echo "the PS5 SDK, the driver and the libraries are ready"; exit 0; fi

step "the source code of the PS5 SDK, the driver and the runtime"
sdk_tree; mesa_tree; vulkan_tree

step "the PS5 SDK ($sdk)"
git -C "$PS5_Vulkan" archive "$vulkan" | tar -xf - -C "$V"
if [[ $(cat "$V/.deps/native/ps5-payload-sdk/.ps5-sdk-revision" 2>/dev/null) != "$sdk" ]]; then
    rm -rf -- "$R/sdk"; mkdir -p "$R/sdk"; git -C "$PS5_PayloadSDK" archive "$sdk" | tar -xf - -C "$R/sdk"
    again bash "$R/sdk/platform/tools/setup-sdk.sh" "$V/.deps/native/ps5-payload-sdk" "$sdk" /b/cache
fi
export PS5_PAYLOAD_SDK=$V/.deps/native/ps5-payload-sdk

step "the driver ($mesa)"
if [[ $(sha256sum "$V/$A" 2>/dev/null | cut -d' ' -f1) != "$want" ]]; then
    printf '#!/bin/sh\nexec /usr/bin/ninja -j %s "$@"\n' "$jobs" > /usr/local/bin/ninja-jobs; chmod +x /usr/local/bin/ninja-jobs
    (cd "$V" && PS5_CLANG=/usr/bin/clang-21 LLVM_CONFIG=/usr/bin/llvm-config-21 PS5_MESA_FORK=$PS5_Mesa PS5_MESA_REVISION=$mesa \
        MESON=/usr/local/bin/meson NINJA=/usr/local/bin/ninja-jobs bash tools/build-radv.sh release)
fi
got=$(sha256sum "$V/$A" | cut -d' ' -f1)
[[ $got == "$want" ]] || { echo "the driver archive is $got, ps5/driver/manifest.json names $want: see docs/building.md, \"Another driver version\""; exit 1; }

export PS5_CLANG=/usr/bin/clang-18 LLVM_CONFIG=/usr/bin/llvm-config-18
step "zstd, FFmpeg and the packaging tool"
for m in zstd ffmpeg; do
    mkdir -p "$R/ps5/tools"; cp "/proj/ps5/tools/build-$m.sh" "$R/ps5/tools/"
    bash "$R/ps5/tools/build-$m.sh" > "$R/$m.log" 2>&1 || { tail -20 "$R/$m.log"; exit 1; }
done
mkdir -p "$V/build/host"
N=$V/tooling/native
clang++-18 -std=c++20 -O2 "$N/native_app_builder.cpp" "$N/self_container.cpp" "$N/elf_object.cpp" "$N/sce_module_writer.cpp" -l:libz.a \
    -o "$V/build/host/ps5-native-tool"
# (the C library every title carries: PS5_Vulkan makes it from its own source, and its repository holds only the hash)
clang++-18 -std=c++20 -O2 "$N/libc_builder.cpp" -o "$R/libc-builder"
"$R/libc-builder" "$N/runtime/api-surface.txt" "$N/runtime/imports.txt" "$R/libc.raw.elf"
"$V/build/host/ps5-native-tool" self --sign --in "$R/libc.raw.elf" --out "$V/runtime/libc.prx"
(cd "$V/runtime" && sha256sum -c libc.prx.sha256)

step "headers"
clone(){ [[ -d $D/cpm/$1 ]] || { rm -rf -- "$R/clone"; again git clone -q --depth 1 --branch "$3" "$2" "$R/clone"; rm -rf -- "$R/clone/.git"
    mkdir -p "$(dirname "$D/cpm/$1")"; mv "$R/clone" "$D/cpm/$1"; }; }
clone vulkanheaders/v1.4.345 https://github.com/KhronosGroup/Vulkan-Headers v1.4.345
clone spirv-headers/vulkan-sdk-1.4.341.0 https://github.com/KhronosGroup/SPIRV-Headers vulkan-sdk-1.4.341.0
clone vulkanmemoryallocator/v3.3.0 https://github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator v3.3.0

step "the bundle"
rsync -rlpt --delete "$PS5_PAYLOAD_SDK/" "$D/ps5-payload-sdk/"
rsync -rlpt --delete --exclude /.deps/work --exclude /.deps/native/ps5-payload-sdk --exclude /probes "$V/" "$D/PS5_Vulkan/"
for m in zstd ffmpeg; do rsync -rlpt --delete "$R/.local/ps5-deps/$m/" "$D/$m/"; done
mkdir -p "$D/host-clc" "$D/clc-runtime" "$D/python/bin"
C=$V/.deps/work/radv-clc-build/src/compiler
cp "$C/clc/mesa_clc" "$C/spirv/vtn_bindgen2" "$D/host-clc/"
cp -L /usr/lib/x86_64-linux-gnu/libLLVMSPIRVLib.so.21.1 /usr/lib/llvm-21/lib/libclang-cpp.so.21.1 "$D/clc-runtime/"
ln -sfn /usr/lib/llvm-18 "$D/llvm"; ln -sfn /usr/bin/python3 "$D/python/bin/python3"
echo "$made" > "$D/.complete"
echo "complete: $(du -sh "$D" | cut -f1)"
