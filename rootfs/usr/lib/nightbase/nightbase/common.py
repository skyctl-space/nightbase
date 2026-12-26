# SPDX-License-Identifier: MIT
"""Paths, the box file, external commands and logging, shared by the tools."""

import json
import os
import subprocess
import sys

BOX_FILE = "/usr/share/nightbase/box.json"
STATE_DIR = "/var/lib/nightbase"
ETC_DIR = "/etc/nightbase"
RUN_DIR = "/run/nightbase"
LOGIN_USER = "astro"


def root():
    """The file system root the tools act on: '/' on a box, a temp dir in tests."""
    return os.environ.get("NIGHTBASE_ROOT", "/")


def path_of(path):
    """Map an absolute path on the box to the current root."""
    if not path.startswith("/"):
        raise ValueError("absolute path expected: %r" % path)
    return os.path.join(root(), path.lstrip("/"))


def load_box(required=True):
    p = path_of(os.environ.get("NIGHTBASE_BOX_FILE", BOX_FILE))
    try:
        with open(p) as f:
            return json.load(f)
    except FileNotFoundError:
        if required:
            raise SystemExit("nightbase: no box description at %s" % p)
        return None


def log(msg):
    print("nightbase: " + msg, file=sys.stderr, flush=True)


class Runner:
    """Runs external commands. Tests replace it with a recorder."""

    def run(self, argv, input=None, check=True):
        r = subprocess.run(argv, input=input, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise RuntimeError("%s failed (%d): %s" % (argv[0], r.returncode, r.stderr.strip()))
        return r.returncode, r.stdout

    def exec(self, argv):
        os.execvp(argv[0], argv)


def write_atomic(path, data, mode=0o644, uid=None, gid=None):
    """Write a file (bytes or str) through a temporary file and a rename.

    uid and gid, when given, are set on the new file before the rename (a user
    who is not root cannot give a file away: a refused uid is skipped, the
    group is still set when the user is a member of it).
    """
    if isinstance(data, str):
        data = data.encode()
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, ".%s.nightbase-tmp" % os.path.basename(path))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        if uid is not None or gid is not None:
            try:
                os.chown(tmp, -1 if uid is None else uid, -1 if gid is None else gid)
            except PermissionError:
                if gid is not None:
                    os.chown(tmp, -1, gid)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise
