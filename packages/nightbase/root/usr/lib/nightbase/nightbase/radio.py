# SPDX-License-Identifier: MIT
"""Radios at boot: Wi-Fi when a regulatory country is set, Bluetooth on boxes that have it.

Wi-Fi: Raspberry Pi OS keeps it soft-blocked by rfkill until a regulatory country
is set. When /etc/nightbase/network.d/country holds one (the seed's), this applies
it (`iw reg set`) and runs `rfkill unblock wifi` at every boot, whether or not the
Nightbase hotspot is switched on: a layer with its own Wi-Fi manager (hotspot
switched off) needs a usable radio too. With no country the radio stays blocked,
because Nightbase does not guess one.

Bluetooth: on a box whose box.json names a Bluetooth chip (`radio.bluetooth_chip`)
this runs `rfkill unblock bluetooth`; BlueZ otherwise reports `Powered: no`.

Fails soft: nothing here may stop the boot.

Usage:
  nightbase-radio
"""

import re
import sys

from nightbase.common import Runner, load_box, log, path_of
from nightbase.seed import COUNTRY_FILE

COUNTRY_RE = re.compile(r"^[A-Z]{2}$")


def country():
    """The seed's regulatory country, or None when it is missing or not two capitals."""
    try:
        with open(path_of(COUNTRY_FILE)) as f:
            value = f.read().strip()
    except OSError:
        return None
    return value if COUNTRY_RE.match(value) else None


def wifi(runner):
    code_ = country()
    if not code_:
        return
    runner.run(["iw", "reg", "set", code_], check=False)
    code, _ = runner.run(["rfkill", "unblock", "wifi"], check=False)
    if code != 0:
        log("rfkill unblock wifi failed (%d); Wi-Fi may stay off" % code)


def run(runner=None, box=None):
    runner = runner or Runner()
    try:
        wifi(runner)
    except Exception as e:  # noqa: BLE001 - fail soft
        log("wifi step not done: %s" % e)
    try:
        box = box or load_box(required=False)
        if not box or not box.get("radio", {}).get("bluetooth_chip"):
            return 0
        code, _ = runner.run(["rfkill", "unblock", "bluetooth"], check=False)
        if code != 0:
            log("rfkill unblock bluetooth failed (%d); Bluetooth may stay off" % code)
    except Exception as e:  # noqa: BLE001 - fail soft
        log("radio step not done: %s" % e)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv:
        print(__doc__.strip())
        return 0 if argv in (["-h"], ["--help"]) else 2
    return run()


if __name__ == "__main__":
    sys.exit(main())
