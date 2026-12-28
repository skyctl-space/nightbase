# SPDX-License-Identifier: MIT
"""Recovery without flashing again: SSH public keys from the boot partition.

If /boot/firmware/ssh_authorized_keys exists (a plain text file on the FAT boot
partition, which any computer can write), its valid OpenSSH public key lines are
appended to ~astro/.ssh/authorized_keys and the file is deleted. It unlocks
`astro` for key login only; it never sets a password. It runs at every boot
while the file is there, not only the first, so a person who is locked out (no
seed, or a seed without a login) can put the file there later.

Invalid lines are skipped and logged. Everything here fails soft: it never stops
the boot or the network.

Usage:
  nightbase-ssh-recovery     (nightbase-ssh-recovery.service)
"""

import os
import pwd
import sys

from nightbase.common import LOGIN_USER, Runner, log, path_of, write_atomic
from nightbase.seed import KEY_RE

KEYS_FILE = "/boot/firmware/ssh_authorized_keys"
MAX_BYTES = 64 * 1024


def parse(text):
    """Return (valid key lines, number of lines skipped). Blank lines and # comments are not counted."""
    keys, skipped = [], 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if KEY_RE.match(line):
            keys.append(line)
        else:
            skipped += 1
            log("ssh_authorized_keys: skipped a line that is not an OpenSSH public key (%d characters)" % len(line))
    return keys, skipped


def _unlock_for_keys(runner):
    """A locked account ('!' in /etc/shadow) is refused by sshd without PAM; '*' means no password at all."""
    try:
        with open(path_of("/etc/shadow")) as f:
            for line in f:
                fields = line.rstrip("\n").split(":")
                if fields[0] == LOGIN_USER:
                    if fields[1] in ("!", "!*", "!!", ""):
                        runner.run(["usermod", "-p", "*", LOGIN_USER], check=False)
                    return
    except OSError:
        pass


def run(runner=None):
    runner = runner or Runner()
    src = path_of(KEYS_FILE)
    if not os.path.isfile(src):
        return 0
    try:
        with open(src, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            log("ssh_authorized_keys is larger than %d bytes; ignored" % MAX_BYTES)
            return 0
        keys, skipped = parse(raw.decode("utf-8", "replace"))
        home = "/home/" + LOGIN_USER
        ssh_dir = path_of(home + "/.ssh")
        target = path_of(home + "/.ssh/authorized_keys")
        added = 0
        if keys:
            have = []
            if os.path.exists(target):
                with open(target) as f:
                    have = [l.strip() for l in f.read().splitlines() if l.strip()]
            new = [k for k in keys if k not in have]
            added = len(new)
            os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
            write_atomic(target, "\n".join(have + new) + "\n", 0o600)
            os.chmod(ssh_dir, 0o700)
            try:
                if path_of("/") == "/":
                    pw = pwd.getpwnam(LOGIN_USER)
                    os.chown(ssh_dir, pw.pw_uid, pw.pw_gid)
                    os.chown(target, pw.pw_uid, pw.pw_gid)
            except KeyError:
                log("user %s does not exist; authorized_keys left owned by root" % LOGIN_USER)
            _unlock_for_keys(runner)
        log("ssh_authorized_keys: %d key(s) added, %d line(s) skipped; the file is removed" % (added, skipped))
    except Exception as e:  # noqa: BLE001 - fail soft
        log("ssh_authorized_keys not applied: %s" % e)
        return 0
    try:
        os.unlink(src)
    except OSError as e:
        log("cannot remove %s: %s (the keys are added only once)" % (KEYS_FILE, e))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv:
        print(__doc__.strip())
        return 0 if argv in (["-h"], ["--help"]) else 2
    return run()


if __name__ == "__main__":
    sys.exit(main())
