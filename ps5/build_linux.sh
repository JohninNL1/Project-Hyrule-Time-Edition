#!/usr/bin/env bash
# Linux extraction, lifting and title assembly worker for ps5/build_title.py.
set -euo pipefail

TITLE_ID=PPSA93339
# (the game's program as the build lifts it, decompressed: the same from any good dump of 1.1.1)
EXEFS_SHA256="2591fb99008d0814f8056c3f36b36790048ed857ff0ae2bb3a4c1e37b960a4de  main
94c154d83cbaca00d092958cc2b3a0494d7308fe49de8cb33ece7e9e67303ea7  main.npdm
219f25ef4a64a704e86dacfeb25d9e8977045f2145e629268b94baf34d5e0bbe  rtld
3ae3cd4cf340d72bdaba9e6f66016a74c1eae13737a5f7299375ed6654b9b1c5  sdk
0d32c4bdbcfcfa1c4110c37eff18eaf70061a55090b7fedc741a2e37224065ba  subsdk0"

die() { printf '\nbuild: %s\n' "$*" >&2; exit 1; }
step() { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }

game= jobs= skip_hash=
while (( $# )); do
    case $1 in
        --jobs) jobs=${2:?--jobs takes a number}; shift ;;
        --skip-hash-check) skip_hash=1 ;;
        -*) die "unknown worker option $1" ;;
        *) game=$1 ;;
    esac
    shift
done
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ -n $game ]] || die "pass an explicit NUP to the build worker"
[[ -f $game ]] || die "no such file: $game"
game=$(realpath -- "$game")
deps=${PS5_DEPS:?PS5_DEPS is required}
staging=${PS5_DIST:?PS5_DIST is required}
cd "$root"
logs="$root/work/logs"
mkdir -p "$logs"

run() {   # log-name command...: quiet while it works, the end of its log when it fails
    local log="$logs/$1.log" start=$SECONDS
    shift
    "$@" > "$log" 2>&1 || { tail -n 40 "$log" >&2; die "that step failed; the whole log: $log"; }
    note "done in $(( SECONDS - start )) s"
}

step "this PC"
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || die "this builds on x86-64 Linux (or Ubuntu under WSL) only"
[[ -d $deps/llvm && -d $deps/python && -d $deps/ps5-payload-sdk && -d $deps/PS5_Vulkan ]] ||
    die "PS5_DEPS is incomplete: $deps"
for command in bash tar sha256sum awk sed sort comm find cp; do
    command -v "$command" > /dev/null || die "$command is needed (it is part of every Linux system's base tools)"
done
case $root in
    /mnt/[a-z]/*) note "warning: building on a Windows drive under WSL can be slower than using a Linux filesystem." ;;
esac
export PATH="$deps/llvm/bin:$deps/python/bin:$PATH"
export PS5_CLANG="$deps/llvm/bin/clang" LLVM_CONFIG="$deps/llvm/bin/llvm-config"
export PS5_PAYLOAD_SDK="$deps/ps5-payload-sdk" PS5_VULKAN="$deps/PS5_Vulkan" PS5_MIHAWKGEN="$deps/PS5_MihawkGen"
export PS5_DEPS="$deps"
# (2026-11-27) The settings this release is built and tested with, as build.cmd sets them: the lifted code's floats as host
# floats (nx2/fp_native.py; 2: the helpers in the hot functions too, 1: the level before that) and the game's hot code built with the shipped profile. Set either one outside to change it; set it
# empty (RX_FP_NATIVE= PS5_PGO=) for a build without it
export RX_FP_NATIVE="${RX_FP_NATIVE-2}" PS5_PGO="${PS5_PGO-$root/ps5/profiles/vk.profdata}"
unset PYTHONPATH PYTHONHOME
python="$deps/python/bin/python3"
"$python" -c 'import capstone, unicorn, numpy, zstandard, lz4' 2> /dev/null || die "the bundled Python in deps/python does not run"
"$PS5_CLANG" --version > /dev/null 2>&1 || die "the bundled clang in deps/llvm does not run"
ulimit -s unlimited 2> /dev/null || ulimit -s 1048576 2> /dev/null || note "warning: the stack size could not be raised (ulimit -s)"
mem_gb=$(awk '/MemTotal/ { printf "%d", $2 / 1048576 }' /proc/meminfo)
if [[ -z $jobs ]]; then
    jobs=$(( mem_gb / 6 ))
    (( jobs <= $(nproc) )) || jobs=$(nproc)
    (( jobs >= 1 )) || jobs=1
fi
note "ok: $(nproc) cores, $mem_gb GB of memory, $jobs files at once (--jobs)"
(( mem_gb >= 8 )) || note "warning: under 8 GB of memory; under WSL, raise it in %UserProfile%\\.wslconfig (memory=12GB)"

step "your game file"
check="$root/work/.nup-checked"
mark="$(stat -c '%s %Y' -- "$game") $game"
if [[ -n $skip_hash ]]; then
    mark="$mark [unchecked]"
    note "not checked (--skip-hash-check)"
elif [[ $(cat "$check" 2> /dev/null) == "$mark" ]]; then
    note "checked already"
else
    note "(if this check fails on a dump you know is good, run the same command again with --skip-hash-check at the end)"
    if ! "$python" -I -X utf8 ps5/tools/check_nup.py "$game" | sed 's/^/    /'; then
        die "$(basename -- "$game") is not a good .nup of Ocarina of Time 1.1.1 (see above). If you are sure it is your own good
dump (the check re-reads each file up to five times; a PC with unstable memory, XMP/EXPO on, can fail it), you can try:
    bash build.sh $(printf '%q' "$game") --skip-hash-check
That build is unsupported: a damaged file then shows as crashes or wrong pictures in the game."
    fi
    printf '%s\n' "$mark" > "$check"
fi

exefs_ok() {   # the extracted program is the one this build is for
    [[ -n $skip_hash ]] || (cd "$root/work/game/exefs" 2> /dev/null && sha256sum --quiet --check <<< "$EXEFS_SHA256" > /dev/null 2>&1)
}

step "the game's program: read out of the .nup and translated to C (5 to 15 minutes)"
# (what the translation reads: the lifter and what it imports, the game's patches, the translator, the lists they go by; and the names
# of the host's hooks, which decide the SDK functions it replaces and the stubs it writes. ps5/win_build.py has the same list, and
# tests/test_lift_stamp.py holds both to what nx2/lift.py imports. A file that is not there adds no line)
lift_files=(nx2/lift.py nx2/scalarfp.py nx2/cmpflags.py nx2/fastvec.py nx2/guest_locals.py nx2/vecfp.py nx2/fastfp.py nx2/fpxkeep.py nx2/ran_funcs.txt
    nx2/oot_site_fixes.py nx2/oot_patches.py nx2/split_hot.py ps5/profiles/hot_funcs_hyrule_v3.txt nx2/lift_guard.py nx2/lift_guard.txt
    nx2/adr_entries.py nx2/chunks.py nx2/entry_hooks.py nx2/image.py nx2/insn.py nx2/kit.py nx2/lift_fixes.py nx2/lifted_c.py nx2/nso2.py
    nx2/oot_fov.py nx2/oot_headset.py nx2/oot_jitter.py nx2/oot_shadow.py nx2/oot_wide.py nx2/poll.py nx2/standalone.py nx2/suyu_rt_fixes.py
    nx2/whole_write.py third_party/a64-kit/hos/nx_image.py third_party/a64-kit/lift/a64_lift.py third_party/a64-kit/lift/a64_rtgen.py
    third_party/a64-kit/lift/a64emit.cpp third_party/a64-kit/lift/a64emit.py third_party/a64-kit/lift/build_emit.py
    third_party/a64-kit/lift/suyu/arm64_to_c.h third_party/a64-kit/tools/nso.py third_party/a64-kit/tools/toolchain.py)
lift_inputs() {
    local file
    for file in "${lift_files[@]}"; do
        if [[ -f $file ]]; then sha256sum "$file"; fi
    done
    { grep -hoE '^(HLE|ENTRY_HOOK_SYM|ENTRY_HOOK_SYM_FROM)\([^)]*\)|^void imp_[A-Za-z0-9_]+\(Ctx' host/*.c 2> /dev/null || true; } | LC_ALL=C sort
}
lift_mark="$mark $(lift_inputs | sha256sum | cut -c1-16)"
if [[ -f work/lift/sa/gen/a64_table.c && -f work/lift/sa/image/image.bin && $(cat work/lift/.done 2> /dev/null) == "$lift_mark" ]]; then
    note "done already, from this file"
else
    rm -f work/lift/.done
    for attempt in 1 2 3; do
        rm -rf -- "$root/work/game"
        run game-extract "$python" -I -u -X utf8 nx2/nup.py "$game" --only exefs --extract "$root/work/game"
        exefs_ok && break
        note "the extracted program does not match its hash (attempt $attempt): extracting it again"
        (( attempt < 3 )) || die "the game's program never extracted right: not Ocarina of Time 1.1.1, or this PC's memory is unstable"
    done
    mkdir -p "$root/work/lift/image"
    OOT_WORK="$root/work/lift" A64_HOT_FUNCS="$root/ps5/profiles/hot_funcs_hyrule_v3.txt" A64_HOT_CHUNK=1 \
        run game-lift "$python" -I -u -X utf8 nx2/lift.py --standalone --write --exefs "$root/work/game/exefs" --work "$root/work/lift"
    run game-split-hot "$python" -I nx2/split_hot.py work/lift/sa/gen
    run game-patches "$python" -s -E nx2/oot_patches.py work/lift/sa/gen
    printf '%s\n' "$lift_mark" > work/lift/.done
fi

step "the game's shader list and button prompts, from its files (5 to 10 minutes)"
romfs="$root/work/romfs"
assets="$root/work/assets"
drawn=$("$python" -I -X utf8 nx2/prompt_assets.py --stamp)   # (another once the pictures' drawing changes)
if [[ -f $assets/hyrule_shaders.bin && $(cat "$assets/.done" 2> /dev/null) == "$mark $drawn" ]]; then
    note "done already, from this file"
else
    # (only the pictures' drawing changed: the shader list, which the prepared package is made for, stays as it is)
    listed=0
    [[ -f $assets/hyrule_shaders.bin && $(cat "$assets/.done" 2> /dev/null) == "$mark"* ]] && listed=1
    (( listed )) || rm -rf -- "$assets"
    rm -rf -- "$assets/prompts" "$romfs"
    mkdir -p "$assets"
    run game-romfs "$python" -I -u -X utf8 nx2/nup.py "$game" --only romfs --extract "$root/work/romfs-extract" \
        --romfs-parts "Shader/,Layout2Shader/,Lib/,Movie/Ndve/,Effect/,Pack/ZsDic.pack.zs,System/Resource/,UI/Layout2Archive/,Font2/"
    found=$(find "$root/work/romfs-extract" -maxdepth 3 -type d -name romfs | head -1)
    [[ -n $found ]] || die "the .nup's romfs was not extracted; the log: $logs/game-romfs.log"
    heads=$(find "$root/work/romfs-extract" -maxdepth 3 -name romfs_zstd_heads.txt | head -1)
    if [[ -n $heads ]] && (( $(wc -l < "$heads") > 1 )); then
        die "game files failed their hashes as they were extracted ($heads lists them): run again; if it repeats, this PC's memory is unstable"
    fi
    mv -- "$found" "$romfs"
    rm -rf -- "$root/work/romfs-extract"
    (( listed )) || run shader-list "$python" -I -X utf8 nx2/shader_census.py "$romfs" --out "$assets/hyrule_shaders.bin"
    # (without the prompts the game is built all the same and shows the Switch's icons)
    if "$python" -I -X utf8 nx2/prompt_assets.py --romfs "$romfs" --out "$assets/prompts" --fixed ps5 > "$logs/prompts.log" 2>&1; then
        note "button prompts made"
    else
        rm -rf -- "$assets/prompts"
        note "warning: the button prompts were not made (the log: $logs/prompts.log)"
    fi
    rm -rf -- "$romfs"
    printf '%s\n' "$mark $drawn" > "$assets/.done"
fi
# (the player's hands in the PS VR2; without this file the game is built all the same, and Link's hands stay with Link)
if "$python" -I -X utf8 nx2/link_arms.py --game "$game" --assets "$assets" --mark "$mark" > "$logs/link-arms.log" 2>&1; then
    note "Link's arms for the headset are there"
else
    note "warning: Link's arms for the headset were not made (the log: $logs/link-arms.log)"
fi

step "the PS5 shaders and driver cache, prepared on this PC"
if [[ -z ${PS5_PREPARED_CACHE:-} ]]; then
    [[ -f ${PS5_STARTUP_PROFILE:-} ]] || die "PS5_STARTUP_PROFILE is required; run the public build.sh entry point"
    cache_path="$logs/prepared-cache.path"
    rm -f -- "$cache_path"
    run prepared-cache "$python" -I -B ps5/prepare_cache.py --seed "$assets/hyrule_shaders.bin" \
        --profile "$PS5_STARTUP_PROFILE" --jobs "${PS5_PREPARE_JOBS:-$(( jobs < 3 ? jobs : 3 ))}" --path-file "$cache_path"
    IFS= read -r PS5_PREPARED_CACHE < "$cache_path"
    export PS5_PREPARED_CACHE
fi
run prepared-cache-check "$python" -I -B ps5/prepared_cache.py "$PS5_PREPARED_CACHE" \
    --seed "$assets/hyrule_shaders.bin" --profile "$PS5_STARTUP_PROFILE"

step "the title: the game, the runtime and the renderer compiled and linked (30 to 90 minutes the first time)"
# (2026-11-26) A failed compile is tried once more by itself: what compiled is kept, so the second run only does what is left. A
# compiler killed once (memory short, a PC's unstable memory) usually gets through the second time. PS5_VK_PGO set outside
# (a counting build, "gen", or another profile) is used instead of the shipped profile
vk_pgo="${PS5_VK_PGO:-$root/ps5/profiles/vk.profdata}"
for attempt in 1 2; do
    if PS5_VK_PGO="$vk_pgo" PS5_VK_LTO=thin "$python" -I ps5/build.py --jobs "$jobs" 2>&1 | tee "$logs/title.log"; then
        break
    fi
    (( attempt < 2 )) || die "the title was not built twice; the whole log: $logs/title.log (if the compiler was killed for want of memory, use --jobs 2 or --jobs 1)"
    note "the title's build failed (the end of its log is above): trying once more, with what compiled kept"
done
title="$staging/$TITLE_ID"
[[ -f $title/eboot.bin && -f $title/image.bin ]] || die "no title at $title; the log: $logs/title.log"

step "the title folder"
cp -- "$assets/hyrule_shaders.bin" "$title/"
rm -f -- "$title/hyrule_arms.bin"
[[ ! -f $assets/hyrule_arms.bin ]] || cp -- "$assets/hyrule_arms.bin" "$title/"
# The historical state list is preparation input on the PC; the console uses the prepared mapping.
rm -f -- "$title/hyrule_pipeline_states_shipped.bin"
rm -rf -- "$title/prompts" "$title/mods"
# (the textures go as they are finished, prompts/ps5/Common.bntx.zs; what a PC makes them from, 260 MB, stays here)
[[ -d $assets/prompts ]] && cp -r -- "$assets/prompts" "$title/prompts" && rm -f -- "$title/prompts/Common.bntx" "$title"/prompts/*/textures.bin ||
    note "no button prompts (see $logs/prompts.log): the game shows the Switch's"
cp -r -- "$root/title/mods" "$title/mods"
# (which shaders the console loads ahead: known only once the prepared package is there)
run start-list "$python" -I -B nx2/start_list.py "$title/prepared"
