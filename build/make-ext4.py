#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the root partition's ext4 image from the root tarball, reproducibly.

The image is just big enough (content plus a margin); the box grows the file
system to the whole partition at first boot (x-systemd.growfs in fstab).
The UUID and hash seed are derived from SOURCE_DATE_EPOCH and the box, and
mke2fs's clock is fixed, so the same tarball gives the same image.

Usage: make-ext4.py ROOTFS.tar OUT.ext4
"""

import os
import subprocess
import sys
import tarfile
import uuid

MARGIN = 1.25
EXTRA = 256 * 1024 * 1024
LABEL = "nightbase-root"


def main():
    tar_path, out = sys.argv[1], sys.argv[2]
    total = 0
    inodes = 0
    with tarfile.open(tar_path) as tf:
        for m in tf:
            inodes += 1
            total += (m.size + 4095) // 4096 * 4096 if m.isfile() else 4096
    size_mib = int((total * MARGIN + EXTRA) // (1024 * 1024)) + 1
    epoch = os.environ["SOURCE_DATE_EPOCH"]
    fs_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, "nightbase:%s:%s" % (os.environ.get("BOX", ""), epoch)))
    env = dict(os.environ, E2FSPROGS_FAKE_TIME=epoch)
    if os.path.exists(out):
        os.unlink(out)
    cmd = [
        "mke2fs", "-q", "-F", "-t", "ext4",
        "-L", LABEL,
        "-U", fs_uuid,
        "-E", "hash_seed=%s,root_owner=0:0,lazy_itable_init=0,nodiscard" % fs_uuid,
        "-N", str(int(inodes * 1.5) + 16384),
        "-d", tar_path,
        out, "%dM" % size_mib,
    ]
    subprocess.run(cmd, check=True, env=env)
    subprocess.run(["e2fsck", "-fn", out], check=True, env=env, stdout=subprocess.DEVNULL)
    print("ext4 image: %s, %d MiB, %d entries, UUID %s" % (out, size_mib, inodes, fs_uuid))


if __name__ == "__main__":
    main()
