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

import json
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


def relocate_backup_gpt(runner, data_dev=None):
    """Put the backup GPT header at the last sector of the root disk, when it is not there.

    An image laid out for a few GB and written to a bigger eMMC or card has its backup header
    in the middle of the disk (the kernel says "Alternate GPT header not at the end of the
    disk"). Only the header and the backup table move; no partition and no file system is
    touched. Idempotent: a disk whose header is at the end is not written. Never raises.

    The disk is found from the data partition first (it is the partition the grow is about, and
    its name is known), then from the root file system: on a kernel started with root=PARTUUID,
    findmnt can answer "/dev/root", which lsblk does not know.
    """
    try:
        disk = _disk_of(runner, data_dev) if data_dev else ""
        root_dev = ""
        if not disk:
            code, out = runner.run(["findmnt", "-nvo", "SOURCE", "/"], check=False)
            root_dev = out.strip()
            disk = _disk_of(runner, root_dev) if root_dev else ""
        if not disk:
            log("backup GPT header not checked: cannot tell the root disk (root %s, data %s)" % (root_dev or "?", data_dev or "?"))
            return False
        diskdev = "/dev/" + disk
        code, out = runner.run(["blockdev", "--getsz", diskdev], check=False)
        total = int(out.strip() or 0) if code == 0 else 0
        code, out = runner.run(["sfdisk", "-J", diskdev], check=False)
        table = json.loads(out)["partitiontable"] if code == 0 else {}
        if table.get("label") != "gpt" or not total or "lastlba" not in table:
            return False
        if int(table["lastlba"]) >= total - 34:
            return False  # the header is already at the end
        log("backup GPT header of %s is not at the end of the disk (last usable sector %s of %d); moving it" % (diskdev, table["lastlba"], total))
        code, _ = runner.run(["sgdisk", "-e", diskdev], check=False)
        if code != 0:
            code, _ = runner.run(["sfdisk", "--relocate", "gpt-bak-std", diskdev], check=False)
        if code != 0:
            log("backup GPT header not moved: both sgdisk -e and sfdisk --relocate failed")
            return False
        runner.run(["partx", "-u", diskdev], check=False)
        log("backup GPT header moved to the end of %s" % diskdev)
        return True
    except (ValueError, KeyError, OSError, RuntimeError) as e:
        log("backup GPT header not moved: %s" % e)
        return False


def setup(runner=None, box=None):
    runner = runner or Runner()
    box = box or load_box()
    d = box["data"]
    if d.get("grow_to_end"):
        # Before anything reads the table: the grow below then sees the whole disk.
        relocate_backup_gpt(runner, os.path.realpath(path_of("/dev/disk/by-partlabel/" + d["partlabel"])))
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
    if d.get("grow_to_end"):
        try:
            grow_to_end(runner, dev, d)
        except (DataError, RuntimeError, ValueError, OSError) as e:
            # A failed grow must not stop the mount below (the file system is still good).
            log("not growing the data partition: %s" % e)
    if dev not in _mounted_sources():
        runner.run(["systemctl", "start", _mount_unit(runner, mp)], check=False)
    runner.run(["chown", "%s:%s" % (LOGIN_USER, LOGIN_USER), path_of(mp)], check=False)
    return 0


GROW_MIN_FREE_SECTORS = 64 * 2048  # 64 MiB: below this there is nothing worth growing


def grow_to_end(runner, dev, d):
    """Grow the data partition (and its ext4) to the end of the disk, when it is the last one.

    For boxes whose image is smaller than their storage (the Raspberry Pi
    flavour: a whole-disk image of a few GB written to a 32 GB eMMC or an SD
    card). Done only when: the partition is on the same disk as the root file
    system, it is not the root file system, it is the last partition, it already holds
    Nightbase's data file system, and there is free space behind it.
    """
    # Growing is safe while mounted (the kernel resizes a busy partition, as for a root file
    # system); the checks are about which disk and which partition it is.
    _check_same_disk_not_root(runner, dev, "growing")
    disk = _disk_of(runner, dev)
    code, out = runner.run(["lsblk", "-bnro", "NAME,TYPE,START,SIZE", "/dev/" + disk], check=False)
    parts = []
    for line in out.splitlines():
        f = line.split()
        if len(f) == 4 and f[1] == "part":
            parts.append((f[0], int(f[2]), int(f[3]) // 512))
    me = [p for p in parts if os.path.realpath(path_of("/dev/" + p[0])) == dev or "/dev/" + p[0] == dev]
    if not me:
        raise DataError("cannot find the partition among the disk's partitions")
    if me[0][1] != max(p[1] for p in parts):
        raise DataError("it is not the last partition on the disk")
    code, out = runner.run(["blockdev", "--getsz", "/dev/" + disk], check=False)
    total = int(out.strip() or 0) if code == 0 else 0
    free = total - (me[0][1] + me[0][2]) - 34  # the backup GPT takes the last 33 sectors
    if free < GROW_MIN_FREE_SECTORS:
        return False
    number = _partition_number(runner, dev)
    if not number:
        raise DataError("cannot tell the partition number")
    diskdev = "/dev/" + disk
    log("growing %s to the end of %s (%d MiB free behind it)" % (d["partlabel"], diskdev, free // 2048))
    runner.run(["sgdisk", "-e", diskdev])                               # backup GPT to the real end
    runner.run(["sfdisk", "--no-reread", "-N", str(number), diskdev], input=", +\n")
    runner.run(["partx", "-u", "--nr", str(number), diskdev], check=False)
    if dev not in _mounted_sources():
        runner.run(["e2fsck", "-fp", dev], check=False)
    runner.run(["resize2fs", dev])  # online when mounted
    return True


def _partition_number(runner, dev):
    name = os.path.basename(dev)
    try:
        with open(path_of("/sys/class/block/%s/partition" % name)) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def _mount_unit(runner, mountpoint):
    code, out = runner.run(["systemd-escape", "--path", "--suffix=mount", mountpoint], check=False)
    return out.strip() if code == 0 and out.strip() else "srv-data.mount"


def _check_safe_to_format(runner, dev):
    if dev in _mounted_sources():
        raise DataError("%s is mounted; not formatting it" % dev)
    _check_same_disk_not_root(runner, dev, "formatting")


def _check_same_disk_not_root(runner, dev, what):
    code, out = runner.run(["findmnt", "-nvo", "SOURCE", "/"], check=False)
    root_dev = out.strip()
    if not root_dev:
        raise DataError("cannot tell which disk the root file system is on; not %s" % what)
    if os.path.realpath(root_dev) == dev:
        raise DataError("%s is the root file system; not %s it" % (dev, what))
    disk, root_disk = _disk_of(runner, dev), _disk_of(runner, root_dev)
    if not disk or disk != root_disk:
        raise DataError("%s is not on the same disk as the root file system (%s vs %s); not %s" % (dev, disk or "?", root_disk or "?", what))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["setup"]:
        try:
            return setup()
        except (DataError, RuntimeError, ValueError, OSError) as e:
            # Fail soft: the box boots and has its network without /srv/data (fstab says nofail).
            log("data partition not set up: %s" % e)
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
