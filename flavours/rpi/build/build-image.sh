#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Build a Raspberry Pi flavour box's whole-disk image in a container, on an arm64 machine.
#
#   flavours/rpi/build/build-image.sh BOX OUTDIR
#
# BOX is a folder under flavours/rpi/boxes (asiair-plus-cm4, raspberry-pi).
# Needs Docker (or a compatible engine) on arm64: GitHub's ubuntu-24.04-arm
# runners, or a Mac with Apple silicon through Colima. Nothing is bind-mounted
# (Colima may not share the folder): the source goes in and the results come
# out with 'docker cp'. Downloads (the base image) are cached in a Docker volume
# (NIGHTBASE_CACHE_VOLUME, default nightbase-cache) or, if NIGHTBASE_CACHE_DIR
# is set, in that host folder.
#
# The container is privileged: it mounts the base image's partitions (loop) to
# change them. Nothing touches a real disk.
#
# Output in OUTDIR: nightbase-rpi-BOX-VERSION.img.zst (the whole disk), manifest.json
# (the image bundle manifest), rootfs.tar.zst, packages.tsv, build-info.json, SHA256SUMS.
# Nothing is published anywhere.
set -euo pipefail

if [ $# -ne 2 ]; then
    echo "usage: $0 BOX OUTDIR" >&2
    exit 2
fi
BOX=$1
OUTDIR=$2
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
FLAVOUR=flavours/rpi
BOXDIR="$REPO/$FLAVOUR/boxes/$BOX"
[ -f "$BOXDIR/box.json" ] || { echo "no box $BOX ($BOXDIR/box.json missing)" >&2; exit 2; }

# shellcheck source=/dev/null
. "$REPO/$FLAVOUR/pins.env"

case "$(docker info --format '{{.Architecture}}' 2>/dev/null)" in
    aarch64|arm64) ;;
    *) echo "this build needs an arm64 Docker engine (no emulation)" >&2; exit 2 ;;
esac

COMMIT=${NIGHTBASE_COMMIT:-$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)}
sha256() { if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi; }
TAG="nightbase-rpi-builder:$( (printf '%s %s ' "$BUILDER_IMAGE" "$DEBIAN_SNAPSHOT"; cat "$REPO/$FLAVOUR/build/Dockerfile") | sha256 | cut -c1-16)"

echo "== builder image $TAG"
docker build -q -t "$TAG" \
    --build-arg BUILDER_IMAGE="$BUILDER_IMAGE" \
    --build-arg DEBIAN_SNAPSHOT="$DEBIAN_SNAPSHOT" \
    --build-arg DEBIAN_SUITE="$DEBIAN_SUITE" \
    -f "$REPO/$FLAVOUR/build/Dockerfile" "$REPO/$FLAVOUR/build" >/dev/null

if [ -n "${NIGHTBASE_CACHE_DIR:-}" ]; then
    mkdir -p "$NIGHTBASE_CACHE_DIR"
    CACHE_ARG="$(cd "$NIGHTBASE_CACHE_DIR" && pwd):/cache"
else
    CACHE_ARG="${NIGHTBASE_CACHE_VOLUME:-nightbase-cache}:/cache"
fi

CID=$(docker create --privileged \
    -v "$CACHE_ARG" \
    -e BOX="$BOX" -e FLAVOUR="$FLAVOUR" -e NIGHTBASE_COMMIT="$COMMIT" \
    "$TAG" /work/$FLAVOUR/build/in-container.sh)
cleanup() { docker rm -f "$CID" >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "== copying the source in"
# Only what the build reads; no .git, no earlier output.
# macOS's bsdtar would carry extended attributes that Docker cannot set.
TAR_FLAGS=""
case "$(tar --version 2>/dev/null)" in *bsdtar*) TAR_FLAGS="--no-xattrs --no-mac-metadata" ;; esac
# shellcheck disable=SC2086
(cd "$REPO" && COPYFILE_DISABLE=1 tar -c $TAR_FLAGS build packages "$FLAVOUR" schema VERSION LICENSE NOTICE.md) \
    | docker cp - "$CID:/work"

echo "== building $BOX (base $BASE_IMAGE_NAME)"
docker start -a "$CID"

mkdir -p "$OUTDIR"
docker cp "$CID:/out/." "$OUTDIR/"
echo "== done: $OUTDIR"
cat "$OUTDIR/SHA256SUMS"
