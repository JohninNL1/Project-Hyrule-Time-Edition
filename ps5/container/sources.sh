# Read by the other scripts here (never run by itself): downloads that are tried again, and the source trees the PS5 SDK, the driver and
# the runtime are built from, each at one fixed revision. A tree beside this repository is used when build-mac.sh mounts it at /src;
# otherwise exactly that revision is downloaded into the build's own volume, once.
pin(){ python3 -I -c "import json,sys;d=json.load(open('/proj/ps5/driver/manifest.json'));print(d[sys.argv[1]][sys.argv[2]])" "$1" "$2"; }

again(){   # again COMMAND...: up to five times, with a longer wait each time (a connection that drops, a server that is busy)
    local n
    for n in 1 2 3 4 5; do
        "$@" && return 0
        (( n < 5 )) || break
        echo "    that did not work (attempt $n of 5): once more in $(( n * ${HYRULE_RETRY_SECONDS:-15} )) s"
        sleep $(( n * ${HYRULE_RETRY_SECONDS:-15} ))
    done
    return 1
}

revision_there(){ git -C "$1" cat-file -e "$2^{commit}" 2>/dev/null; }
source_tree(){   # source_tree NAME URL REVISION: sets the variable NAME to its folder
    local at=/src/$1
    if ! revision_there "$at" "$3"; then
        at=/b/src/$1
        if ! revision_there "$at" "$3"; then
            echo "    downloading $1 ($3)"
            rm -rf -- "$at"; mkdir -p "$at"; git -C "$at" init -q
            again git -C "$at" fetch -q --depth 1 "$2" "$3" || { echo "$1 could not be downloaded from $2"; return 1; }
            git -C "$at" update-ref refs/heads/pinned FETCH_HEAD
            revision_there "$at" "$3" || { echo "$2 has no revision $3"; return 1; }
        fi
    fi
    printf -v "$1" %s "$at"
}
mesa_tree(){ mesa=$(pin mesa revision); source_tree PS5_Mesa "$(pin mesa repository)" "$mesa"; }
sdk_tree(){ sdk=$(pin sdk revision); source_tree PS5_PayloadSDK "$(pin sdk repository)" "$sdk"; }
vulkan_tree(){ vulkan=${PS5_VULKAN_REVISION:-7f492b4c6f67a4e8c8c67a4272cfeef22abea9cc}; source_tree PS5_Vulkan https://github.com/mihawk-99/PS5_Vulkan "$vulkan"; }
