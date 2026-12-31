#!/bin/bash
# Inside the container of build-mac.sh: tests/run_regressions.py on a copy of the source. The software Vulkan driver and the PC's
# FFmpeg are installed for this run only: the image the title is built in stays as it is.
set -euo pipefail
source /proj/ps5/container/sources.sh
D=/b/deps T=/tmp/project-hyrule
{ apt-get update && apt-get install -y --no-install-recommends mesa-vulkan-drivers libvulkan1 libavcodec-dev libswscale-dev libavutil-dev; } > /tmp/apt.log 2>&1 \
    || { tail -5 /tmp/apt.log; exit 1; }
lvp=/usr/share/vulkan/icd.d/lvp_icd.json; [[ -e $lvp ]] || ln -s "$(ls /usr/share/vulkan/icd.d/lvp_icd*.json | head -1)" "$lvp"
mkdir -p "$T/work"
rsync -rlpt --exclude /.git --exclude /work --exclude /dist --exclude /deps --exclude /.local --exclude '/PS5 title' --exclude '*.nup' --exclude __pycache__ \
    --exclude '*.so' --exclude '*.so.sha1' --exclude '*.dylib' --exclude .DS_Store /proj/ "$T/"
ln -s "$D" "$T/deps"
export PATH=$D/llvm/bin:$PATH VK_ICD_FILENAMES=$lvp
cd "$T"
# Two tests link the translator's objects and run the driver that compiles the shaders on the PC. Both are kept in the volume: the objects in
# /b/test-tools (only what changed is compiled again), the driver where the title's build makes it (HYRULE_OFFLINE_DRIVER: another folder).
# The first time makes them, some minutes each. A volume mounted read-only is read, not written.
tools=/b/test-tools/startup-bank driver=${HYRULE_OFFLINE_DRIVER:-/b/project-hyrule/work/ps5-offline-driver}
[[ ! -d $tools ]] || cp -a "$tools" work/
PS5_DEPS=$D python3 -I -B nx2/build_offline_bank.py --jobs "$1" > /tmp/bank.log 2>&1 || { echo "the translator's objects for the tests were not built:"; tail -20 /tmp/bank.log; exit 1; }
if mkdir -p "$tools" 2>/dev/null && [[ -w $tools ]]; then rsync -a --delete work/startup-bank/ "$tools/"; fi
if [[ ! -f $driver/provenance.json ]]; then mkdir -p "$driver"; cp --update=none /opt/pins/*.deb "$driver/"; fi
ln -s "$driver" work/ps5-offline-driver
mesa_tree
PS5_DEPS=$D PS5_HOST_CLC_BIN=$D/host-clc PS5_HOST_CLC_RUNTIME=$D/clc-runtime python3 -B -c 'import sys; sys.path.insert(0, "ps5"); import offline_driver
offline_driver.ensure_host_icd(offline_driver.Path(sys.argv[1]), offline_driver.Path("work/ps5-offline-driver"))' "$PS5_Mesa" > /tmp/driver.log 2>&1 \
    || { echo "the driver for the tests is not there:"; tail -20 /tmp/driver.log; exit 1; }
exec python3 -I -B tests/run_regressions.py --jobs "$1"
