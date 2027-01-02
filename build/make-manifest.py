#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Write an image bundle's manifest.json (design section 15.4) to stdout.

  make-manifest.py --box BOX.json --version V --commit C --flavour rpi --dir OUTDIR
                   --disk-image NAME.img --layout LAYOUT.json --pins PINS.env
                   --uncompressed-sums FILE

OUTDIR holds NAME.img.zst and rootfs.tar.zst (their sizes and SHA-256 are read from
there). FILE has `sha256sum` lines for the uncompressed NAME.img and rootfs.tar.
The manifest says what is written where; an installer (SkyCtl Imager) checks the
box id, the checksums and the partition allow-list before writing anything.
There is no signature yet ("signature": null).
"""

import argparse
import hashlib
import json
import os
import sys


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_env(path):
    out = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k] = v.strip('"')
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--box", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--flavour", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--disk-image", required=True)
    ap.add_argument("--layout", required=True)
    ap.add_argument("--pins", required=True)
    ap.add_argument("--uncompressed-sums", required=True)
    a = ap.parse_args(argv)

    with open(a.box) as f:
        box = json.load(f)
    with open(a.layout) as f:
        layout = json.load(f)
    pins = read_env(a.pins)
    unc = {}
    with open(a.uncompressed_sums) as f:
        for line in f:
            digest, name = line.split()
            unc[name] = digest

    img_zst = os.path.join(a.dir, a.disk_image + ".zst")
    tar_zst = os.path.join(a.dir, "rootfs.tar.zst")
    seed = next(p for p in layout["partitions"] if p["role"] == "seed")
    m = {
        "manifest_version": 1,
        "bundle": {
            "name": "nightbase",
            "layer": "base",
            "flavour": a.flavour,
            "box": box["id"],
            "release_name": "nightbase-%s-%s-%s" % (a.flavour, box["id"], a.version),
            "version": a.version,
            "commit": a.commit,
            "verified_on_hardware": False,
            "own_kernel": False,
        },
        "box": {
            "id": box["id"],
            "name": box["name"],
            "min_storage_gb": box["image"]["min_storage_gb"],
            "install": box.get("install", {}),
        },
        "base": {
            "name": "Raspberry Pi OS Lite arm64 (Debian 13 trixie)",
            "image": pins["BASE_IMAGE_NAME"],
            "url": pins["BASE_IMAGE_URL"],
            "sha256": pins["BASE_IMAGE_SHA256"],
        },
        "write": {
            "kind": "disk-image",
            "file": a.disk_image + ".zst",
            "compression": "zstd",
            "size": os.path.getsize(img_zst),
            "sha256": sha256_file(img_zst),
            "uncompressed_size": layout["disk_size_bytes"],
            "uncompressed_sha256": unc[a.disk_image],
            "partition_table": layout["partition_table"],
            "partitions": layout["partitions"],
            "note": "Written to the start of the whole disk; the last partition grows to the end of the disk at first boot.",
        },
        "seed": {
            "partition": seed["name"],
            "offset_bytes": seed["offset_bytes"],
            "size_bytes": seed["size_bytes"],
            "format": "docs/seed-format.md",
            # What this image's seed reader understands beyond the first format, so SkyCtl Imager sends only what it can read
            # (an image without "wifi_country" refuses a seed with a top-level `wifi` key; one without "wifi_networks" refuses wifi.networks).
            "features": ["wifi_country", "wifi_networks"],
            "firmware_from_backup": [f["seed_name"] for f in box.get("firmware", [])],
        },
        "files": [
            {
                "role": "rootfs-tarball",
                "file": "rootfs.tar.zst",
                "size": os.path.getsize(tar_zst),
                "sha256": sha256_file(tar_zst),
                "uncompressed_sha256": unc["rootfs.tar"],
                "note": "The root partition only, for layers to build on.",
            }
        ],
        "licences": "Debian packages and Raspberry Pi's kernel and firmware keep their own licences (/usr/share/doc/*/copyright); Nightbase's build code and tools are MIT; device-tree overlays are GPL-2.0.",
        "sources": [
            "https://github.com/skyctl-space/nightbase",
            "https://www.raspberrypi.com/software/operating-systems/",
            "https://github.com/raspberrypi/linux",
            "https://deb.debian.org/debian/",
        ],
        "signature": None,
    }
    json.dump(m, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
