# SPDX-License-Identifier: MIT
# The container the Raspberry Pi flavour's image is built in. Its own packages come
# from the same pinned Debian snapshot as the rockchip builder.
ARG BUILDER_IMAGE
FROM ${BUILDER_IMAGE}
ARG DEBIAN_SNAPSHOT
ARG DEBIAN_SUITE
RUN rm -f /etc/apt/sources.list.d/debian.sources \
 && printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s %s main\n' \
        "${DEBIAN_SNAPSHOT}" "${DEBIAN_SUITE}" > /etc/apt/sources.list \
 && apt-get -o Acquire::Retries=5 update \
 && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        e2fsprogs dosfstools fdisk gdisk xz-utils zstd python3 ca-certificates curl \
        device-tree-compiler mount kmod tar \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /work /out /cache
