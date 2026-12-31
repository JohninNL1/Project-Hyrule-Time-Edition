#!/usr/bin/env bash
# Project Hyrule on a Mac: the whole build of build.sh in an x86-64 Linux container (Docker Desktop with Rosetta, 24 GB of memory for it).
#
#   ./build-mac.sh deps                               # once, and after a new driver or SDK: builds deps from source
#   ./build-mac.sh /path/to/oot.nup [build.sh's options]   # the title: dist/project-hyrule/PPSA93339
#   ./build-mac.sh --check --profile 1080p60-fsr4     # any other build.sh call without a game file
#   ./build-mac.sh tests                              # the PC tests, with a software graphics driver (after deps)
#
# PS5_Mesa, PS5_Vulkan and PS5_PayloadSDK are read from the folder beside this one (or PS5_SOURCES=DIR), never written.
# All work stays in the Docker volume "hyrule-build", so a second build does only what changed. docs/building.md, "On a Mac".
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
sources=${PS5_SOURCES:-$(dirname -- "$root")} image=project-hyrule-build:amd64 volume=${HYRULE_VOLUME:-hyrule-build}
die(){ echo "build-mac: $*" >&2; exit 1; }
docker info >/dev/null 2>&1 || die "Docker is not running"
for r in PS5_Mesa PS5_Vulkan PS5_PayloadSDK; do [[ -d $sources/$r/.git ]] || die "$sources/$r is missing (PS5_SOURCES names its folder)"; done
read -r cpus memory < <(docker info --format '{{.NCPU}} {{.MemTotal}}')
gb=$(( memory / 1000000000 )); (( gb >= 8 )) || die "Docker has $gb GB of memory: give it 24 GB in its settings, under Resources"
least(){ printf '%s\n' "$@" | sort -n | head -1; }
# The container gets at most 40% of the Mac's memory, whatever Docker may use: a Mac that runs out of memory stops responding and restarts.
gb=$(least "$gb" "$(( $(sysctl -n hw.memsize) * 4 / 10000000000 ))")
docker build --quiet --platform linux/amd64 -t "$image" "$root/ps5/container" >/dev/null
run=(docker run --rm --init --platform linux/amd64 -v "$volume:/b" -v "$root:/proj:ro")
for r in PS5_Mesa PS5_Vulkan PS5_PayloadSDK; do run+=(-v "$sources/$r:/src/$r:ro"); done
# go: runs the container, and stops it when other programs leave the Mac less than 15% of its memory (finished work is kept in the volume).
go(){
    local name=hyrule-mac-$$ low=0 result=0 guard
    while sleep 3; do
        if (( $(sysctl -n kern.memorystatus_level) < 15 )); then low=$(( low + 1 )); else low=0; fi
        (( low < 2 )) || { echo "build-mac: the Mac is short of memory, so the build stops here. Close some programs and run the same command again: it continues." >&2
            docker stop -t 5 "$name" >/dev/null 2>&1; break; }
    done & guard=$!
    "${run[@]}" --name "$name" --memory "${gb}g" --memory-swap "${gb}g" "$@" || result=$?
    kill "$guard" 2>/dev/null || true
    exit "$result"
}

if [[ ${1:-} == deps ]]; then
    go -e JOBS="$(least $(( cpus - 2 )) $gb)" ${PS5_VULKAN_REVISION:+-e "PS5_VULKAN_REVISION=$PS5_VULKAN_REVISION"} "$image" bash /proj/ps5/container/deps.sh
fi

if [[ ${1:-} == tests ]]; then
    go "$image" bash /proj/ps5/container/tests.sh "$(least $(( cpus / 2 )) $(( gb / 2 )))"
fi

args=() jobs= out=$root/dist/project-hyrule
while (( $# )); do
    case $1 in
        *.nup) [[ -f $1 ]] || die "no game file at $1"; run+=(-v "$(cd -- "$(dirname -- "$1")" && pwd)/$(basename -- "$1"):/game/game.nup:ro"); args+=(/game/game.nup) ;;
        --out) out=${2:?--out takes a folder}; shift ;;
        --jobs) jobs=${2:?--jobs takes a number}; shift ;;
        *) args+=("$1") ;;
    esac
    shift
done
# (the console's own upscaler module and its start check: docs/building.md, "QSSR"; both off unless set)
if [[ -n ${PS5_QSSR_PRX:-} ]]; then
    [[ -f $PS5_QSSR_PRX ]] || die "no QSSR module at $PS5_QSSR_PRX"
    run+=(-v "$(cd -- "$(dirname -- "$PS5_QSSR_PRX")" && pwd)/$(basename -- "$PS5_QSSR_PRX"):/game/qssr.prx:ro" -e PS5_QSSR_PRX=/game/qssr.prx)
fi
[[ -z ${PS5_QSSR:-} ]] || run+=(-e "PS5_QSSR=$PS5_QSSR")
# (measured: a large game file takes 1.5 GB to compile; a preparation worker 0.4 GB, but a few shader blocks 5 to 7 GB: title.sh starts fewer while one runs)
[[ -n $jobs ]] || jobs=$(least $(( cpus - 2 )) $(( gb * 10 / 18 )))
mkdir -p "$out"
go -v "$out:/out" -e PS5_PREPARE_JOBS="${PS5_PREPARE_JOBS:-$(least $(( cpus - 2 )) $(( gb * 2 / 5 )) 16)}" "$image" \
    bash /proj/ps5/container/title.sh ${args[@]+"${args[@]}"} --jobs "$jobs" --out /out
