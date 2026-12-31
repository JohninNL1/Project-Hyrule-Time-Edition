#!/bin/bash
# shader-blocks.sh MOST FILE: keeps the driver step of the shader preparation inside the container's memory limit.
# FILE says how many shader blocks may run (nx2/build_offline_driver.py reads it before each block; written beside it and renamed, so it is
# never seen empty). A block takes 0.4 GB, but a few take 5 to 7 GB, and which ones is not known before. So one big block may run for every
# 8 GB of the limit: a newer one is paused (SIGSTOP) when it passes 1.5 GB, and goes on when an older one is done.
# From 85% of the limit only the oldest big one runs, and the others wait until it is under 70%: let on just under the mark, they crept up to the
# limit (2026-12-31), where the system ends the largest process, the one with the most work done. From 93% the newest big one is ended here
# instead; its part is compiled again after the others (run_parts in build_offline_driver.py), and what it had finished is kept.
most=$1 file=$2 big=${SHADER_BLOCK_BIG_MB:-1500} each=${SHADER_BLOCK_MB:-8192} group=${SHADER_BLOCK_CGROUP:-/sys/fs/cgroup}
limit=$(cat "$group/memory.max" 2>/dev/null || echo max)
[[ $limit =~ ^[0-9]+$ ]] || { echo "$most" >"$file"; exit 0; }
fit=$(( limit / 1048576 / each )); (( fit > 0 )) || fit=1
while :; do
    used=$(awk -v limit="$limit" '$1 == "anon" { print int($2 * 100 / limit) }' "$group/memory.stat"); used=${used:-0}
    may=$fit; (( used < 85 )) || may=1
    n=0 all=0 newest=
    while read -r pid rss state; do   # (the blocks being checked first, which takes a minute, then the oldest: the first big one always runs)
        all=$(( all + 1 ))
        if (( rss <= big * 1024 )); then
            [[ $state != T* ]] || kill -CONT "$pid"
            continue
        fi
        n=$(( n + 1 ))
        (( n == 1 )) || newest=$pid
        if (( n > may )); then [[ $state == T* ]] || { kill -STOP "$pid" && echo "shader block $pid waits for memory ($used% in use)"; }
        elif [[ $state == T* ]] && (( n == 1 || used < 70 )); then kill -CONT "$pid" && echo "shader block $pid goes on ($used% in use)"; fi
    done < <(ps -eo pid=,etimes=,rss=,stat=,args= | awk '/offline_driver_cache/ && !/awk/ { print /--verify/ ? 0 : 1, $2, $1, $3, $4 }' | sort -k1,1n -k2,2nr -k3,3n | cut -d' ' -f3-)
    if (( used >= 93 )) && [[ -n $newest ]]; then kill -KILL "$newest" && echo "shader block $newest is ended ($used% in use): its part comes again later"; fi
    # (paused blocks count as running for the reader of FILE; every 4% below 88% has room for one more small block)
    if (( used < 35 )); then now=$most; elif (( used < 88 )); then now=$(( all + (88 - used) / 4 )); else now=$all; fi
    (( now >= 2 )) || now=2
    (( now <= most )) || now=$most
    [[ $(cat "$file" 2>/dev/null) == "$now" ]] || { echo "$now" >"$file.next" && mv "$file.next" "$file"; }
    sleep "${SHADER_BLOCK_SECONDS:-1}"
done
