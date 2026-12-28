#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the two Nightbase packages for one box (every flavour uses this).

  make-nightbase-debs.py BOX_DIR OUTDIR

BOX_DIR is flavours/<flavour>/boxes/<box>; it holds box.json and, optionally,
files/ (the box's own files in the root file system, for example
etc/nightbase/power/power.toml) and extra-depends.txt (one package per line).
The version is the repository's VERSION file. Writes OUTDIR/nightbase_V_all.deb
and OUTDIR/nightbase-box-<box>_V_all.deb.
"""

import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("make_deb", os.path.join(HERE, "make-deb.py"))
make_deb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_deb)


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    box_dir, outdir = argv
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(REPO, "VERSION")) as f:
        version = f.read().strip()
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    with open(os.path.join(box_dir, "box.json")) as f:
        box = json.load(f)
    bid = box["id"]

    # The shared package.
    src = os.path.join(REPO, "packages", "nightbase")
    extra = [
        os.path.join(REPO, "schema", "box.schema.json") + ":/usr/share/nightbase/box.schema.json",
        os.path.join(REPO, "LICENSE") + ":/usr/share/doc/nightbase/LICENSE",
        os.path.join(REPO, "NOTICE.md") + ":/usr/share/doc/nightbase/NOTICE.md",
    ]
    data = make_deb.build(src, "nightbase", version, "all", extra, epoch)
    p1 = os.path.join(outdir, "nightbase_%s_all.deb" % version)
    with open(p1, "wb") as f:
        f.write(data)

    # The box package: box.json, the box's files, the postinst of packages/nightbase-box.
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(os.path.join(REPO, "packages", "nightbase-box"), tmp, dirs_exist_ok=True)
        files = os.path.join(box_dir, "files")
        if os.path.isdir(files):
            shutil.copytree(files, os.path.join(tmp, "root"), symlinks=True)
        depends = ["nightbase (= %s)" % version]
        dep_file = os.path.join(box_dir, "extra-depends.txt")
        if os.path.isfile(dep_file):
            with open(dep_file) as f:
                depends += [l.split("#")[0].strip() for l in f if l.split("#")[0].strip()]
        conffiles = []
        if os.path.isfile(os.path.join(tmp, "root", "etc", "nightbase", "power", "power.toml")):
            conffiles.append("/etc/nightbase/power/power.toml")
        with open(os.path.join(tmp, "conffiles"), "w") as f:
            f.write("".join(c + "\n" for c in conffiles))
        with open(os.path.join(tmp, "control"), "w") as f:
            f.write("Section: admin\nPriority: optional\nDepends: %s\nProvides: nightbase-box\nConflicts: nightbase-box\n"
                    "Description: Nightbase box description: %s\n The hardware of the box %s as /usr/share/nightbase/box.json,\n"
                    " and its default boot states. Unverified on hardware: see the box's notes.\n" % (", ".join(depends), box["name"], bid))
        data = make_deb.build(tmp, "nightbase-box-" + bid, version, "all",
                              [os.path.join(box_dir, "box.json") + ":/usr/share/nightbase/box.json"], epoch)
    p2 = os.path.join(outdir, "nightbase-box-%s_%s_all.deb" % (bid, version))
    with open(p2, "wb") as f:
        f.write(data)
    print(p1)
    print(p2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
