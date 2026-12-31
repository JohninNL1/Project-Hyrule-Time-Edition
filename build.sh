#!/usr/bin/env bash
# Project Hyrule: build The Legend of Zelda: Ocarina of Time (1.1.1) for a jailbroken PS5 from your own .nup.
#
#   ./build.sh /path/to/oot.nup                # the picture is chosen in the game's settings menu (the default)
#   ./build.sh /path/to/oot.nup --profile 1080p60   # for testing, one fixed picture: 3D at 720p, FSR1 to 1080p, aiming at 60 fps
#   ./build.sh /path/to/oot.nup --profile 1080p60-fsr4   # 1080p with AMD FSR 4: 3D at 900p, aiming at 60 fps
#   ./build.sh /path/to/oot.nup --profile 1080p60-fsr4-fg   # the same at a locked 30, 60 shown with AMD's frame generation
#   ./build.sh                                 # uses the one *.nup beside this script
#   ./build.sh --check                         # checks the tools and dependencies without a game file
#
# Supply the prepared dependency bundle under deps/ (or name it with --deps DIR / PS5_DEPS); Git does not include it.
# Out comes dist/project-hyrule/PPSA93339/, ready for /data/homebrew/PPSA93339/ on the console. The first build prepares every shader on this PC (hours); later builds reuse that preparation, and an
# interrupted build continues where it stopped. ./build.sh --help lists every option.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ -d $root/deps && -z ${PS5_DEPS:-} ]] && export PS5_DEPS=$root/deps

args=("$@")
jobs_given=0
for a in "$@"; do [[ $a == --jobs || $a == --jobs=* || $a == -h || $a == --help ]] && jobs_given=1; done
if (( ! jobs_given )); then
    jobs=$(( $(nproc 2>/dev/null || echo 4) - 2 ))
    (( jobs < 1 )) && jobs=1
    args+=(--jobs "$jobs")
fi
exec python3 -I -B -u "$root/ps5/build_title.py" "${args[@]}"
