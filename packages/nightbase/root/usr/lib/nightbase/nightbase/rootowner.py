# SPDX-License-Identifier: MIT
"""Give the system's own folders back to root when an image had them owned by a login user.

Beta images were built with "/", "/etc" and some folders below it owned by uid 1000 (the first
login user). Whoever owns "/etc" can rename "/etc/shadow" or "/etc/sudoers.d" aside, and
systemd-tmpfiles refuses every path through a folder a login user owns. This runs at every boot,
before systemd-tmpfiles, and changes only what is wrong: an entry whose owner is a uid of 1000 or
more (its group goes to root when it is a login group too). A healthy box is only read.

Repaired: "/" and everything directly in "/", "/usr", "/var", "/opt", "/boot" (not what a user
owns on purpose: /home and /srv/data are skipped), and everything below "/etc" and
"/usr/lib/skyctl-os", "/usr/lib/nightbase", "/usr/lib/systemd/system".
"""

import os
import sys

from .common import log, path_of

LOGIN_UID = 1000
LOGIN_END = 60000  # 65534 (nobody, nogroup) is not a login user
SKIP = ("home", "srv", "proc", "sys", "dev", "run", "tmp", "mnt", "media")
FLAT = ("", "usr", "var", "opt", "boot")  # "" is "/"
DEEP = ("etc", "usr/lib/skyctl-os", "usr/lib/nightbase", "usr/lib/systemd/system")


def _candidates(rootdir):
    """Absolute paths (under rootdir) worth looking at."""
    out = [rootdir]
    for flat in FLAT:
        d = os.path.join(rootdir, flat) if flat else rootdir
        try:
            names = os.listdir(d)
        except OSError:
            continue
        if flat:
            out.append(d)
        for n in names:
            if not flat and n in SKIP:
                continue
            out.append(os.path.join(d, n))
    for deep in DEEP:
        top = os.path.join(rootdir, deep)
        if not os.path.isdir(top) or os.path.islink(top):
            continue
        out.append(top)
        for base, dirs, files in os.walk(top):
            for n in dirs + files:
                out.append(os.path.join(base, n))
    return out


def repair(rootdir=None, lstat=os.lstat, lchown=os.lchown):
    """Chown to root every wrong entry; returns the list of paths changed."""
    rootdir = rootdir or path_of("/")
    fixed = []
    seen = set()
    for p in _candidates(rootdir):
        if p in seen:
            continue
        seen.add(p)
        try:
            st = lstat(p)
        except OSError:
            continue
        if not LOGIN_UID <= st.st_uid < LOGIN_END:
            continue
        gid = 0 if LOGIN_UID <= st.st_gid < LOGIN_END else st.st_gid
        try:
            lchown(p, 0, gid)
        except OSError as e:
            log("could not give %s back to root: %s" % (p, e))
            continue
        fixed.append(p)
    return fixed


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv != ["repair"]:
        print(__doc__.strip())
        return 0 if argv in ([], ["-h"], ["--help"]) else 2
    fixed = repair()
    for p in fixed:
        log("owned by a login user, given back to root: %s" % p)
    if fixed:
        log("%d system paths were owned by a login user and are root's again" % len(fixed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
