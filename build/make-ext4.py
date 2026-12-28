#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the root partition's ext4 image from the root tarball, reproducibly.

The image is just big enough (content plus a margin); the box grows the file
system to the whole partition at first boot (x-systemd.growfs in fstab).
The UUID and hash seed are derived from SOURCE_DATE_EPOCH and the box, and
mke2fs's clock is fixed, so the same tarball gives the same image.

Usage: make-ext4.py ROOTFS.tar|ROOTDIR OUT.ext4 [--size-mib N] [--label NAME]

With --size-mib the image is exactly that size (the file system fills a fixed partition,
as on the Raspberry Pi flavour); without it, just big enough for the content.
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
    args = sys.argv[1:]
    fixed_mib = None
    label = LABEL
    for flag in ("--size-mib", "--label"):
        if flag in args:
            i = args.index(flag)
            value = args[i + 1]
            del args[i:i + 2]
            if flag == "--size-mib":
                fixed_mib = int(value)
            else:
                label = value
    tar_path, out = args[0], args[1]
    total = 0
    inodes = 0
    if os.path.isdir(tar_path):
        # A folder: keeps extended attributes (file capabilities), which a tarball may not.
        for dirpath, dirnames, filenames in os.walk(tar_path):
            for name in dirnames + filenames:
                inodes += 1
                st = os.lstat(os.path.join(dirpath, name))
                total += (st.st_size + 4095) // 4096 * 4096 if os.path.isfile(os.path.join(dirpath, name)) and not os.path.islink(os.path.join(dirpath, name)) else 4096
    else:
        with tarfile.open(tar_path) as tf:
            for m in tf:
                inodes += 1
                total += (m.size + 4095) // 4096 * 4096 if m.isfile() else 4096
    size_mib = int((total * MARGIN + EXTRA) // (1024 * 1024)) + 1
    if fixed_mib:
        if fixed_mib * 1024 * 1024 < total + 64 * 1024 * 1024:
            raise SystemExit("content (%d MiB) does not fit %d MiB" % (total // (1024 * 1024), fixed_mib))
        size_mib = fixed_mib
    epoch = os.environ["SOURCE_DATE_EPOCH"]
    fs_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, "nightbase:%s:%s:%s" % (os.environ.get("BOX", ""), epoch, label)))
    env = dict(os.environ, E2FSPROGS_FAKE_TIME=epoch)
    if os.path.exists(out):
        os.unlink(out)
    cmd = [
        "mke2fs", "-q", "-F", "-t", "ext4",
        "-L", label,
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
