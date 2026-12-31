#!/bin/bash
# progress.sh WORK: beside the title's build, says how far its quiet steps are, for the builder that shows it (builder/progress.go).
# One line when a number has changed: "@@ shaders translated 12000 of 57000". Read from what the steps write anyway.
cd "$1" || exit 0
said=
while sleep "${HYRULE_PROGRESS_SECONDS:-10}"; do
    log=work/logs/prepared-cache.log now=
    if [[ -f $log && $log -nt work/.nup-checked ]] && ! [[ work/logs/title.log -nt $log ]]; then
        if grep -q '"driver_chunk_verified"' "$log"; then
            now=$(awk -F'"chunks": ' '/"driver_chunk_verified"/ { n++; split($2, c, /[,}]/) } END { print "shaders compiled for the PS5", n, "of", c[1], "parts" }' "$log")
        elif grep -q '"verified_programs"' "$log"; then
            now=$(grep '"verified_programs"' "$log" | tail -1 | sed -E 's/.*"total_programs": ([0-9]+), "verified_programs": ([0-9]+).*/shaders translated \2 of \1/')
        fi
    fi
    [[ -z $now || $now == "$said" ]] || { echo "@@ $now"; said=$now; }
done
