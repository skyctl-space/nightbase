# SPDX-License-Identifier: MIT
"""The first-boot seed: the user's own firmware and settings, written raw to a
partition by an installer, read once at first boot. Format: docs/seed-format.md.

Usage:
  nightbase-seed apply                 first boot (root; nightbase-seed.service)
  nightbase-seed reprobe               every boot: probe a device again whose firmware came late
  nightbase-seed initramfs             copy installed firmware into the initramfs when it changed
  nightbase-seed make --box BOX.json --settings SETTINGS.json
                      [--firmware-dir DIR] -o SEED.bin
  nightbase-seed show SEED.bin         header and member names (never secrets)

The published image carries no firmware: the Wi-Fi and Bluetooth files come
from the user's backup of their own box, through this seed.
"""

import argparse
import hashlib
import io
import json
import os
import pwd
import re
import struct
import sys
import tarfile
import time
import uuid

from nightbase.common import ETC_DIR, LOGIN_USER, STATE_DIR, Runner, load_box, log, path_of, write_atomic

MAGIC = b"NIGHTBASE-SEED\x00\x00"  # 16 bytes
HEADER_SIZE = 4096
FORMAT_VERSION = 1
MAX_PAYLOAD = 16 * 1024 * 1024
MAX_MEMBER = 4 * 1024 * 1024
_HEADER = struct.Struct("<16sII Q 32s")  # magic, version, flags, payload length, sha256

STATE_FILE = STATE_DIR + "/seed.json"
DATA_REQUEST = STATE_DIR + "/data-format-requested"
HOTSPOT_PROFILE = "/etc/NetworkManager/system-connections/nightbase-hotspot.nmconnection"
WIFI_PROFILE_DIR = "/etc/NetworkManager/system-connections"
WIFI_PROFILE_PREFIX = "nightbase-wifi-"  # nightbase-wifi-1.nmconnection, ...
MAX_WIFI_NETWORKS = 1  # a box knows one home network plus its hotspot, never a list (owner's decision 2027-01-02)
COUNTRY_FILE = ETC_DIR + "/network.d/country"
WAIT_FOR_DEVICE_S = 10.0

# kind of firmware -> (modules to remove, in this order; module to load again). The USB 3
# controller's driver loads xhci_pci_renesas only through xhci_pci, so both go.
MODULES_FOR = {
    "wifi": (["brcmfmac"], "brcmfmac"),
    "bluetooth": (["hci_uart"], "hci_uart"),
    "usb": (["xhci_pci", "xhci_pci_renesas"], "xhci_pci"),
}

HASH_RE = re.compile(r"^\$(y|gy|7|2b|6|5)\$[A-Za-z0-9./$=,+-]{8,200}$")
HOSTNAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
KEY_RE = re.compile(r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]{16,4096}( [^\n\r]{0,200})?$")
HEX64_RE = re.compile(r"^[0-9A-Fa-f]{64}$")
TZ_RE = re.compile(r"^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+){0,2}$")


class SeedError(Exception):
    pass


# -- format -----------------------------------------------------------------------


def pack(payload):
    if len(payload) > MAX_PAYLOAD:
        raise SeedError("payload too large")
    header = _HEADER.pack(MAGIC, FORMAT_VERSION, 0, len(payload), hashlib.sha256(payload).digest())
    return header.ljust(HEADER_SIZE, b"\0") + payload


def read_header(f):
    """Return (version, length, digest) or None when there is no seed."""
    raw = f.read(HEADER_SIZE)
    if len(raw) < _HEADER.size or raw[:16] != MAGIC:
        return None
    magic, version, flags, length, digest = _HEADER.unpack_from(raw)
    if version != FORMAT_VERSION:
        raise SeedError("seed format %d is not supported (this system reads %d)" % (version, FORMAT_VERSION))
    if flags != 0:
        raise SeedError("seed flags %#x are not supported" % flags)
    if length > MAX_PAYLOAD:
        raise SeedError("seed payload of %d bytes is too large" % length)
    return version, length, digest


def read_payload(f, length, digest):
    payload = f.read(length)
    if len(payload) != length or hashlib.sha256(payload).digest() != digest:
        raise SeedError("seed checksum does not match (incomplete or damaged write)")
    return payload


def unpack_members(payload, box):
    """Return {'settings': dict, 'firmware': {seed_name: bytes}}; refuse anything unexpected."""
    allowed_fw = {f["seed_name"] for f in box.get("firmware", [])}
    settings = None
    firmware = {}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as tf:
        for m in tf.getmembers():
            name = m.name[2:] if m.name.startswith("./") else m.name
            if not m.isfile():
                raise SeedError("seed member %r is not a regular file" % name)
            if m.size > MAX_MEMBER:
                raise SeedError("seed member %r is too large" % name)
            data = tf.extractfile(m).read()
            if name == "settings.json":
                try:
                    settings = json.loads(data.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as e:
                    raise SeedError("settings.json is not valid JSON: %s" % e)
            elif name.startswith("firmware/") and name[len("firmware/"):] in allowed_fw:
                firmware[name[len("firmware/"):]] = data
            else:
                raise SeedError("unexpected seed member %r" % name)
    if settings is None:
        raise SeedError("seed has no settings.json")
    return {"settings": validate_settings(settings, box), "firmware": firmware}


def validate_settings(s, box):
    if not isinstance(s, dict):
        raise SeedError("settings.json must be an object")
    known = {"format", "box", "hostname", "timezone", "login", "wifi", "hotspot", "data", "boot"}
    extra = set(s) - known
    if extra:
        raise SeedError("unknown settings: %s" % ", ".join(sorted(extra)))
    if s.get("format") != 1:
        raise SeedError("settings format must be 1")
    if s.get("box") != box["id"]:
        raise SeedError("this seed is for box %r, not %r" % (s.get("box"), box["id"]))
    if "hostname" in s and not (isinstance(s["hostname"], str) and HOSTNAME_RE.match(s["hostname"])):
        raise SeedError("hostname: lower-case letters, digits and '-', at most 63")
    if "timezone" in s and not (isinstance(s["timezone"], str) and TZ_RE.match(s["timezone"])):
        raise SeedError("timezone: a name such as Europe/Madrid")
    login = s.get("login", {})
    if not isinstance(login, dict) or set(login) - {"password_hash", "authorized_keys"}:
        raise SeedError("login: only password_hash and authorized_keys")
    if "password_hash" in login and not (isinstance(login["password_hash"], str) and HASH_RE.match(login["password_hash"])):
        raise SeedError("login.password_hash must be a crypt(3) hash (yescrypt $y$ or SHA-512 $6$), never a plain password")
    keys = login.get("authorized_keys", [])
    if not isinstance(keys, list) or len(keys) > 32 or not all(isinstance(k, str) and KEY_RE.match(k) for k in keys):
        raise SeedError("login.authorized_keys: a list of OpenSSH public key lines")
    wifi = s.get("wifi")
    if wifi is not None:
        if not isinstance(wifi, dict) or set(wifi) - {"country", "networks"}:
            raise SeedError("wifi: only country and networks")
        if not (isinstance(wifi.get("country"), str) and COUNTRY_RE.match(wifi["country"])):
            raise SeedError("wifi.country: two capital letters (ISO 3166), needed for the radio's legal channels")
        if "networks" in wifi:
            validate_networks(wifi["networks"])
    hs = s.get("hotspot")
    if hs is not None:
        if not isinstance(hs, dict) or set(hs) - {"ssid", "psk", "country", "band", "channel"}:
            raise SeedError("hotspot: ssid, psk, country, band, channel")
        ssid, psk = hs.get("ssid"), hs.get("psk")
        if not (isinstance(ssid, str) and 1 <= len(ssid.encode("utf-8")) <= 32 and _keyfile_safe(ssid)):
            raise SeedError("hotspot.ssid: 1 to 32 bytes, no control characters or backslash")
        if not (isinstance(psk, str) and 8 <= len(psk) <= 63 and all(0x20 <= ord(c) < 0x7F for c in psk) and "\\" not in psk):
            raise SeedError("hotspot.psk: 8 to 63 printable ASCII characters, no backslash")
        if "country" not in hs and wifi is not None:
            pass  # the top-level wifi.country is the one to use
        elif not (isinstance(hs.get("country"), str) and COUNTRY_RE.match(hs["country"])):
            raise SeedError("hotspot.country: two capital letters (ISO 3166), needed for the radio's legal channels")
        bands = box.get("radio", {}).get("hotspot_bands", ["bg"])
        if hs.get("band", bands[0]) not in bands:
            raise SeedError("hotspot.band: one of %s" % ", ".join(bands))
        ch = hs.get("channel")
        if ch is not None and not (isinstance(ch, int) and not isinstance(ch, bool) and 1 <= ch <= 196):
            raise SeedError("hotspot.channel: a channel number")
    boot = s.get("boot", {})
    options = box.get("boot_config", {}).get("options", {})
    if not isinstance(boot, dict) or set(boot) - set(options):
        raise SeedError("boot: only %s" % (", ".join(sorted(options)) or "nothing (this box has no boot options)"))
    for key, value in boot.items():
        if value not in options[key]:
            raise SeedError("boot.%s: one of %s" % (key, ", ".join(sorted(options[key]))))
    data = s.get("data", {})
    if not isinstance(data, dict) or set(data) - {"format"} or not isinstance(data.get("format", False), bool):
        raise SeedError("data: only {\"format\": true|false}")
    return s


def validate_networks(nets):
    """wifi.networks: the ONE home network to join (a list, for old seeds' shape), WPA2/WPA3-PSK only. Errors never quote a key."""
    if not isinstance(nets, list) or not nets:
        raise SeedError("wifi.networks: a list with exactly one network")
    if len(nets) > MAX_WIFI_NETWORKS:
        raise SeedError("wifi.networks: %d networks given, but a box knows exactly one home network (plus its hotspot); "
                        "the seed is refused rather than picking one" % len(nets))
    seen = set()
    for i, net in enumerate(nets, 1):
        where = "wifi.networks[%d]" % i
        if not isinstance(net, dict) or set(net) - {"ssid", "psk"}:
            raise SeedError("%s: only ssid and psk" % where)
        ssid, psk = net.get("ssid"), net.get("psk")
        if not (isinstance(ssid, str) and 1 <= len(ssid.encode("utf-8")) <= 32 and _keyfile_safe(ssid)):
            raise SeedError("%s.ssid: 1 to 32 bytes, no control characters, backslash or surrounding spaces" % where)
        if ";" in ssid and re.match(r"^[0-9;]+$", ssid):
            raise SeedError("%s.ssid: digits and ';' only would be read as a byte list" % where)
        if ssid in seen:
            raise SeedError("%s.ssid: listed twice" % where)
        seen.add(ssid)
        ok = isinstance(psk, str) and (
            (8 <= len(psk) <= 63 and all(0x20 <= ord(c) < 0x7F for c in psk) and "\\" not in psk) or HEX64_RE.match(psk)
        )
        if not ok:
            raise SeedError("%s.psk: 8 to 63 printable ASCII characters (no backslash) or 64 hex digits; open networks are not supported" % where)


def _keyfile_safe(text):
    return all(ord(c) >= 0x20 and c not in "\\\x7f" for c in text) and text == text.strip()


# -- applying -------------------------------------------------------------------


def render_hotspot(hs, box):
    band = hs.get("band", box.get("radio", {}).get("hotspot_bands", ["bg"])[0])
    channel = hs.get("channel", 36 if band == "a" else 6)
    iface = box["radio"]["wifi_interface"]
    return "\n".join([
        "# Nightbase hotspot, written once by the first-boot seed.",
        "# Started by nightbase-hotspot.service, never by NetworkManager on its own.",
        "[connection]",
        "id=nightbase-hotspot",
        "uuid=8c0e6c5e-4c8e-4e55-9d2b-6e6967687462",
        "type=wifi",
        "interface-name=%s" % iface,
        "autoconnect=false",
        "",
        "[wifi]",
        "mode=ap",
        "ssid=%s" % hs["ssid"],
        "band=%s" % band,
        "channel=%d" % channel,
        "",
        "[wifi-security]",
        "key-mgmt=wpa-psk",
        "proto=rsn",
        "pairwise=ccmp",
        "group=ccmp",
        "psk=%s" % hs["psk"],
        "",
        "[ipv4]",
        "method=manual",
        "address1=10.42.0.1/24",
        "never-default=true",
        "",
        "[ipv6]",
        "method=disabled",
        "",
    ])


def render_wifi_network(net, index, box):
    """A NetworkManager profile for the home network: autoconnect."""
    iface = box["radio"]["wifi_interface"]
    name = "%s%d" % (WIFI_PROFILE_PREFIX, index)
    return "\n".join([
        "# Nightbase home Wi-Fi network, written once by the first-boot seed.",
        "[connection]",
        "id=%s" % name,
        "uuid=%s" % uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/skyctl-space/nightbase/" + name),
        "type=wifi",
        "interface-name=%s" % iface,
        "autoconnect=true",
        "autoconnect-priority=%d" % (100 - index),
        "",
        "[wifi]",
        "mode=infrastructure",
        "ssid=%s" % net["ssid"],
        "",
        "[wifi-security]",
        "key-mgmt=wpa-psk",
        "psk=%s" % net["psk"],
        "",
        "[ipv4]",
        "method=auto",
        "",
        "[ipv6]",
        "method=auto",
        "",
    ])


def install_firmware(box, firmware):
    installed = []
    for f in box.get("firmware", []):
        data = firmware.get(f["seed_name"])
        if data is None:
            if f["required"]:
                raise SeedError("required firmware %s is missing from the seed" % f["seed_name"])
            continue
        for target in f["install_as"]:
            write_atomic(path_of("/usr/lib/firmware/" + target), data, 0o644)
        entry = {"name": f["seed_name"], "for": f["for"], "sha256": hashlib.sha256(data).hexdigest()}
        if f.get("probe"):
            entry["probe"] = f["probe"]
        installed.append(entry)
    return installed


def apply_settings(s, box, runner, failed=None):
    """Apply each setting on its own: one that fails is logged and put in `failed`
    (a list of "name: reason"), and the others are still applied. Nothing here may
    stop the box from booting or from having Ethernet."""
    applied = []
    failed = failed if failed is not None else []

    def step(name, fn):
        try:
            fn()
            applied.append(name)
        except Exception as e:  # noqa: BLE001 - fail soft, whatever it was
            failed.append("%s: %s" % (name, e))
            log("seed setting %s not applied: %s" % (name, e))

    def hostname():
        name = s["hostname"]
        write_atomic(path_of("/etc/hostname"), name + "\n")
        hosts = path_of("/etc/hosts")
        lines = []
        if os.path.exists(hosts):
            with open(hosts) as f:
                lines = [l for l in f.read().splitlines() if not l.startswith("127.0.1.1")]
        lines.append("127.0.1.1\t%s" % name)
        write_atomic(hosts, "\n".join(lines) + "\n")
        runner.run(["hostname", name], check=False)

    def timezone():
        zone = path_of("/usr/share/zoneinfo/" + s["timezone"])
        if not os.path.exists(zone):
            raise RuntimeError("unknown time zone %s, kept UTC" % s["timezone"])
        lt = path_of("/etc/localtime")
        if os.path.lexists(lt):
            os.unlink(lt)
        os.symlink("/usr/share/zoneinfo/" + s["timezone"], lt)
        write_atomic(path_of("/etc/timezone"), s["timezone"] + "\n")

    def password():
        runner.run(["chpasswd", "--encrypted"], input="%s:%s\n" % (LOGIN_USER, login["password_hash"]))

    def authorized_keys():
        home = "/home/" + LOGIN_USER
        ssh_dir = path_of(home + "/.ssh")
        os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
        keys = path_of(home + "/.ssh/authorized_keys")
        write_atomic(keys, "\n".join(login["authorized_keys"]) + "\n", 0o600)
        try:
            pw = pwd.getpwnam(LOGIN_USER)
            if path_of("/") == "/":
                os.chown(ssh_dir, pw.pw_uid, pw.pw_gid)
                os.chown(keys, pw.pw_uid, pw.pw_gid)
        except KeyError:
            log("user %s does not exist; authorized_keys left owned by root" % LOGIN_USER)

    def hotspot():
        write_atomic(path_of(HOTSPOT_PROFILE), render_hotspot(s["hotspot"], box), 0o600)

    def wifi_networks():
        for i, net in enumerate(s["wifi"]["networks"], 1):
            write_atomic(path_of("%s/%s%d.nmconnection" % (WIFI_PROFILE_DIR, WIFI_PROFILE_PREFIX, i)), render_wifi_network(net, i, box), 0o600)

    def wifi_country():
        # wifi.country wins; hotspot.country is what older seeds carry.
        code = s.get("wifi", {}).get("country") or s.get("hotspot", {}).get("country")
        if code:
            write_atomic(path_of(COUNTRY_FILE), code + "\n")

    def boot_config():
        cfg = box["boot_config"]
        lines = ["# Nightbase: written by the first-boot seed; read by config.txt (include). Takes effect at the next boot."]
        choice = dict(cfg.get("defaults", {}))
        choice.update(s["boot"])
        for key, value in sorted(choice.items()):
            lines.extend(cfg["options"][key][value])
        write_atomic(path_of(cfg["file"]), "\n".join(lines) + "\n")

    def data_request():
        write_atomic(path_of(DATA_REQUEST), "requested by the seed\n")

    login = s.get("login", {})
    if "hostname" in s:
        step("hostname", hostname)
    if "timezone" in s:
        step("timezone", timezone)
    if "password_hash" in login:
        step("password", password)
    if login.get("authorized_keys"):
        step("authorized_keys", authorized_keys)
    if "hotspot" in s:
        step("hotspot", hotspot)
    if "wifi" in s or "country" in s.get("hotspot", {}):
        step("wifi country", wifi_country)
    if s.get("wifi", {}).get("networks"):
        step("wifi networks", wifi_networks)
    if s.get("boot"):
        step("boot-config (next boot)", boot_config)
    if s.get("data", {}).get("format"):
        step("data-format-request", data_request)
    return applied


def reprobe_devices(installed, runner=None):
    """Probe again, and only, the devices a just-installed firmware file is for, whose driver
    gave up for lack of the file (a device with no driver bound). Writing the address to the
    bus's drivers_probe asks the kernel to try the drivers again; nothing else is touched.
    Returns the addresses asked."""
    asked = []
    for f in installed:
        probe = f.get("probe")
        if not probe or probe.get("bus") != "pci":
            continue
        wanted = {i.lower() for i in probe["ids"]}
        base = path_of("/sys/bus/pci/devices")
        try:
            addrs = sorted(os.listdir(base))
        except OSError:
            addrs = []
        for addr in addrs:
            try:
                with open(os.path.join(base, addr, "vendor")) as fh:
                    vendor = fh.read().strip().lower()[2:]
                with open(os.path.join(base, addr, "device")) as fh:
                    device = fh.read().strip().lower()[2:]
            except OSError:
                continue
            if "%s:%s" % (vendor, device) not in wanted:
                continue
            if os.path.lexists(os.path.join(base, addr, "driver")):
                log("%s (%s:%s) already has a driver; left alone" % (addr, vendor, device))
                continue
            try:
                with open(path_of("/sys/bus/pci/drivers_probe"), "w") as fh:
                    fh.write(addr)
                asked.append(addr)
                log("%s (%s:%s) had no driver; probed again now that %s is installed" % (addr, vendor, device, f["name"]))
            except OSError as e:
                log("could not probe %s again: %s" % (addr, e))
    return asked


def present_firmware(box):
    """The firmware entries of box.json whose every file is installed now, in the shape
    reprobe_devices takes (name, for, probe). Files installed at an earlier boot count."""
    out = []
    for f in box.get("firmware", []):
        if not f.get("probe"):
            continue
        if all(os.path.exists(path_of("/usr/lib/firmware/" + t)) for t in f["install_as"]):
            out.append({"name": f["seed_name"], "for": f["for"], "probe": f["probe"]})
        else:
            log("%s: firmware %s is not installed; its device cannot be probed again" % (f["for"], f["seed_name"]))
    return out


def reprobe_boot(runner=None, box=None):
    """At every boot, after udev's coldplug: a device whose driver gave up because the
    firmware file was not visible at the first probe (the Renesas USB 3 controller probes
    from the initramfs, before the root partition's /lib/firmware) is probed again, now that
    the file is there. Idempotent: a device with a driver, and a box without the device,
    are left alone. Never fails the boot. Shares reprobe_devices with 'apply'."""
    runner = runner or Runner()
    try:
        box = box or load_box()
        entries = present_firmware(box)
        asked = reprobe_devices(entries, runner)
        for addr in asked:
            if os.path.lexists(path_of("/sys/bus/pci/devices/%s/driver" % addr)):
                log("%s: a driver is bound now" % addr)
                continue
            # The driver module may not be loaded at all: load it, and ask once more.
            log("%s: still no driver after the second probe; loading xhci_pci and asking once more" % addr)
            try:
                runner.run(["modprobe", "xhci_pci"], check=False)
                with open(path_of("/sys/bus/pci/drivers_probe"), "w") as fh:
                    fh.write(addr)
            except Exception as e:  # noqa: BLE001
                log("%s: last probe failed: %s" % (addr, e))
            else:
                log("%s: %s" % (addr, "a driver is bound" if os.path.lexists(path_of("/sys/bus/pci/devices/%s/driver" % addr)) else "STILL no driver (the controller may need a power cycle)"))
    except Exception as e:  # noqa: BLE001
        log("USB re-probe skipped: %s" % e)
    return 0


INITRAMFS_MARKER = STATE_DIR + "/initramfs-firmware.json"


def refresh_initramfs(runner=None, box=None):
    """Put the installed firmware into the initramfs (the hook /usr/share/initramfs-tools/hooks/
    nightbase-firmware copies it), so the driver's first probe, which runs from the initramfs,
    finds it. Only when the files changed since the last refresh. Never fails the boot."""
    runner = runner or Runner()
    try:
        box = box or load_box()
        digests = {}
        for f in box.get("firmware", []):
            for t in f["install_as"]:
                try:
                    with open(path_of("/usr/lib/firmware/" + t), "rb") as fh:
                        digests[t] = hashlib.sha256(fh.read()).hexdigest()
                except OSError:
                    pass
        if not digests:
            return 0
        try:
            with open(path_of(INITRAMFS_MARKER)) as fh:
                if json.load(fh) == digests:
                    return 0
        except (OSError, ValueError):
            pass
        log("firmware %s is not in the initramfs yet; update-initramfs -u" % ", ".join(sorted(digests)))
        rc, _ = runner.run(["update-initramfs", "-u"], check=False)
        if rc != 0:
            log("update-initramfs failed (%d); will try again at the next boot" % rc)
            return 0
        write_atomic(path_of(INITRAMFS_MARKER), json.dumps(digests, sort_keys=True) + "\n", 0o644)
        log("initramfs refreshed with the firmware")
    except Exception as e:  # noqa: BLE001
        log("initramfs not refreshed: %s" % e)
    return 0


def check_firmware(box):
    """Warn, in the log, about a firmware file the box wants that is not installed."""
    missing = []
    for f in box.get("firmware", []):
        for target in f["install_as"]:
            if not os.path.exists(path_of("/usr/lib/firmware/" + target)):
                missing.append((f, target))
                log("%s: firmware %s (%s) is not in /usr/lib/firmware%s" % (
                    "WARNING" if f["required"] else "warning", target, f["for"],
                    "" if f["required"] else " (optional; the %s hardware stays unusable without it)" % f["for"]))
    return missing


def reload_modules(installed, runner):
    for kind in sorted({f["for"] for f in installed if not f.get("probe")}):
        entry = MODULES_FOR.get(kind)
        if not entry:
            continue
        remove, load = entry
        if any(os.path.isdir(path_of("/sys/module/" + m)) for m in remove):
            for m in remove:
                runner.run(["modprobe", "-r", m], check=False)
            runner.run(["modprobe", load], check=False)


def retire_partition(dev, length, after_use, runner):
    """Overwrite the seed (it held a password hash and the hotspot key), then make it swap."""
    total = HEADER_SIZE + length
    with open(dev, "r+b") as f:
        left = total
        while left > 0:
            n = min(left, 1024 * 1024)
            f.write(b"\0" * n)
            left -= n
        f.flush()
        os.fsync(f.fileno())
    if after_use == "mkswap":
        runner.run(["mkswap", dev])
        _, unit = runner.run(["systemd-escape", "--path", "--suffix=swap", dev], check=False)
        if unit.strip():
            runner.run(["systemctl", "--no-block", "start", unit.strip()], check=False)


def wait_for(path, seconds):
    deadline = time.monotonic() + seconds
    while not os.path.exists(path):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.2)
    return True


# A seed result after which the service stops reading the partition: the seed was used (or
# there never was one). An "invalid" or "no-partition" result is read again at the next boot,
# so a seed written again, or a partition that appears later, is picked up without a re-flash.
FINAL_STATUSES = ("applied", "applied-with-errors", "none")


def already_done():
    try:
        with open(path_of(STATE_FILE)) as f:
            return json.load(f).get("status") in FINAL_STATUSES
    except (OSError, ValueError, AttributeError):
        return False


def find_seed_device(box, runner):
    """The seed partition without udev (the early unit runs before udev's coldplug): the
    by-partlabel link if it is there, else the kernel's own device nodes through blkid."""
    label = box["seed"]["partlabel"]
    link = path_of("/dev/disk/by-partlabel/" + label)
    if os.path.exists(link):
        return link
    try:
        _, out = runner.run(["blkid", "-t", "PARTLABEL=" + label, "-o", "device"], check=False)
    except OSError:
        return None
    for line in out.splitlines():
        if line.strip():
            return path_of(line.strip())
    return None


def early_firmware(runner=None, box=None):
    """Install only the firmware files, before udev's coldplug, so the first probe of the
    device finds them. Changes nothing else and leaves the seed for 'apply'. Never fails the boot."""
    runner = runner or Runner()
    if already_done():
        return 0
    box = box or load_box()
    dev = find_seed_device(box, runner)
    if not dev or not os.path.exists(dev):
        log("early firmware: no seed partition yet; 'apply' will look again")
        return 0
    try:
        with open(dev, "rb") as f:
            hdr = read_header(f)
            if hdr is None:
                return 0
            _, length, digest = hdr
            payload = read_payload(f, length, digest)
        content = unpack_members(payload, box)
        installed = install_firmware(box, content["firmware"])
    except Exception as e:  # noqa: BLE001
        log("early firmware not installed: %s" % e)
        return 0
    log("early firmware installed before udev coldplug: %s" % (", ".join(f["name"] for f in installed) or "none"))
    return 0


def apply(runner=None, box=None):
    runner = runner or Runner()
    if already_done():
        return 0
    box = box or load_box()
    dev_link = "/dev/disk/by-partlabel/" + box["seed"]["partlabel"]
    dev = path_of(dev_link)
    state = {"time": int(time.time()), "partition": dev_link}
    if not wait_for(dev, WAIT_FOR_DEVICE_S):
        state["status"] = "no-partition"
        log("no seed partition %s; nothing to apply" % dev_link)
        _save_state(state)
        return 0
    try:
        with open(dev, "rb") as f:
            hdr = read_header(f)
            if hdr is None:
                state["status"] = "none"
                log("no seed on %s; the box keeps its defaults (no hotspot, login locked)" % dev_link)
                _save_state(state)
                return 0
            _, length, digest = hdr
            payload = read_payload(f, length, digest)
        content = unpack_members(payload, box)
    except (SeedError, tarfile.TarError, OSError, ValueError, KeyError) as e:
        # Leave the partition as it is, so the installer can write the seed again.
        # The box still boots and Ethernet and SSH still come up (login stays locked).
        state["status"] = "invalid"
        state["error"] = str(e) or e.__class__.__name__
        log("seed refused: %s; the box keeps its defaults (Ethernet and SSH, login locked, no hotspot)" % state["error"])
        _save_state(state)
        return 1
    failed = []
    installed = []
    try:
        installed = install_firmware(box, content["firmware"])
    except Exception as e:  # noqa: BLE001
        failed.append("firmware: %s" % e)
        log("seed firmware not installed: %s" % e)
    applied = apply_settings(content["settings"], box, runner, failed)
    try:
        retire_partition(dev, length, box["seed"]["after_use"], runner)
    except Exception as e:  # noqa: BLE001
        failed.append("retire: %s" % e)
        log("seed partition not retired: %s" % e)
    try:
        reprobe_devices(installed, runner)
        reload_modules(installed, runner)
    except Exception as e:  # noqa: BLE001
        failed.append("modules: %s" % e)
        log("modules not reloaded: %s" % e)
    state.update({"status": "applied-with-errors" if failed else "applied", "firmware": installed, "settings": applied})
    if failed:
        state["failed"] = failed
    _save_state(state)
    log("seed applied: firmware %s; settings %s%s" % (", ".join(f["name"] for f in installed) or "none", ", ".join(applied) or "none", "; FAILED: " + "; ".join(failed) if failed else ""))
    return 0


def _save_state(state):
    try:
        write_atomic(path_of(STATE_FILE), json.dumps(state, indent=2, sort_keys=True) + "\n", 0o644)
    except OSError as e:  # never let a full or read-only disk stop the boot
        log("cannot save the seed state: %s" % e)


# -- making a seed (reference implementation for installers) ---------------------


def make(box, settings, firmware_dir=None):
    validate_settings(settings, box)
    members = [("settings.json", (json.dumps(settings, indent=2, sort_keys=True) + "\n").encode())]
    for f in box.get("firmware", []):
        p = os.path.join(firmware_dir, f["seed_name"]) if firmware_dir else None
        if p and os.path.isfile(p):
            with open(p, "rb") as fh:
                members.append(("firmware/" + f["seed_name"], fh.read()))
        elif f["required"]:
            raise SeedError("required firmware %s not found in %s" % (f["seed_name"], firmware_dir))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tf:
        for name, data in sorted(members):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o600
            info.mtime = 0
            tf.addfile(info, io.BytesIO(data))
    return pack(buf.getvalue())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nightbase-seed", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("apply")
    sub.add_parser("firmware")
    sub.add_parser("check")
    sub.add_parser("reprobe")
    sub.add_parser("initramfs")
    mk = sub.add_parser("make")
    mk.add_argument("--box", required=True)
    mk.add_argument("--settings", required=True)
    mk.add_argument("--firmware-dir")
    mk.add_argument("-o", "--output", required=True)
    sh = sub.add_parser("show")
    sh.add_argument("seed")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "apply":
            return apply()
        if args.cmd == "firmware":
            return early_firmware()
        if args.cmd == "reprobe":
            return reprobe_boot()
        if args.cmd == "initramfs":
            return refresh_initramfs()
        if args.cmd == "check":
            check_firmware(load_box())
            return 0
        if args.cmd == "make":
            with open(args.box) as f:
                box = json.load(f)
            with open(args.settings) as f:
                settings = json.load(f)
            data = make(box, settings, args.firmware_dir)
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            print("seed written: %s (%d bytes); it holds secrets, keep it private" % (args.output, len(data)))
            return 0
        with open(args.seed, "rb") as f:
            hdr = read_header(f)
            if hdr is None:
                print("no seed (magic not found)")
                return 1
            version, length, digest = hdr
            payload = read_payload(f, length, digest)
        print("seed format %d, payload %d bytes, sha256 %s" % (version, length, digest.hex()))
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as tf:
            for m in tf.getmembers():
                print("  %s (%d bytes)" % (m.name, m.size))
        return 0
    except SeedError as e:
        print("nightbase-seed: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
