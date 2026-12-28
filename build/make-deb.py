#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make a .deb from a folder, reproducibly, with nothing but the standard library.

Nightbase's shared parts (the power layer, the seed, the hotspot, the data
partition rules, the box description and its schema) are installed by every
flavour as two packages built here:

  nightbase                the shared tools and units (packages/nightbase)
  nightbase-box-<box>      one box's description and defaults (box.json, power.toml)

A package folder holds:
  root/        the files, with the modes they must have (owner is always root:root;
               a group such as 'power' is set by the package's postinst or by
               systemd-tmpfiles, because the group does not exist yet when the
               files are unpacked)
  control      the control fields without Package, Version, Architecture
               (Depends, Description, ...), as in a Debian control file
  postinst, prerm, postrm   optional maintainer scripts
  conffiles    optional, one absolute path per line

Usage:
  make-deb.py --src DIR --name NAME --version V [--arch all] [--extra-file SRC:DEST[:MODE]]... -o OUT.deb

The same inputs give the same bytes: every time is SOURCE_DATE_EPOCH (default 0),
entries are sorted, and the compression is deterministic.
"""

import argparse
import io
import lzma
import os
import stat
import sys
import tarfile

MAINTAINER_SCRIPTS = ["preinst", "postinst", "prerm", "postrm"]


def _tar_bytes(entries, epoch):
    """entries: list of (arcname, kind, mode, payload) where kind is 'dir', 'file' or 'link'."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for name, kind, mode, payload in sorted(entries, key=lambda e: e[0]):
            info = tarfile.TarInfo(name)
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            info.mtime = epoch
            info.mode = mode
            if kind == "dir":
                info.type = tarfile.DIRTYPE
                tf.addfile(info)
            elif kind == "link":
                info.type = tarfile.SYMTYPE
                info.linkname = payload
                tf.addfile(info)
            else:
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


def _xz(data):
    return lzma.compress(data, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, preset=6)


def _ar(members, epoch):
    out = [b"!<arch>\n"]
    for name, data in members:
        header = ("%-16s%-12d%-6d%-6d%-8o%-10d`\n" % (name + "/", epoch, 0, 0, 0o100644, len(data))).encode()
        out.append(header)
        out.append(data)
        if len(data) % 2:
            out.append(b"\n")
    return b"".join(out)


def collect(root_dir, extra):
    entries = {}
    dirs = set()

    def add_parents(arc):
        parts = arc.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:i]))

    if root_dir and os.path.isdir(root_dir):
        for dirpath, dirnames, filenames in os.walk(root_dir):
            dirnames.sort()
            rel = os.path.relpath(dirpath, root_dir)
            if rel != ".":
                arc = "./" + rel.replace(os.sep, "/")
                dirs.add(arc[2:])
                mode = stat.S_IMODE(os.lstat(dirpath).st_mode)
                entries[arc] = ("dir", mode, None)
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                arc = "./" + os.path.normpath(os.path.join(rel, fn)).replace(os.sep, "/")
                if fn == ".DS_Store":
                    continue
                st = os.lstat(full)
                if stat.S_ISLNK(st.st_mode):
                    entries[arc] = ("link", 0o777, os.readlink(full))
                else:
                    mode = 0o755 if st.st_mode & 0o111 else 0o644
                    with open(full, "rb") as f:
                        entries[arc] = ("file", mode, f.read())
                add_parents(arc[2:])
    for spec in extra:
        parts = spec.split(":")
        src, dest = parts[0], parts[1]
        mode = int(parts[2], 8) if len(parts) > 2 else 0o644
        with open(src, "rb") as f:
            arc = "./" + dest.lstrip("/")
            entries[arc] = ("file", mode, f.read())
            add_parents(arc[2:])
    for d in dirs:
        arc = "./" + d
        if arc not in entries:
            entries[arc] = ("dir", 0o755, None)
    entries["./"] = ("dir", 0o755, None)
    return [(arc, kind, mode, payload) for arc, (kind, mode, payload) in entries.items()]


def build(src, name, version, arch, extra, epoch):
    with open(os.path.join(src, "control")) as f:
        fields = f.read().strip("\n")
    data_tar = _tar_bytes(collect(os.path.join(src, "root"), extra), epoch)
    installed = sum(len(p) for _, k, _, p in collect(os.path.join(src, "root"), extra) if k == "file")
    control_text = "Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: Nightbase <noreply@users.noreply.github.com>\nInstalled-Size: %d\n%s\n" % (
        name, version, arch, max(1, installed // 1024), fields)
    ctl = [("./control", "file", 0o644, control_text.encode())]
    for script in MAINTAINER_SCRIPTS:
        p = os.path.join(src, script)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                ctl.append(("./" + script, "file", 0o755, f.read()))
    cf = os.path.join(src, "conffiles")
    if os.path.isfile(cf):
        with open(cf, "rb") as f:
            ctl.append(("./conffiles", "file", 0o644, f.read()))
    ctl.append(("./", "dir", 0o755, None))
    control_tar = _tar_bytes(ctl, epoch)
    return _ar([
        ("debian-binary", b"2.0\n"),
        ("control.tar.xz", _xz(control_tar)),
        ("data.tar.xz", _xz(data_tar)),
    ], epoch)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--arch", default="all")
    ap.add_argument("--extra-file", action="append", default=[], help="SRC:DEST[:MODE] a file to add (for example a generated box.json)")
    ap.add_argument("-o", "--output", required=True)
    args = ap.parse_args(argv)
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    data = build(args.src, args.name, args.version, args.arch, args.extra_file, epoch)
    with open(args.output, "wb") as f:
        f.write(data)
    print("%s: %d bytes" % (args.output, len(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
