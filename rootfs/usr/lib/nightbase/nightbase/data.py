# SPDX-License-Identifier: MIT
"""The data partition: ext4, file system label 'data', mounted at /srv/data.

On the ASIAIR Plus it is the partition the stock system keeps its pictures on
(GPT name 'asiair'). Nightbase formats it **only** when the seed asked for it
(the installer asks the person first, after they have copied their pictures
off), only when it is on the same disk as the root file system, only when it
is not mounted, and never when it already holds Nightbase's data file system.

Usage:
  nightbase-data setup     first boot and every boot (root; nightbase-data.service)
  nightbase-data status
"""

import os
import sys

from nightbase.common import LOGIN_USER, Runner, load_box, log, path_of
from nightbase.seed import DATA_REQUEST


class DataError(Exception):
    pass


def _blkid(runner, dev, tag):
    code, out = runner.run(["blkid", "-o", "value", "-s", tag, dev], check=False)
    return out.strip() if code == 0 else ""


def _disk_of(runner, dev):
    code, out = runner.run(["lsblk", "-ndo", "PKNAME", dev], check=False)
    return out.strip() if code == 0 else ""


def _mounted_sources():
    try:
        with open(path_of("/proc/self/mounts")) as f:
            return {line.split()[0] for line in f if line.strip()}
    except OSError:
        return set()


def setup(runner=None, box=None):
    runner = runner or Runner()
    box = box or load_box()
    d = box["data"]
    link = path_of("/dev/disk/by-partlabel/" + d["partlabel"])
    request = path_of(DATA_REQUEST)
    if not os.path.exists(link):
        log("no partition named %s on this box; no data partition" % d["partlabel"])
        return 0
    dev = os.path.realpath(link)
    already = _blkid(runner, dev, "TYPE") == d["filesystem"] and _blkid(runner, dev, "LABEL") == d["fs_label"]

    if os.path.exists(request) and not already:
        try:
            _check_safe_to_format(runner, dev)
        except DataError:
            # A refused request is dropped: it must never fire later, under other conditions.
            os.unlink(request)
            raise
        log("formatting %s (%s) as %s, label %s, as the seed asked" % (d["partlabel"], dev, d["filesystem"], d["fs_label"]))
        runner.run(["mkfs.ext4", "-F", "-q", "-L", d["fs_label"], "-m", "0", dev])
        already = True
    if os.path.exists(request):
        os.unlink(request)

    if not already:
        log("partition %s is not a Nightbase data partition and no format was asked for; left as it is" % d["partlabel"])
        return 0
    mp = d["mountpoint"]
    if dev not in _mounted_sources():
        runner.run(["systemctl", "start", _mount_unit(runner, mp)], check=False)
    runner.run(["chown", "%s:%s" % (LOGIN_USER, LOGIN_USER), path_of(mp)], check=False)
    return 0


def _mount_unit(runner, mountpoint):
    code, out = runner.run(["systemd-escape", "--path", "--suffix=mount", mountpoint], check=False)
    return out.strip() if code == 0 and out.strip() else "srv-data.mount"


def _check_safe_to_format(runner, dev):
    if dev in _mounted_sources():
        raise DataError("%s is mounted; not formatting it" % dev)
    code, out = runner.run(["findmnt", "-nvo", "SOURCE", "/"], check=False)
    root_dev = out.strip()
    if not root_dev:
        raise DataError("cannot tell which disk the root file system is on; not formatting")
    if os.path.realpath(root_dev) == dev:
        raise DataError("%s is the root file system; not formatting it" % dev)
    disk, root_disk = _disk_of(runner, dev), _disk_of(runner, root_dev)
    if not disk or disk != root_disk:
        raise DataError("%s is not on the same disk as the root file system (%s vs %s); not formatting" % (dev, disk or "?", root_disk or "?"))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["setup"]:
        try:
            return setup()
        except DataError as e:
            log(str(e))
            return 1
    if argv == ["status"]:
        box = load_box()
        d = box["data"]
        print("data partition: GPT name %s, label %s, %s at %s" % (d["partlabel"], d["fs_label"], d["filesystem"], d["mountpoint"]))
        print("mounted" if os.path.ismount(path_of(d["mountpoint"])) else "not mounted")
        return 0
    print(__doc__.strip())
    return 0 if argv in ([], ["-h"], ["--help"]) else 2


if __name__ == "__main__":
    sys.exit(main())
