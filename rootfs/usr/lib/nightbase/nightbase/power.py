# SPDX-License-Identifier: MIT
"""The box's 12 V power ports, through the kernel's PWM class.

Each port in box.json names the device-tree node of its PWM chip; the chip
number (pwmchipN) depends on probe order, so it is found through
/sys/class/pwm/pwmchipN/device/of_node every time. At boot,
nightbase-power.service exports each channel, gives the group 'power' write
access, makes the stable link /run/nightbase/power/<id> and applies the boot
state from /etc/nightbase/power.toml (default: every port off).

Usage:
  nightbase-power [status] [--json]          every port's state
  nightbase-power list [--json]              the ports this box has
  nightbase-power PORT [status] [--json]     one port
  nightbase-power PORT on | off
  nightbase-power PORT duty PERCENT          0 to 100 (ports that can dim)
  nightbase-power boot [--json]              the boot states
  nightbase-power boot PORT off|on|PERCENT   set a port's boot state (root or group power)
  nightbase-power boot-apply                 what the boot service runs (root)
"""

import glob
import grp
import json
import os
import sys
import time

try:
    import tomllib
except ImportError:  # Python < 3.11: reading power.toml is not possible
    tomllib = None

from nightbase.common import ETC_DIR, RUN_DIR, load_box, log, path_of, write_atomic

# The boot states live in a directory of their own, so that the group 'power' can
# replace the file (a rename needs write access to the directory) without being
# able to touch anything else in /etc/nightbase. /etc/nightbase/power.toml is a
# link to it, for everything that knew the old path.
POWER_DIR = ETC_DIR + "/power"
POWER_TOML = POWER_DIR + "/power.toml"
POWER_TOML_LEGACY = ETC_DIR + "/power.toml"
POWER_MODE = 0o664
LINK_DIR = RUN_DIR + "/power"
GROUP = "power"
EXPORT_WAIT_S = 2.0
# pwm-gpio is a module in Armbian's kernel: its chips may appear a moment after udev starts.
CHIP_WAIT_S = 10.0


class PowerError(Exception):
    pass


class Port:
    def __init__(self, d):
        self.id = d["id"]
        self.name = d["name"]
        self.of_node = d["of_node"]
        self.channel = int(d["channel"])
        self.can_dim = bool(d["can_dim"])
        self.period_ns = int(d["period_ns"])

    # -- finding the hardware -------------------------------------------------

    def chip(self):
        """The pwmchip directory whose device-tree node is ours, or None."""
        dt_base = os.path.realpath(path_of("/sys/firmware/devicetree/base"))
        for chip in sorted(glob.glob(path_of("/sys/class/pwm/pwmchip*"))):
            link = os.path.join(chip, "device", "of_node")
            if not os.path.exists(link):
                continue
            target = os.path.realpath(link)
            if not (target == dt_base or target.startswith(dt_base + os.sep)):
                continue
            node = "/" + os.path.relpath(target, dt_base).replace(os.sep, "/")
            if node == self.of_node:
                return chip
        return None

    def channel_dir(self, export=False):
        chip = self.chip()
        if chip is None:
            raise PowerError("%s: no PWM chip with device-tree node %s" % (self.id, self.of_node))
        d = os.path.join(chip, "pwm%d" % self.channel)
        if os.path.isdir(d):
            return d
        if not export:
            raise PowerError("%s: channel not exported (is nightbase-power.service running?)" % self.id)
        with open(os.path.join(chip, "export"), "w") as f:
            f.write(str(self.channel))
        deadline = time.monotonic() + EXPORT_WAIT_S
        while time.monotonic() < deadline:
            if os.path.isdir(d):
                return d
            time.sleep(0.05)
        raise PowerError("%s: exported channel %d did not appear in %s" % (self.id, self.channel, chip))

    # -- reading and writing --------------------------------------------------

    def read(self):
        d = self.channel_dir()
        enabled = _read_int(d, "enable") == 1
        period = _read_int(d, "period")
        duty = _read_int(d, "duty_cycle")
        percent = 0
        if enabled and period > 0:
            percent = int(round(100.0 * duty / period))
        return {
            "id": self.id,
            "name": self.name,
            "can_dim": self.can_dim,
            "on": enabled and percent > 0,
            "duty_percent": percent,
            "path": d,
        }

    def set(self, percent, export=False):
        """0 is off, 100 is on, anything between dims (only if the port can)."""
        if not isinstance(percent, int) or isinstance(percent, bool) or not 0 <= percent <= 100:
            raise PowerError("%s: duty must be a whole number from 0 to 100" % self.id)
        if percent not in (0, 100) and not self.can_dim:
            raise PowerError("%s: this port cannot dim, only on or off" % self.id)
        d = self.channel_dir(export=export)
        if percent == 0:
            _write(d, "enable", 0)
            _write(d, "duty_cycle", 0)
            return
        current_period = _read_int(d, "period")
        if current_period != self.period_ns:
            # The duty may never exceed the period, whichever is written first.
            _write(d, "duty_cycle", 0)
            _write(d, "period", self.period_ns)
        _write(d, "duty_cycle", self.period_ns * percent // 100)
        _write(d, "enable", 1)


def _read_int(d, name):
    with open(os.path.join(d, name)) as f:
        return int(f.read().strip() or "0")


def _write(d, name, value):
    with open(os.path.join(d, name), "w") as f:
        f.write(str(value))


def ports(box=None):
    box = box if box is not None else load_box(required=False)
    if not box:
        return []
    return [Port(p) for p in box.get("power_outputs", [])]


def find(port_id, all_ports):
    for p in all_ports:
        if p.id == port_id:
            return p
    raise PowerError("no port %r on this box (ports: %s)" % (port_id, ", ".join(p.id for p in all_ports) or "none"))


# -- boot states ----------------------------------------------------------------


def parse_state(value, port):
    """'off', 'on' or a percentage (int or digits) -> percent."""
    if isinstance(value, bool):
        raise PowerError("%s: boot state must be \"off\", \"on\" or a percentage" % port.id)
    if isinstance(value, int):
        percent = value
    elif isinstance(value, str) and value.strip().lower() in ("off", "on"):
        percent = 100 if value.strip().lower() == "on" else 0
    elif isinstance(value, str) and value.strip().isdigit():
        percent = int(value.strip())
    else:
        raise PowerError("%s: boot state must be \"off\", \"on\" or a percentage, not %r" % (port.id, value))
    if not 0 <= percent <= 100:
        raise PowerError("%s: percentage out of range: %d" % (port.id, percent))
    if percent not in (0, 100) and not port.can_dim:
        raise PowerError("%s: this port cannot dim; use \"on\" or \"off\"" % port.id)
    return percent


def read_boot_states(all_ports):
    """Port id -> percent. Anything missing or wrong is off (the safe state)."""
    states = {p.id: 0 for p in all_ports}
    path = path_of(POWER_TOML)
    if not os.path.exists(path):
        path = path_of(POWER_TOML_LEGACY)  # a regular file from before the directory existed
    if not os.path.exists(path):
        return states, []
    if tomllib is None:
        return states, ["Python 3.11 or later is needed to read %s; every port stays off" % POWER_TOML]
    problems = []
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return states, ["%s unreadable (%s); every port stays off" % (POWER_TOML, e)]
    table = data.get("boot", {})
    if not isinstance(table, dict):
        return states, ["[boot] in %s is not a table; every port stays off" % POWER_TOML]
    by_id = {p.id: p for p in all_ports}
    for key, value in table.items():
        if key not in by_id:
            problems.append("%s: no port %r on this box, ignored" % (POWER_TOML, key))
            continue
        try:
            states[key] = parse_state(value, by_id[key])
        except PowerError as e:
            problems.append("%s (kept off)" % e)
    return states, problems


def render_boot_states(all_ports, states):
    lines = [
        "# Nightbase: the state of each 12 V port at power-on.",
        "# \"off\" (the default), \"on\", or a duty in percent (0 to 100) for a port that can dim.",
        "# Applied by nightbase-power.service; change it with: nightbase-power boot PORT off|on|PERCENT",
        "",
        "[boot]",
    ]
    for p in all_ports:
        v = states.get(p.id, 0)
        text = "\"off\"" if v == 0 else "\"on\"" if v == 100 else str(v)
        lines.append("%s = %s" % (p.id, text))
    return "\n".join(lines) + "\n"


def write_boot_file(text):
    """Replace power.toml atomically, keeping its group and mode (0664, group power).

    Root also keeps the owner. A member of the group cannot give a file away, so
    the new file is owned by that member, with the group and mode of the old one.
    A file that does not exist yet gets the group of the directory (setgid) or
    'power', and mode 0664.
    """
    path = path_of(POWER_TOML)
    uid = gid = None
    try:
        st = os.stat(path)
        uid, gid = st.st_uid, st.st_gid
    except FileNotFoundError:
        try:
            gid = grp.getgrnam(GROUP).gr_gid
        except KeyError:
            gid = None
    write_atomic(path, text, POWER_MODE, uid, gid)


def set_permissions(channel_dir):
    try:
        gid = grp.getgrnam(GROUP).gr_gid
    except KeyError:
        log("group %r does not exist; port files stay root-only" % GROUP)
        return
    for name in ("enable", "period", "duty_cycle", "polarity"):
        f = os.path.join(channel_dir, name)
        if os.path.exists(f):
            os.chown(f, -1, gid)
            os.chmod(f, 0o664)


def make_link(port, channel_dir):
    link_dir = path_of(LINK_DIR)
    os.makedirs(link_dir, exist_ok=True)
    link = os.path.join(link_dir, port.id)
    tmp = link + ".new"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    os.symlink(channel_dir, tmp)
    os.replace(tmp, link)


def boot_apply(all_ports):
    """Export, permit, link and apply the boot state of every port. Returns failures."""
    states, problems = read_boot_states(all_ports)
    for msg in problems:
        log(msg)
    deadline = time.monotonic() + CHIP_WAIT_S
    while any(p.chip() is None for p in all_ports) and time.monotonic() < deadline:
        time.sleep(0.2)
    failures = 0
    for p in all_ports:
        try:
            d = p.channel_dir(export=True)
            p.set(states[p.id])
            set_permissions(d)
            make_link(p, d)
            log("%s: %s at boot" % (p.id, "off" if states[p.id] == 0 else "on" if states[p.id] == 100 else "%d %%" % states[p.id]))
        except (PowerError, OSError) as e:
            failures += 1
            log("%s: %s" % (p.id, e))
    return failures


# -- command line -----------------------------------------------------------------


def _describe(state):
    if not state["on"]:
        return "off"
    if state["duty_percent"] == 100:
        return "on"
    return "%d %%" % state["duty_percent"]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if argv and argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    try:
        all_ports = ports()
        if not argv or argv == ["status"]:
            return _status(all_ports, all_ports, as_json)
        cmd = argv[0]
        if cmd == "list":
            out = [{"id": p.id, "name": p.name, "can_dim": p.can_dim} for p in all_ports]
            if as_json:
                print(json.dumps(out))
            else:
                for p in out:
                    print("%-6s %-12s %s" % (p["id"], p["name"], "can dim" if p["can_dim"] else "on/off"))
            return 0
        if cmd == "boot-apply":
            if not all_ports:
                log("this box has no power ports")
                return 0
            return 1 if boot_apply(all_ports) else 0
        if cmd == "boot":
            return _boot(all_ports, argv[1:], as_json)
        port = find(cmd, all_ports)
        rest = argv[1:]
        if not rest or rest == ["status"]:
            return _status(all_ports, [port], as_json)
        if rest == ["on"]:
            port.set(100)
        elif rest == ["off"]:
            port.set(0)
        elif len(rest) == 2 and rest[0] == "duty" and rest[1].isdigit():
            port.set(int(rest[1]))
        else:
            raise PowerError("unknown command: %s (try --help)" % " ".join(argv))
        return _status(all_ports, [port], as_json)
    except PowerError as e:
        print("nightbase-power: %s" % e, file=sys.stderr)
        return 2
    except PermissionError as e:
        print("nightbase-power: %s (are you in the group %r?)" % (e, GROUP), file=sys.stderr)
        return 2


def _status(all_ports, selected, as_json):
    out = []
    for p in selected:
        try:
            out.append(p.read())
        except (PowerError, OSError) as e:
            out.append({"id": p.id, "name": p.name, "can_dim": p.can_dim, "error": str(e)})
    if as_json:
        print(json.dumps(out))
    else:
        for s in out:
            print("%-6s %-12s %s" % (s["id"], s["name"], s.get("error") or _describe(s)))
    return 1 if any("error" in s for s in out) else 0


def _boot(all_ports, args, as_json):
    states, problems = read_boot_states(all_ports)
    for msg in problems:
        log(msg)
    if not args:
        if as_json:
            print(json.dumps(states))
        else:
            for p in all_ports:
                v = states[p.id]
                print("%-6s %s" % (p.id, "off" if v == 0 else "on" if v == 100 else "%d %%" % v))
        return 0
    if len(args) != 2:
        raise PowerError("usage: nightbase-power boot PORT off|on|PERCENT")
    port = find(args[0], all_ports)
    states[port.id] = parse_state(args[1], port)
    write_boot_file(render_boot_states(all_ports, states))
    return 0


if __name__ == "__main__":
    sys.exit(main())
