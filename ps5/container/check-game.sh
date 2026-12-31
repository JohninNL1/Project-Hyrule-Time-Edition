#!/bin/bash
# check-game.sh FILE: is this the right game file, and is every part of it that the build reads intact? Asked first, before the long work.
# 0: yes (and the build does not read it all again). 3: no, so trying again does not help. Anything else: the check itself did not run.
set -uo pipefail
game=$(realpath -- "$1") work=/b/project-hyrule/work
mark="$(stat -c '%s %Y' -- "$game") $game"
[[ $(cat "$work/.nup-checked" 2>/dev/null) != "$mark" ]] || { echo "checked already"; exit 0; }
python3 -I -c "import zstandard, lz4" || exit 1
python3 -I -X utf8 /proj/ps5/tools/check_nup.py "$game" || exit 3
mkdir -p "$work" && printf '%s\n' "$mark" > "$work/.nup-checked"
