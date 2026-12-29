#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Runs inside the builder container (build-rootfs.sh starts it).
# /work holds the source, /cache the downloads, /out receives the results.
set -euo pipefail

: "${BOX:?}"
W=/work
OUT=/out
FLAVOUR=${FLAVOUR:-flavours/rockchip}
BOXDIR="$W/$FLAVOUR/boxes/$BOX"
FB="$W/$FLAVOUR/build"
# shellcheck source=/dev/null
. "$BOXDIR/pins.env"
export SOURCE_DATE_EPOCH BOX FLAVOUR BOXDIR NIGHTBASE_COMMIT DEBIAN_SNAPSHOT DEBIAN_SUITE KERNEL_VERSION KERNEL_DEB_URL KERNEL_DEB_SHA256
export LC_ALL=C.UTF-8 TZ=UTC

mkdir -p /cache/apt /cache/kernel "$OUT"
rm -rf "${OUT:?}"/*

# -- the kernel package, checked by SHA-256 ------------------------------------
KDEB="/cache/kernel/$(basename "$KERNEL_DEB_URL")"
if [ ! -f "$KDEB" ] || ! echo "$KERNEL_DEB_SHA256  $KDEB" | sha256sum -c --quiet - 2>/dev/null; then
    echo "== downloading the kernel package"
    curl -fsSL --retry 5 -o "$KDEB.part" "$KERNEL_DEB_URL"
    mv "$KDEB.part" "$KDEB"
fi
echo "$KERNEL_DEB_SHA256  $KDEB" | sha256sum -c --quiet - || { echo "kernel package checksum mismatch" >&2; exit 1; }
export KERNEL_DEB="$KDEB"

# -- Nightbase's own packages (shared by every flavour), built here
export NB_DEBS=/debs
rm -rf "$NB_DEBS"; mkdir -p "$NB_DEBS"
python3 "$W/build/make-nightbase-debs.py" "$BOXDIR" "$NB_DEBS"

# -- package list ---------------------------------------------------------------
PKGS=$(cat "$FB/packages-base.txt" "$BOXDIR/packages.txt" | sed 's/#.*//' | tr -s ' \t\n' '\n' | grep -v '^$' | sort -u | paste -sd, -)

SNAP=http://snapshot.debian.org/archive
MIRRORS="deb [check-valid-until=no] $SNAP/debian/$DEBIAN_SNAPSHOT $DEBIAN_SUITE main
deb [check-valid-until=no] $SNAP/debian/$DEBIAN_SNAPSHOT $DEBIAN_SUITE-updates main
deb [check-valid-until=no] $SNAP/debian-security/$DEBIAN_SNAPSHOT $DEBIAN_SUITE-security main"

echo "== mmdebstrap ($DEBIAN_SUITE at $DEBIAN_SNAPSHOT)"
mmdebstrap \
    --mode=root \
    --architectures=arm64 \
    --variant=minbase \
    --include="$PKGS" \
    --aptopt='Acquire::Check-Valid-Until "false"' \
    --aptopt='Acquire::Retries "5"' \
    --aptopt='APT::Install-Recommends "false"' \
    --dpkgopt='path-exclude=/usr/share/doc/*' \
    --dpkgopt='path-include=/usr/share/doc/*/copyright' \
    --dpkgopt='path-exclude=/usr/share/man/*' \
    --dpkgopt='path-exclude=/usr/share/locale/*' \
    --dpkgopt='path-include=/usr/share/locale/locale.alias' \
    --skip=download/empty \
    --setup-hook='mkdir -p "$1/var/cache/apt/archives" && cp -a /cache/apt/. "$1/var/cache/apt/archives/" 2>/dev/null; chown 0:0 "$1/var/cache/apt/archives"; chmod 755 "$1/var/cache/apt/archives" || true' \
    --essential-hook='cp -an "$1"/var/cache/apt/archives/*.deb /cache/apt/ 2>/dev/null || true' \
    --customize-hook='cp -an "$1"/var/cache/apt/archives/*.deb /cache/apt/ 2>/dev/null || true' \
    --customize-hook="$FB/customize.sh \"\$1\"" \
    "$DEBIAN_SUITE" "$OUT/rootfs.tar" - <<EOF
$MIRRORS
EOF

echo "== forbidden-files check on the root file system"
python3 "$W/build/check-forbidden.py" --tar "$OUT/rootfs.tar"
python3 "$W/build/check-owners.py" --tar "$OUT/rootfs.tar"

echo "== ext4 image for the root partition"
python3 "$W/build/make-ext4.py" "$OUT/rootfs.tar" "$OUT/rootfs.ext4"

echo "== checksums (uncompressed, for comparing two builds)"
(cd "$OUT" && sha256sum rootfs.tar rootfs.ext4 > SHA256SUMS.uncompressed)

echo "== compressing"
zstd -q -T0 -15 --rm "$OUT/rootfs.tar" -o "$OUT/rootfs.tar.zst"
zstd -q -T0 -15 --rm "$OUT/rootfs.ext4" -o "$OUT/rootfs.ext4.zst"
(cd "$OUT" && sha256sum rootfs.tar.zst rootfs.ext4.zst packages.tsv build-info.json > SHA256SUMS && cat SHA256SUMS.uncompressed >> SHA256SUMS && rm SHA256SUMS.uncompressed)
