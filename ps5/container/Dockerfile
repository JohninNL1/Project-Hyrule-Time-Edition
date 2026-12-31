# The build environment of the builder (builder/) and build-mac.sh: x86-64 Ubuntu 26.04 with clang 18.1.8 (the game and the title) and
# clang 21.1.8 (the driver). The driver's archive has a fixed hash (ps5/driver/manifest.json), so the compilers must stay these: the
# packages come from Ubuntu's archive as it was on one day. Only when that archive cannot be reached, from today's.
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd
ENV DEBIAN_FRONTEND=noninteractive
ARG DAY=20261230T120000Z
RUN printf 'Acquire::Retries "5";\nAcquire::http::Timeout "60";\nAcquire::https::Timeout "60";\nAPT::Update::Error-Mode "any";\n' > /etc/apt/apt.conf.d/80robust \
 && apt-get update && apt-get install -y --no-install-recommends ca-certificates
RUN packages="curl wget git rsync file patch unzip xz-utils pkg-config make cmake ninja-build nasm bison flex \
    gcc g++ clang-18 lld-18 llvm-18 llvm-18-dev libclang-rt-18-dev clang-21 lld-21 llvm-21 llvm-21-dev libclang-rt-21-dev \
    libclang-21-dev libclang-cpp21-dev libclc-21 libclc-21-dev libllvmspirvlib-21-dev spirv-tools spirv-tools-dev \
    glslang-tools libzstd-dev zlib1g-dev libdrm2 libdrm-amdgpu1 libelf-dev libexpat1-dev libvulkan-dev \
    python3 python3-venv python3-pip python3-mako python3-yaml python3-packaging python3-ply \
    python3-capstone python3-unicorn python3-numpy python3-zstandard python3-lz4 python3-fonttools python3-pil \
    libarchive-tools bsdextrautils util-linux-extra"; mkdir -p /opt/pins && cd /opt/pins \
 && get(){ apt-get update "$@" && apt-get install "$@" -y --no-install-recommends $packages && apt-get download "$@" libdrm-dev=2.4.131-1; } \
 && { get --snapshot "$DAY" || { echo "the archive of $DAY cannot be reached: today's instead"; get; }; } \
 && python3 -m venv /opt/meson \
 && /opt/meson/bin/pip install --no-cache-dir --retries 10 meson==1.12.1 Mako==1.4.3 MarkupSafe==3.0.4 PyYAML==6.0.5 packaging==26.4 \
 && ln -s /opt/meson/bin/meson /usr/local/bin/meson && git config --system --add safe.directory '*' && rm -rf /var/lib/apt/lists/*
# GNU tar 1.35 calls openat2, which Rosetta does not know: bsdtar stands in for it, without the one option of dpkg-deb it lacks
RUN printf '#!/bin/bash\na=()\nfor x in "$@"; do [[ $x == --warning=* ]] || a+=("$x"); done\nexec /usr/bin/bsdtar "${a[@]}"\n' > /usr/local/bin/tar \
 && chmod +x /usr/local/bin/tar && dpkg-deb -x /opt/pins/libdrm-dev_2.4.131-1_amd64.deb /tmp/t && test -f /tmp/t/usr/include/libdrm/drm.h && rm -r /tmp/t \
 && printf 'abc\n' | rev | grep -qx cba && python3 -c "import capstone, unicorn, numpy, zstandard, lz4, PIL; from fontTools.pens.boundsPen import BoundsPen"
# the pictures with buttons in them (the ocarina's notes, the pause menu's controller): nx2/prompt_requirements.txt's versions. Without
# these the build goes on and those pictures keep the Switch's buttons. Last, so that the layers above stay as they are
RUN pip3 install --no-cache-dir --retries 10 --break-system-packages --no-deps --only-binary=:all: astc-encoder-py==0.1.12 archspec==0.2.7 texture2ddecoder==1.0.6 \
 && python3 -I -c "import astc_encoder, texture2ddecoder; astc_encoder.ASTCContext"
