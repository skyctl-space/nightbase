# SPDX-License-Identifier: MIT
"""Radios at boot: Wi-Fi when a regulatory country is set, Bluetooth on boxes that have it.

Wi-Fi: Raspberry Pi OS keeps it soft-blocked by rfkill until a regulatory country
is set. When /etc/nightbase/network.d/country holds one (the seed's), this applies
it (`iw reg set`) and runs `rfkill unblock wifi` at every boot, whether or not the
Nightbase hotspot is switched on: a layer with its own Wi-Fi manager (hotspot
switched off) needs a usable radio too. With no country the radio stays blocked,
because Nightbase does not guess one.

NetworkManager keeps its own switch for the Wi-Fi radio (`WirelessEnabled` in
/var/lib/NetworkManager/NetworkManager.state) and drives rfkill from it when it
starts, so an unblock before it starts is undone if the switch says off (and
systemd-rfkill then saves the block again). With a country this therefore also sets
the switch to true before NetworkManager starts, and `nightbase-radio late`, run
once NetworkManager is up (nightbase-radio-late.service), runs `nmcli radio wifi on`.

Bluetooth: on a box whose box.json names a Bluetooth chip (`radio.bluetooth_chip`)
this runs `rfkill unblock bluetooth`; BlueZ otherwise reports `Powered: no`.

Fails soft: nothing here may stop the boot.

Usage:
  nightbase-radio         at boot, before NetworkManager and BlueZ
  nightbase-radio late    after NetworkManager is up
"""

import os
import re
import sys

from nightbase.common import Runner, load_box, log, path_of, write_atomic
from nightbase.seed import COUNTRY_FILE

COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
NM_STATE = "/var/lib/NetworkManager/NetworkManager.state"


def country():
    """The seed's regulatory country, or None when it is missing or not two capitals."""
    try:
        with open(path_of(COUNTRY_FILE)) as f:
            value = f.read().strip()
    except OSError:
        return None
    return value if COUNTRY_RE.match(value) else None


def enable_in_nm_state():
    """Set `WirelessEnabled=true` under [main] in NetworkManager's state file, keeping the rest."""
    path = path_of(NM_STATE)
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    out, section, done = [], None, False
    for line in lines:
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            if section == "main" and not done:
                out.append("WirelessEnabled=true")
                done = True
            section = st[1:-1]
        elif section == "main" and st.split("=", 1)[0].strip() == "WirelessEnabled":
            if done:
                continue
            line, done = "WirelessEnabled=true", True
        out.append(line)
    if not done:
        if section != "main":
            out.append("[main]")
        out.append("WirelessEnabled=true")
    text = "\n".join(out) + "\n"
    if lines and text == "\n".join(lines) + "\n":
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, text)


def wifi(runner):
    code_ = country()
    if not code_:
        return
    runner.run(["iw", "reg", "set", code_], check=False)
    code, _ = runner.run(["rfkill", "unblock", "wifi"], check=False)
    if code != 0:
        log("rfkill unblock wifi failed (%d); Wi-Fi may stay off" % code)
    try:
        enable_in_nm_state()
    except OSError as e:
        log("NetworkManager state not updated: %s" % e)


def late(runner):
    """After NetworkManager is up: switch its Wi-Fi radio on (a country is set). Fails soft."""
    if not country():
        return 0
    try:
        runner.run(["nm-online", "-q", "-t", "30"], check=False)
        runner.run(["rfkill", "unblock", "wifi"], check=False)
        code, _ = runner.run(["nmcli", "radio", "wifi", "on"], check=False)
        if code != 0:
            log("nmcli radio wifi on failed (%d); Wi-Fi may stay off" % code)
    except Exception as e:  # noqa: BLE001 - fail soft
        log("late wifi step not done: %s" % e)
    return 0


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
    if argv == ["late"]:
        return late(Runner())
    if argv:
        print(__doc__.strip())
        return 0 if argv in (["-h"], ["--help"]) else 2
    return run()


if __name__ == "__main__":
    sys.exit(main())
