# SPDX-License-Identifier: MIT
"""Removable drives: mount a card or a stick when it is plugged in, under /media/<user>/<label>.

A partition (or a whole disk that holds a file system) that appears is mounted with
`systemd-mount`, by `nightbase-media@<name>.service`, which udev starts
(`90-nightbase-media.rules`). The mount point is `/media/astro/<label>`, the place a
desktop would use for the login user, so a program that lists drives finds it the
way it finds a desktop's. When the device goes away, `nightbase-media-remove@<name>.service`
detaches what is left of the mount and removes the empty folder.

What it never does:
  - format, check or repair anything (no fsck; a drive that is not clean is mounted
    read-only so the person can copy the files off);
  - touch a disk that holds the root file system (so the internal eMMC, with the data
    partition on it, and the SD card a Raspberry Pi boots from are never offered), or a
    file system that is already mounted;
  - mount what is not a plain file system: swap, RAID, LVM, LUKS, a partition table;
  - mount a file system type outside the list below.

Usage:
  nightbase-media add NAME      NAME is the kernel name: sda1, mmcblk1p1
  nightbase-media remove NAME
  nightbase-media status
"""

import contextlib
import fcntl
import grp
import os
import pwd
import re
import sys

from nightbase.common import LOGIN_USER, Runner, log, path_of

MEDIA_DIR = "/media"
GROUP = "plugdev"          # members may write FAT and exFAT drives (the login user, a service account)
UMASK = "0002"             # owner and group read/write: FAT has no owners of its own
LOCK = "/run/nightbase/media.lock"

# udev's ID_FS_TYPE -> (mount type, extra options)
FS_TYPES = {
    "vfat": ("vfat", ["flush", "iocharset=utf8", "shortname=mixed"]),
    "exfat": ("exfat", ["iocharset=utf8"]),
    "ntfs": ("ntfs3", ["windows_names"]),
    "ext2": ("ext2", []),
    "ext3": ("ext3", []),
    "ext4": ("ext4", []),
}
OWNED_BY_MOUNT = {"vfat", "exfat", "ntfs"}  # file systems with no owners: the mount gives one
COMMON_OPTIONS = ["nosuid", "nodev", "noatime"]

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]*$")


class MediaError(Exception):
    pass


def clean_label(label, fallback):
    """A label as a folder name: no slash, no control character, no leading dot, 40 characters at most."""
    name = re.sub(r"[^\w .+()-]", "_", label or "", flags=re.UNICODE).strip(" .")
    name = re.sub(r"_{2,}", "_", name)[:40].strip(" .")
    return name or fallback


def properties(runner, dev):
    code, out = runner.run(["udevadm", "info", "-q", "property", "-n", dev], check=False)
    if code != 0:
        raise MediaError("udevadm cannot describe %s" % dev)
    props = {}
    for line in out.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            props[k] = v
    return props


def _disk_of(runner, dev):
    code, out = runner.run(["lsblk", "-ndo", "PKNAME", dev], check=False)
    name = out.strip().splitlines()[0].strip() if code == 0 and out.strip() else ""
    return name or os.path.basename(dev)  # a whole disk is its own disk


def root_disk(runner):
    """The disk the root file system is on, or '' when it cannot be told (then nothing is mounted)."""
    code, out = runner.run(["findmnt", "-nvo", "SOURCE", "/"], check=False)
    src = out.strip().splitlines()[0].strip() if code == 0 and out.strip() else ""
    if not src.startswith("/dev/") or src == "/dev/root":
        return ""
    return _disk_of(runner, src)


def mounts():
    """[(source, mount point)] from /proc/self/mounts (octal escapes decoded)."""
    out = []
    try:
        with open(path_of("/proc/self/mounts")) as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    out.append((parts[0], re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[1])))
    except OSError:
        pass
    return out


def choose_mountpoint(base, taken):
    """/media/<user>/<name>, or <name>1, <name>2 ... when that is a mount or a folder with something in it."""
    for n in range(0, 100):
        cand = base if n == 0 else "%s%d" % (base, n)
        if cand in taken:
            continue
        real = path_of(cand)
        if os.path.isdir(real) and os.listdir(real):
            continue
        if os.path.exists(real) and not os.path.isdir(real):
            continue
        return cand
    raise MediaError("no free mount point for %s" % base)


@contextlib.contextmanager
def _locked():
    os.makedirs(os.path.dirname(path_of(LOCK)), exist_ok=True)
    with open(path_of(LOCK), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def ids():
    """(uid, gid) of the login user and of the group that may write FAT drives; None when missing."""
    try:
        uid = pwd.getpwnam(LOGIN_USER).pw_uid
    except KeyError:
        uid = None
    try:
        gid = grp.getgrnam(GROUP).gr_gid
    except KeyError:
        gid = None
    return uid, gid


def options_for(fs, uid, gid, read_only=False):
    mount_type, extra = FS_TYPES[fs]
    opts = list(COMMON_OPTIONS) + extra
    if fs in OWNED_BY_MOUNT:
        if uid is not None:
            opts.append("uid=%d" % uid)
        if gid is not None:
            opts.append("gid=%d" % gid)
        opts.append("umask=" + UMASK)
    opts.append("ro" if read_only else "rw")
    return mount_type, ",".join(opts)


def add(name, runner=None, user_ids=None):
    """Mount /dev/<name> when it is a plain file system on a disk that is not the box's own. Returns the mount point or None."""
    runner = runner or Runner()
    if not NAME_RE.match(name):
        raise MediaError("not a device name: %r" % name)
    dev = "/dev/" + name
    if not os.path.exists(path_of(dev)):
        raise MediaError("%s does not exist" % dev)
    props = properties(runner, dev)
    if props.get("NIGHTBASE_MEDIA_IGNORE") == "1" or props.get("UDISKS_IGNORE") == "1":
        log("%s: left alone (ignored by a udev property)" % dev)
        return None
    if props.get("ID_FS_USAGE") != "filesystem":
        log("%s: no plain file system (%s); left alone" % (dev, props.get("ID_FS_USAGE") or "none"))
        return None
    fs = props.get("ID_FS_TYPE", "")
    if fs not in FS_TYPES:
        log("%s: file system type %r is not one that is mounted automatically; left alone" % (dev, fs))
        return None
    rd = root_disk(runner)
    if not rd:
        log("%s: cannot tell which disk holds the root file system; nothing is mounted" % dev)
        return None
    if _disk_of(runner, dev) == rd:
        log("%s: on the disk of the root file system; left alone" % dev)
        return None
    uid, gid = user_ids if user_ids is not None else ids()

    with _locked():  # two cards with one label are named one after the other
        current = mounts()
        real = os.path.realpath(path_of(dev))
        if any(src == dev or (src.startswith("/dev/") and os.path.realpath(path_of(src)) == real) for src, _ in current):
            log("%s: already mounted" % dev)
            return None
        label = clean_label(props.get("ID_FS_LABEL", ""), props.get("ID_FS_UUID") or name)
        point = choose_mountpoint("%s/%s/%s" % (MEDIA_DIR, LOGIN_USER, label), {mp for _, mp in current})
        os.makedirs(path_of(point), mode=0o755, exist_ok=True)
        for read_only in (False, True):
            mount_type, opts = options_for(fs, uid, gid, read_only)
            code, _ = runner.run(["systemd-mount", "--collect", "--quiet", "--fsck=no", "--type=" + mount_type, "--options=" + opts,
                                  "--description=Removable drive %s (%s)" % (label, name), dev, point], check=False)
            if code == 0:
                log("%s (%s, %s) mounted at %s%s" % (dev, fs, label, point, " read-only: it could not be mounted read-write" if read_only else ""))
                return point
        try:
            os.rmdir(path_of(point))
        except OSError:
            pass
        raise MediaError("%s could not be mounted (%s, %s)" % (dev, fs, label))


def remove(name, runner=None):
    """The device is gone: detach what is left of its mount and take the empty folder away."""
    runner = runner or Runner()
    if not NAME_RE.match(name):
        raise MediaError("not a device name: %r" % name)
    dev = "/dev/" + name
    prefix = "%s/%s/" % (MEDIA_DIR, LOGIN_USER)
    done = []
    with _locked():
        for src, mp in mounts():
            if src == dev and mp.startswith(prefix):
                runner.run(["umount", "--lazy", mp], check=False)
                done.append(mp)
        # the folders of drives that are gone and left empty (a mount that systemd already took away)
        base = path_of(prefix)
        if os.path.isdir(base):
            live = {mp for _, mp in mounts()}
            for entry in sorted(os.listdir(base)):
                point = prefix + entry
                if point in live:
                    continue
                try:
                    os.rmdir(os.path.join(base, entry))  # only an empty folder goes
                    done.append(point)
                except OSError:
                    pass
    return done


def status():
    prefix = "%s/%s/" % (MEDIA_DIR, LOGIN_USER)
    found = [(s, m) for s, m in mounts() if m.startswith(prefix)]
    for s, m in found:
        print("%s mounted at %s" % (s, m))
    if not found:
        print("no removable drive is mounted")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(argv) == 2 and argv[0] == "add":
            add(argv[1])
            return 0
        if len(argv) == 2 and argv[0] == "remove":
            remove(argv[1])
            return 0
    except (MediaError, RuntimeError, OSError) as e:
        # Fail soft: a drive that does not mount must never hold the boot or anything else.
        log("removable drive %s: %s" % (argv[1], e))
        return 1
    if argv == ["status"]:
        return status()
    print(__doc__.strip())
    return 0 if argv in ([], ["-h"], ["--help"]) else 2


if __name__ == "__main__":
    sys.exit(main())
