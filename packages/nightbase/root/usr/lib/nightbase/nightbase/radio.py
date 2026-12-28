# SPDX-License-Identifier: MIT
"""Radios at boot: clear a soft block on Bluetooth on boxes that have it.

On Raspberry Pi OS the CM4's radio can come up soft-blocked by rfkill (BlueZ then
reports `Powered: no`). On a box whose box.json names a Bluetooth chip
(`radio.bluetooth_chip`) this runs `rfkill unblock bluetooth` at every boot.
Wi-Fi is NOT unblocked here: Raspberry Pi OS keeps it blocked until a regulatory
country is set, and the hotspot (nightbase-hotspot) sets the seed's country before
it unblocks Wi-Fi. A box without a hotspot keeps its Wi-Fi blocked until a layer
or the person sets a country.

Fails soft: nothing here may stop the boot.

Usage:
  nightbase-radio
"""

import sys

from nightbase.common import Runner, load_box, log


def run(runner=None, box=None):
    runner = runner or Runner()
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
