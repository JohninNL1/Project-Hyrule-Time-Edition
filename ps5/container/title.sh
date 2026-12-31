#!/bin/bash
# Inside the build's container (builder/, build-mac.sh): the project's own build.sh on a copy of the source, with its work kept between runs.
set -euo pipefail
source /proj/ps5/container/sources.sh
mesa_tree
W=/b/project-hyrule D=/b/deps
[[ -f $D/clc-runtime/libclang-cpp.so.21.1 ]] || { echo "no dependencies yet: the step that makes them comes first (build-mac.sh deps)"; exit 1; }
mkdir -p "$W"
rsync -rlpt --delete --exclude /.git --exclude /work --exclude /dist --exclude /deps --exclude /.local --exclude '/PS5 title' --exclude '*.nup' --exclude __pycache__ \
    --exclude '*.so' --exclude '*.so.sha1' --exclude '*.dylib' --exclude .DS_Store /proj/ "$W/"
mkdir -p "$W/work/ps5-offline-driver"; cp --update=none /opt/pins/*.deb "$W/work/ps5-offline-driver/"
export PATH=$D/llvm/bin:$PATH PS5_DEPS=$D PS5_MESA_FORK=$PS5_Mesa PS5_HOST_CLC_BIN=$D/host-clc PS5_HOST_CLC_RUNTIME=$D/clc-runtime
# (how many shader blocks may be compiled at this moment: it depends on the memory in use)
export HYRULE_DRIVER_WORKER_BUDGET=/tmp/shader-blocks
echo "${PS5_PREPARE_JOBS:-3}" >"$HYRULE_DRIVER_WORKER_BUDGET"
bash /proj/ps5/container/shader-blocks.sh "${PS5_PREPARE_JOBS:-3}" "$HYRULE_DRIVER_WORKER_BUDGET" &
bash /proj/ps5/container/progress.sh "$W" &
cd "$W"; exec bash ./build.sh "$@"
