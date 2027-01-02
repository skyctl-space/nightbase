# SPDX-License-Identifier: MIT
"""The first-boot seed against fake partitions and fake firmware. Never run on hardware.

The 'firmware' here is random bytes made at test time: no real firmware file
is, or may ever be, in this repository.
"""

import hashlib
import io
import json
import os
import stat
import tarfile
import tempfile
import unittest

import helpers  # noqa: F401
from fakes import FakeRoot, Recorder
from nightbase import seed

PART = "/dev/disk/by-partlabel/swap"
HASH = "$y$j9T$abcdefghijklmnopqrstu.$ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk0123"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleExampleExampleExampleExampleExam test"


def settings(**over):
    s = {
        "format": 1,
        "box": "asiair-plus-rk3568",
        "hostname": "scope-1",
        "login": {"password_hash": HASH, "authorized_keys": [KEY]},
        "hotspot": {"ssid": "Test Scope", "psk": "correct horse", "country": "ES", "band": "a", "channel": 36},
        "data": {"format": True},
    }
    s.update(over)
    return s


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()
        self.box = self.root.box
        self.fwdir = tempfile.mkdtemp(prefix="nightbase-fw-")
        self.fw = {}
        for f in self.box["firmware"]:
            data = os.urandom(512)
            self.fw[f["seed_name"]] = data
            with open(os.path.join(self.fwdir, f["seed_name"]), "wb") as fh:
                fh.write(data)

    def tearDown(self):
        self.root.close()
        for name in os.listdir(self.fwdir):
            os.unlink(os.path.join(self.fwdir, name))
        os.rmdir(self.fwdir)

    def write_partition(self, content, size=1024 * 1024):
        self.root.write(PART, content.ljust(size, b"\xaa"))

    def partition(self):
        with open(self.root.p(PART), "rb") as f:
            return f.read()

    def test_round_trip_installs_firmware_and_settings_then_retires_the_seed(self):
        blob = seed.make(self.box, settings(), self.fwdir)
        self.write_partition(blob)
        rec = Recorder({("systemd-escape",): (0, "dev-disk-by\\x2dpartlabel-swap.swap\n")})
        self.assertEqual(seed.apply(rec, self.box), 0)

        for f in self.box["firmware"]:
            for target in f["install_as"]:
                with open(self.root.p("/usr/lib/firmware/" + target), "rb") as fh:
                    self.assertEqual(fh.read(), self.fw[f["seed_name"]])

        self.assertEqual(self.root.read("/etc/hostname"), "scope-1\n")
        self.assertIn("127.0.1.1\tscope-1", self.root.read("/etc/hosts"))
        self.assertEqual(rec.ran("chpasswd", "--encrypted"), [["chpasswd", "--encrypted"]])
        self.assertIn("astro:" + HASH, [i for i in rec.inputs if i][0])
        self.assertEqual(self.root.read("/home/astro/.ssh/authorized_keys"), KEY + "\n")

        profile = self.root.p(seed.HOTSPOT_PROFILE)
        self.assertEqual(stat.S_IMODE(os.stat(profile).st_mode), 0o600)
        text = self.root.read(seed.HOTSPOT_PROFILE)
        self.assertIn("ssid=Test Scope", text)
        self.assertIn("psk=correct horse", text)
        self.assertIn("address1=10.42.0.1/24", text)
        self.assertIn("autoconnect=false", text)
        self.assertIn("interface-name=wlan0", text)
        self.assertEqual(self.root.read(seed.COUNTRY_FILE), "ES\n")
        self.assertTrue(self.root.exists(seed.DATA_REQUEST))

        # The seed held a password hash and the hotspot key: it is overwritten, then made swap.
        part = self.partition()
        self.assertEqual(part[: len(blob)], b"\0" * len(blob))
        self.assertEqual(rec.ran("mkswap"), [["mkswap", self.root.p(PART)]])
        self.assertEqual(rec.ran("systemctl"), [["systemctl", "--no-block", "start", "dev-disk-by\\x2dpartlabel-swap.swap"]])

        state = json.loads(self.root.read(seed.STATE_FILE))
        self.assertEqual(state["status"], "applied")
        self.assertNotIn(HASH, json.dumps(state))
        self.assertNotIn("correct horse", json.dumps(state))
        self.assertEqual(
            {f["name"]: f["sha256"] for f in state["firmware"]},
            {k: hashlib.sha256(v).hexdigest() for k, v in self.fw.items()},
        )

    def test_modules_already_loaded_are_reloaded_after_the_firmware_arrives(self):
        os.makedirs(self.root.p("/sys/module/brcmfmac"))
        self.write_partition(seed.make(self.box, settings(), self.fwdir))
        rec = Recorder()
        seed.apply(rec, self.box)
        self.assertIn(["modprobe", "-r", "brcmfmac"], rec.calls)
        self.assertIn(["modprobe", "brcmfmac"], rec.calls)
        self.assertNotIn(["modprobe", "hci_uart"], rec.calls)

    def test_no_seed_changes_nothing(self):
        self.write_partition(b"")
        before = self.partition()
        rec = Recorder()
        self.assertEqual(seed.apply(rec, self.box), 0)
        self.assertEqual(self.partition(), before)
        self.assertEqual(rec.calls, [])
        self.assertEqual(json.loads(self.root.read(seed.STATE_FILE))["status"], "none")
        self.assertFalse(self.root.exists(seed.HOTSPOT_PROFILE))

    def test_no_partition_at_all(self):
        old = seed.WAIT_FOR_DEVICE_S
        seed.WAIT_FOR_DEVICE_S = 0.1
        try:
            self.assertEqual(seed.apply(Recorder(), self.box), 0)
        finally:
            seed.WAIT_FOR_DEVICE_S = old
        self.assertEqual(json.loads(self.root.read(seed.STATE_FILE))["status"], "no-partition")

    def test_a_damaged_seed_is_refused_and_left_for_a_rewrite(self):
        blob = bytearray(seed.make(self.box, settings(), self.fwdir))
        blob[seed.HEADER_SIZE + 10] ^= 0xFF
        self.write_partition(bytes(blob))
        before = self.partition()
        rec = Recorder()
        self.assertEqual(seed.apply(rec, self.box), 1)
        self.assertEqual(self.partition(), before)
        self.assertEqual(rec.calls, [])
        state = json.loads(self.root.read(seed.STATE_FILE))
        self.assertEqual(state["status"], "invalid")
        self.assertIn("checksum", state["error"])

    def test_a_garbled_seed_is_refused_softly_not_with_a_crash(self):
        # a good checksum over something that is not a tar archive
        self.write_partition(seed.pack(b"this is not a tar archive" * 50))
        rec = Recorder()
        self.assertEqual(seed.apply(rec, self.box), 1)
        state = json.loads(self.root.read(seed.STATE_FILE))
        self.assertEqual(state["status"], "invalid")
        self.assertEqual(rec.calls, [])
        self.assertFalse(self.root.exists("/etc/hostname"))

    def test_one_failing_setting_does_not_stop_the_others(self):
        class Failing(Recorder):
            def run(self, argv, input=None, check=True):
                if argv[0] == "chpasswd":
                    raise RuntimeError("chpasswd failed (1): refused")
                return super().run(argv, input=input, check=check)

        self.write_partition(seed.make(self.box, settings(), self.fwdir))
        self.assertEqual(seed.apply(Failing(), self.box), 0)
        state = json.loads(self.root.read(seed.STATE_FILE))
        self.assertEqual(state["status"], "applied-with-errors")
        self.assertTrue(any(f.startswith("password") for f in state["failed"]))
        self.assertIn("hostname", state["settings"])
        self.assertIn("hotspot", state["settings"])
        self.assertEqual(self.root.read("/etc/hostname"), "scope-1\n")

    def test_a_failing_firmware_write_still_applies_the_settings(self):
        self.write_partition(seed.make(self.box, settings(), self.fwdir))
        old = seed.install_firmware
        seed.install_firmware = lambda box, fw: (_ for _ in ()).throw(OSError("disk full"))
        try:
            self.assertEqual(seed.apply(Recorder(), self.box), 0)
        finally:
            seed.install_firmware = old
        state = json.loads(self.root.read(seed.STATE_FILE))
        self.assertEqual(state["status"], "applied-with-errors")
        self.assertIn("hostname", state["settings"])

    def test_an_unwritable_state_file_does_not_crash(self):
        self.write_partition(b"")
        old = seed.write_atomic
        seed.write_atomic = lambda *a, **k: (_ for _ in ()).throw(OSError("read-only file system"))
        try:
            self.assertEqual(seed.apply(Recorder(), self.box), 0)
        finally:
            seed.write_atomic = old

    def test_an_invalid_seed_is_read_again_at_the_next_boot(self):
        blob = bytearray(seed.make(self.box, settings(), self.fwdir))
        good = bytes(blob)
        blob[seed.HEADER_SIZE + 10] ^= 0xFF
        self.write_partition(bytes(blob))
        self.assertEqual(seed.apply(Recorder(), self.box), 1)
        self.assertFalse(seed.already_done())
        self.write_partition(good)  # the installer writes it again
        self.assertEqual(seed.apply(Recorder(), self.box), 0)
        self.assertEqual(json.loads(self.root.read(seed.STATE_FILE))["status"], "applied")
        self.assertEqual(self.root.read("/etc/hostname"), "scope-1\n")

    def test_an_applied_or_absent_seed_is_not_read_again(self):
        for status in ("applied", "applied-with-errors", "none"):
            self.root.write(seed.STATE_FILE, json.dumps({"status": status}))
            rec = Recorder()
            self.assertTrue(seed.already_done(), status)
            self.assertEqual(seed.apply(rec, self.box), 0)
            self.assertEqual(rec.calls, [])
        for status in ("invalid", "no-partition"):
            self.root.write(seed.STATE_FILE, json.dumps({"status": status}))
            self.assertFalse(seed.already_done(), status)
        self.root.write(seed.STATE_FILE, "not json")
        self.assertFalse(seed.already_done())

    def test_the_service_has_no_condition_on_the_state_file(self):
        with open(os.path.join(helpers.REPO, "packages", "nightbase", "root", "usr", "lib", "systemd", "system", "nightbase-seed.service")) as f:
            unit = f.read()
        self.assertNotIn("ConditionPathExists=!/var/lib/nightbase/seed.json", unit)

    def test_a_seed_for_another_box_is_refused(self):
        with self.assertRaises(seed.SeedError):
            seed.make(self.box, settings(box="another-box"), self.fwdir)
        payload = self._tar({"settings.json": json.dumps(settings(box="another-box")).encode()})
        self.write_partition(seed.pack(payload))
        self.assertEqual(seed.apply(Recorder(), self.box), 1)

    def test_unexpected_members_are_refused(self):
        for name in ["etc/shadow", "../escape", "firmware/other.bin", "firmware/../../etc/passwd"]:
            payload = self._tar({"settings.json": json.dumps(settings()).encode(), name: b"x"})
            with self.assertRaises(seed.SeedError, msg=name):
                seed.unpack_members(payload, self.box)

    def test_links_and_directories_are_refused(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            info = tarfile.TarInfo("settings.json")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/shadow"
            tf.addfile(info)
        with self.assertRaises(seed.SeedError):
            seed.unpack_members(buf.getvalue(), self.box)

    def test_settings_validation(self):
        bad = [
            settings(login={"password_hash": "hunter22"}),
            settings(login={"password": "x"}),
            settings(hostname="Bad_Name"),
            settings(hotspot={"ssid": "x", "psk": "short", "country": "ES"}),
            settings(hotspot={"ssid": "x", "psk": "long enough", "country": "es"}),
            settings(hotspot={"ssid": "a\\b", "psk": "long enough", "country": "ES"}),
            settings(hotspot={"ssid": "x" * 33, "psk": "long enough", "country": "ES"}),
            settings(hotspot={"ssid": "x", "psk": "long enough", "country": "ES", "band": "6ghz"}),
            settings(data={"format": "yes"}),
            settings(wifi={"country": "cr"}),
            settings(wifi={"country": "CR", "x": 1}),
            settings(wifi={"country": "CR", "networks": []}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "short"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "Home"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "", "psk": "longenough"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "x" * 33, "psk": "longenough"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "a\\b", "psk": "longenough"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "1;2;3", "psk": "longenough"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "z" * 64}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "longenough", "hidden": True}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "longenough"}] * 2}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "A", "psk": "longenough"}, {"ssid": "B", "psk": "longenough"}]}),
            settings(wifi={"country": "CR", "networks": [{"ssid": "N%d" % i, "psk": "longenough"} for i in range(5)]}),
            settings(wifi={"networks": [{"ssid": "Home", "psk": "longenough"}]}),
            settings(extra=1),
            settings(format=2),
        ]
        for s in bad:
            with self.assertRaises(seed.SeedError, msg=json.dumps(s)):
                seed.validate_settings(s, self.box)
        minimal = {"format": 1, "box": "asiair-plus-rk3568"}
        self.assertEqual(seed.validate_settings(minimal, self.box), minimal)

    def apply_country(self, **over):
        s = {"format": 1, "box": "asiair-plus-rk3568"}
        s.update(over)
        self.write_partition(seed.make(self.box, s, None))
        self.assertEqual(seed.apply(Recorder(), self.box), 0)

    def test_wifi_country_is_written_without_a_hotspot(self):
        self.apply_country(wifi={"country": "CR"})
        self.assertEqual(self.root.read(seed.COUNTRY_FILE), "CR\n")
        self.assertFalse(self.root.exists(seed.HOTSPOT_PROFILE))

    def test_wifi_country_wins_over_the_hotspots_and_the_hotspot_may_omit_its_own(self):
        hs = {"ssid": "Test Scope", "psk": "correct horse", "country": "ES"}
        self.apply_country(wifi={"country": "CR"}, hotspot=hs)
        self.assertEqual(self.root.read(seed.COUNTRY_FILE), "CR\n")
        del hs["country"]
        seed.validate_settings({"format": 1, "box": "asiair-plus-rk3568", "wifi": {"country": "CR"}, "hotspot": hs}, self.box)
        with self.assertRaises(seed.SeedError):
            seed.validate_settings({"format": 1, "box": "asiair-plus-rk3568", "hotspot": hs}, self.box)

    def test_an_old_seed_with_only_the_hotspot_country_still_works(self):
        self.apply_country(hotspot={"ssid": "x", "psk": "long enough", "country": "ES"})
        self.assertEqual(self.root.read(seed.COUNTRY_FILE), "ES\n")

    def test_home_networks_become_private_autoconnect_profiles(self):
        nets = [{"ssid": "Home Net", "psk": "s3cret pass"}]
        self.apply_country(wifi={"country": "CR", "networks": nets})
        for i, net in enumerate(nets, 1):
            path = "%s/%s%d.nmconnection" % (seed.WIFI_PROFILE_DIR, seed.WIFI_PROFILE_PREFIX, i)
            text = self.root.read(path)
            self.assertIn("ssid=%s\n" % net["ssid"], text)
            self.assertIn("psk=%s\n" % net["psk"], text)
            self.assertIn("autoconnect=true", text)
            self.assertIn("mode=infrastructure", text)
            self.assertIn("autoconnect-priority=%d" % (100 - i), text)
            self.assertEqual(stat.S_IMODE(os.stat(self.root.p(path)).st_mode), 0o600)
        self.assertEqual(self.root.read(seed.COUNTRY_FILE), "CR\n")
        self.assertFalse(self.root.exists(seed.HOTSPOT_PROFILE))

    def test_more_than_one_home_network_is_refused_not_cut_to_one(self):
        two = [{"ssid": "A", "psk": "longenough"}, {"ssid": "B", "psk": "longenough"}]
        with self.assertRaises(seed.SeedError) as cm:
            seed.validate_settings(settings(wifi={"country": "CR", "networks": two}), self.box)
        self.assertIn("exactly one home network", str(cm.exception))
        self.assertNotIn("longenough", str(cm.exception))

    def test_home_networks_and_the_hotspot_live_side_by_side(self):
        hs = {"ssid": "Test Scope", "psk": "correct horse"}
        self.apply_country(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "longenough"}]}, hotspot=hs)
        self.assertTrue(self.root.exists(seed.HOTSPOT_PROFILE))
        self.assertIn("autoconnect=false", self.root.read(seed.HOTSPOT_PROFILE))
        self.assertTrue(self.root.exists(seed.WIFI_PROFILE_DIR + "/nightbase-wifi-1.nmconnection"))

    def test_the_key_is_never_logged_or_in_the_state_file(self):
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            self.apply_country(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "topsecretkey"}]})
            with self.assertRaises(seed.SeedError) as cm:
                seed.validate_settings(settings(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "topsecretkey\\"}]}), self.box)
        self.assertNotIn("topsecretkey", err.getvalue())
        self.assertNotIn("topsecretkey", str(cm.exception))
        self.assertNotIn("topsecretkey", self.root.read(seed.STATE_FILE))

    def test_the_partition_is_wiped_after_the_first_boot_with_a_key_in_it(self):
        self.apply_country(wifi={"country": "CR", "networks": [{"ssid": "Home", "psk": "topsecretkey"}]})
        self.assertNotIn(b"topsecretkey", self.partition())

    def test_a_minimal_seed_leaves_login_locked_and_no_hotspot(self):
        self.write_partition(seed.make(self.box, {"format": 1, "box": "asiair-plus-rk3568"}, None))
        rec = Recorder()
        self.assertEqual(seed.apply(rec, self.box), 0)
        self.assertEqual(rec.ran("chpasswd"), [])
        self.assertFalse(self.root.exists(seed.HOTSPOT_PROFILE))
        self.assertFalse(self.root.exists(seed.DATA_REQUEST))
        self.assertFalse(self.root.exists("/usr/lib/firmware/brcm"))

    def test_make_is_deterministic_and_show_lists_members(self):
        a = seed.make(self.box, settings(), self.fwdir)
        b = seed.make(self.box, settings(), self.fwdir)
        self.assertEqual(a, b)
        self.assertEqual(a[:16], seed.MAGIC)
        out = os.path.join(self.fwdir, "seed.bin")
        with open(out, "wb") as f:
            f.write(a)
        self.assertEqual(seed.main(["show", out]), 0)
        os.unlink(out)

    def test_header_refuses_other_versions(self):
        blob = bytearray(seed.make(self.box, settings(), self.fwdir))
        blob[16] = 2
        with self.assertRaises(seed.SeedError):
            seed.read_header(io.BytesIO(bytes(blob)))

    @staticmethod
    def _tar(members):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for name, data in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        return buf.getvalue()


if __name__ == "__main__":
    unittest.main()
