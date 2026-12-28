#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail if a ZWO or Broadcom file is in the repository or in a built image.

Nightbase never carries a file from ZWO's system (kernel, modules, U-Boot,
loader, the ASIAIR software, ZWO's SDK libraries) and never carries Broadcom
firmware. The box gets its Wi-Fi and Bluetooth firmware from the user's own
backup at first boot (docs/seed-format.md).

The check is by path: the names those files have on ZWO's system, the names
the kernel looks for, and the folders firmware lives in. It cannot recognise
a renamed copy; review is still needed.

Usage:
  check-forbidden.py --tree DIR      a source tree (the .git folder is skipped)
  check-forbidden.py --tar FILE      a root file system tarball
  check-forbidden.py --dir DIR       an unpacked root file system
  --allow-list FILE                  exact paths (one per line) owned by a distribution
                                     package that may be redistributed; lifts the
                                     Broadcom rules for those paths only
  A whole-disk image is checked as its root tarball (the build extracts it).
Exit status 0 when clean, 1 when a forbidden file was found, 2 on misuse.
"""

import argparse
import fnmatch
import os
import sys
import tarfile

# Basenames (matched case-insensitively, shell-style).
FORBIDDEN_NAMES = [
    # Broadcom/Cypress Wi-Fi and Bluetooth firmware, under ZWO's and the kernel's names.
    "fw_bcm*",
    "nvram_ap*",
    "*.hcd",
    "brcmfmac*.bin",
    "brcmfmac*.txt",
    "brcmfmac*.clm_blob",
    "brcmfmac*.blob",
    "cyfmac*",
    "clm_bcm*",
    "config_bcm*",
    # ZWO's kernel modules and vendor drivers.
    "bcmdhd*",
    # Renesas uPD72020x USB 3 firmware: from the user's own backup (the seed) or a distribution package, never a copy taken from somewhere else.
    "renesas_usb_fw*",
    "upd720*",
    "pwm_gpio.ko*",
    "pwm_gpio_compat*",
    # Rockchip loader blobs and boot images taken from a unit.
    "rk356x_spl_loader*",
    "*miniloader*",
    "uboot.img",
    "misc.img",
    "recovery.img",
    # ZWO software and SDK libraries.
    "*zwo*",
    "libasicamera*",
    "libasi*.so*",
    "libeaf*",
    "libefw*",
    "libcaa*",
    "*asiair*",
]

# Folders whose content is forbidden whatever the file names (prefix match on
# the path relative to the root, '/'-separated, case-insensitive).
FORBIDDEN_DIRS = [
    "lib/firmware/brcm/",
    "usr/lib/firmware/brcm/",
    "lib/firmware/cypress/",
    "usr/lib/firmware/cypress/",
    "vendor/",
    "system/vendor/",
]

# Our own files whose names mention the box. Only the '*asiair*' rule is
# lifted for these prefixes; every other rule still applies.
ASIAIR_NAME_ALLOWED = [
    "flavours/rockchip/boxes/asiair-plus-rk3568/",
    "flavours/rpi/boxes/asiair-plus-cm4/",
    "docs/box-asiair-plus-",
]

# A path component with one of these prefixes is also ours: the dpkg records of
# our box packages (var/lib/dpkg/info/nightbase-box-asiair-plus-cm4.list ...) and our
# overlay (boot/firmware/overlays/nightbase-asiair-plus.dtbo).
ASIAIR_COMPONENT_PREFIXES = ["nightbase-box-asiair-plus-", "nightbase-asiair-plus."]


def normalise(path):
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


# Paths that a distribution package owns and that may be redistributed (for
# example the Raspberry Pi flavour's Wi-Fi and Bluetooth firmware from Debian's
# firmware-brcm80211 and bluez-firmware, which Raspberry Pi OS ships). Exact
# paths only, read from a file the build wrote from dpkg's own file lists
# (--allow-list). It lifts the Broadcom rules for those paths and nothing
# else: a ZWO name is refused whatever the list says.
ALLOWED_EXACT = set()
BROADCOM_RULES = {"fw_bcm*", "nvram_ap*", "*.hcd", "brcmfmac*.bin", "brcmfmac*.txt", "brcmfmac*.clm_blob",
                  "brcmfmac*.blob", "cyfmac*", "clm_bcm*", "config_bcm*", "bcmdhd*", "renesas_usb_fw*"}
BROADCOM_DIRS = ("lib/firmware/brcm/", "usr/lib/firmware/brcm/", "lib/firmware/cypress/", "usr/lib/firmware/cypress/")


def load_allow_list(path):
    with open(path) as f:
        for line in f:
            p = normalise(line.strip())
            if p:
                ALLOWED_EXACT.add(p.lower())


def why_forbidden(path):
    """Return a reason string if 'path' (relative, '/'-separated) is forbidden."""
    rel = normalise(path)
    low = rel.lower()
    exact_ok = low in ALLOWED_EXACT
    for d in FORBIDDEN_DIRS:
        if low.startswith(d) and low != d.rstrip("/"):
            if exact_ok and d in BROADCOM_DIRS:
                continue
            return "inside %s" % d
    parts = [c for c in low.split("/") if c]
    for comp in parts:
        for pat in FORBIDDEN_NAMES:
            if fnmatch.fnmatchcase(comp, pat):
                if exact_ok and pat in BROADCOM_RULES:
                    continue
                if pat == "*asiair*" and (
                    any((low + "/").startswith(a.lower()) for a in ASIAIR_NAME_ALLOWED)
                    or any(comp.startswith(p) for p in ASIAIR_COMPONENT_PREFIXES)
                ):
                    continue
                return "name matches %s" % pat
    return None


def walk_dir(root, skip_git):
    for dirpath, dirnames, filenames in os.walk(root):
        if skip_git and ".git" in dirnames:
            dirnames.remove(".git")
        dirnames.sort()
        for name in sorted(filenames) + [d for d in dirnames]:
            full = os.path.join(dirpath, name)
            yield os.path.relpath(full, root)


def walk_tar(path):
    with tarfile.open(path) as tf:
        for m in tf:
            yield m.name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--tree")
    g.add_argument("--tar")
    g.add_argument("--dir")
    ap.add_argument("--allow-list", help="file of exact paths a distribution package owns and may redistribute (Broadcom rules only)")
    args = ap.parse_args(argv)

    if args.allow_list:
        load_allow_list(args.allow_list)
    if args.tree:
        paths = walk_dir(args.tree, skip_git=True)
        what = "source tree " + args.tree
    elif args.dir:
        paths = walk_dir(args.dir, skip_git=False)
        what = "root file system " + args.dir
    else:
        paths = walk_tar(args.tar)
        what = "tarball " + args.tar

    bad = []
    count = 0
    for p in paths:
        count += 1
        reason = why_forbidden(p)
        if reason:
            bad.append((normalise(p), reason))

    if bad:
        print("FORBIDDEN files in %s (no ZWO or Broadcom files, ever):" % what, file=sys.stderr)
        for p, reason in bad:
            print("  %s  (%s)" % (p, reason), file=sys.stderr)
        return 1
    print("forbidden-files check: %d paths in %s, none forbidden" % (count, what))
    return 0


if __name__ == "__main__":
    sys.exit(main())
