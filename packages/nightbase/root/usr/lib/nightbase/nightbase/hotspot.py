# SPDX-License-Identifier: MIT
"""The base hotspot: NetworkManager profile 'nightbase-hotspot' (written by the
seed) on 10.42.0.1/24, with DHCP from dnsmasq and **no routing** (no default
route and no DNS server are offered, nothing is forwarded), so a phone joined
to it keeps its mobile data for the internet.

A layer that brings its own Wi-Fi manager turns it off with
/etc/nightbase/network.d/hotspot.enabled containing "false", or by masking
nightbase-hotspot.service. With a home Wi-Fi network in the seed (wifi.networks, one, profile nightbase-wifi-1) the home
network is preferred: the service waits up to 45 s for the radio to join one and starts the
hotspot only when none connected (one radio cannot do both). Without a seed there is no profile and so no
hotspot: there is no default network name or password.

Usage:
  nightbase-hotspot run       bring the profile up, then run DHCP (the service)
  nightbase-hotspot down      take the profile down
  nightbase-hotspot status
"""

import glob
import os
import sys
import time

from nightbase.common import ETC_DIR, RUN_DIR, Runner, load_box, log, path_of
from nightbase.seed import COUNTRY_FILE, HOTSPOT_PROFILE, WIFI_PROFILE_DIR, WIFI_PROFILE_PREFIX

SWITCH = ETC_DIR + "/network.d/hotspot.enabled"
PROFILE_ID = "nightbase-hotspot"
HOME_WAIT_S = 45.0  # how long a home network has to connect before the hotspot takes the radio


def enabled():
    try:
        with open(path_of(SWITCH)) as f:
            value = f.read().strip().lower()
    except FileNotFoundError:
        return True
    return value not in ("false", "no", "0", "off")


def configured():
    return os.path.exists(path_of(HOTSPOT_PROFILE))


def home_networks():
    """The home Wi-Fi profile the seed wrote (wifi.networks, one)."""
    return sorted(glob.glob(path_of("%s/%s*.nmconnection" % (WIFI_PROFILE_DIR, WIFI_PROFILE_PREFIX))))


def home_connected(runner, iface):
    code, out = runner.run(["nmcli", "-t", "-f", "DEVICE,STATE", "device"], check=False)
    return code == 0 and any(line.strip() == "%s:connected" % iface for line in out.splitlines())


def wait_for_home(runner, iface, seconds=None, sleep=time.sleep):
    """True when the radio joined a home network within the time. The radio is one:
    the hotspot would take the box off the home network, so the home network is preferred."""
    left = HOME_WAIT_S if seconds is None else seconds
    while True:
        if home_connected(runner, iface):
            return True
        if left <= 0:
            return False
        sleep(3.0)
        left -= 3.0


def dnsmasq_argv(iface):
    return [
        "dnsmasq",
        "--keep-in-foreground",
        "--conf-file=/dev/null",
        "--interface=" + iface,
        "--bind-interfaces",
        "--except-interface=lo",
        "--port=0",
        "--dhcp-range=10.42.0.10,10.42.0.250,255.255.255.0,12h",
        "--dhcp-option=option:router",
        "--dhcp-option=option:dns-server",
        "--dhcp-authoritative",
        "--dhcp-leasefile=" + RUN_DIR + "/hotspot.leases",
    ]


def run(runner=None, box=None):
    runner = runner or Runner()
    if not enabled():
        log("hotspot switched off in %s" % SWITCH)
        return 0
    if not configured():
        log("no hotspot configured (the seed gives its name and password); nothing to start")
        return 0
    try:
        box = box or load_box()
    except SystemExit as e:
        log("hotspot not started: %s" % e)
        return 0
    try:
        with open(path_of(COUNTRY_FILE)) as f:
            country = f.read().strip()
        if country:
            runner.run(["iw", "reg", "set", country], check=False)
    except OSError:
        pass
    # Some systems (Raspberry Pi OS) keep Wi-Fi soft-blocked until a country is set.
    runner.run(["rfkill", "unblock", "wifi"], check=False)
    if home_networks() and wait_for_home(runner, box["radio"]["wifi_interface"]):
        log("joined a home Wi-Fi network; the hotspot is not started (it is the fallback when none is in range)")
        return 0
    # The hotspot is independent of Ethernet: whatever fails here is logged and retried
    # by the service (Restart=on-failure); eth0, SSH and Avahi never wait for it.
    try:
        runner.run(["nmcli", "connection", "up", PROFILE_ID])
        os.makedirs(path_of(RUN_DIR), exist_ok=True)
        runner.exec(dnsmasq_argv(box["radio"]["wifi_interface"]))
    except (RuntimeError, OSError) as e:
        log("hotspot not started: %s (Ethernet is not affected)" % e)
        return 1
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["run"]:
        return run()
    if argv == ["down"]:
        Runner().run(["nmcli", "connection", "down", PROFILE_ID], check=False)
        return 0
    if argv == ["status"]:
        print("hotspot: %s, %s" % ("enabled" if enabled() else "switched off", "configured" if configured() else "not configured"))
        return 0
    print(__doc__.strip())
    return 0 if argv in ([], ["-h"], ["--help"]) else 2


if __name__ == "__main__":
    sys.exit(main())
