# SPDX-License-Identifier: MIT
"""nightbase-box: the few fixed things a layer may ask of the box itself.

Today that is the Wi-Fi antenna of a box that has the choice (the ASIAIR Plus,
Raspberry Pi CM4: dtparam=ant1 internal, dtparam=ant2 external), and the record
of what the running system started with.

Only fixed verbs, no free-form arguments (a layer reaches this through the units
nightbase-box@<verb>.service, which an application's polkit rule may start):

  antenna-internal | antenna-external
        Rewrite the antenna line of the box's boot file (box.json
        boot_config.file). Only the antenna line changes: every other line, comment
        and option stays, the file is replaced atomically. The new choice takes
        effect at the next boot. Refused (exit 2, nothing written) on a box whose
        box.json has no antenna choice.
  record-boot
        At boot (nightbase-box-boot.service): write the choice the boot file held
        when the system started to /run/nightbase/boot-config.json, e.g.
        {"antenna": "external"}. A layer compares it with the boot file to know
        that a restart is pending.
  status
        Print the configured and running choices as JSON.

Not run on hardware: tested on a fake boot partition only.
"""

import json
import os
import sys

from nightbase.common import load_box, log, path_of, write_atomic

BOOT_RECORD = "/run/nightbase/boot-config.json"
KEY = "antenna"
VERBS = ("antenna-internal", "antenna-external", "record-boot", "status")


class BoxError(Exception):
    pass


def _options(box, key):
    cfg = box.get("boot_config") or {}
    opts = (cfg.get("options") or {}).get(key)
    if not isinstance(opts, dict) or not opts or not cfg.get("file"):
        raise BoxError("this box has no %s choice" % key)
    return cfg, opts


def _lines(path):
    try:
        with open(path) as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def configured(box, key=KEY):
    """The choice the boot file holds now: the option whose every line is in it; the box's default when none is; None when there is no such option."""
    try:
        cfg, opts = _options(box, key)
    except BoxError:
        return None
    present = {l.strip() for l in _lines(path_of(cfg["file"]))}
    for name, lines in sorted(opts.items()):
        if lines and all(l in present for l in lines):
            return name
    default = (cfg.get("defaults") or {}).get(key)
    return default if default in opts else None


def set_choice(box, value, key=KEY):
    """Replace only the lines of this option's values in the boot file; add them at the end when there are none. Atomic."""
    cfg, opts = _options(box, key)
    if value not in opts:
        raise BoxError("%s: one of %s" % (key, ", ".join(sorted(opts))))
    path = path_of(cfg["file"])
    ours = {l for lines in opts.values() for l in lines}
    new = list(opts[value])
    out, placed = [], False
    for line in _lines(path):
        if line.strip() in ours:
            if not placed:
                out.extend(new)
                placed = True
            continue
        out.append(line)
    if not placed:
        out.extend(new)
    mode = 0o644
    try:
        mode = os.stat(path).st_mode & 0o777
    except FileNotFoundError:
        pass
    write_atomic(path, "\n".join(out) + "\n", mode)


def record_boot(box):
    """Write what the boot file holds now as the choice the running system started with. A box with no choices records nothing."""
    cfg = box.get("boot_config") or {}
    record = {k: configured(box, k) for k in sorted(cfg.get("options") or {})}
    record = {k: v for k, v in record.items() if v is not None}
    if not record:
        return None
    write_atomic(path_of(BOOT_RECORD), json.dumps(record, sort_keys=True) + "\n")
    return record


def running(key=KEY):
    try:
        with open(path_of(BOOT_RECORD)) as f:
            v = json.load(f).get(key)
        return v if isinstance(v, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in VERBS:
        print(__doc__, file=sys.stderr)
        return 2
    verb = argv[0]
    box = load_box()
    try:
        if verb.startswith("antenna-"):
            set_choice(box, verb[len("antenna-"):])
            log("the Wi-Fi antenna is now %s; it takes effect at the next start" % verb[len("antenna-"):])
        elif verb == "record-boot":
            rec = record_boot(box)
            log("recorded %s" % json.dumps(rec) if rec else "this box has no boot options to record")
        else:
            print(json.dumps({"antenna": {"configured": configured(box), "running": running()}}, sort_keys=True))
    except BoxError as e:
        log(str(e))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
