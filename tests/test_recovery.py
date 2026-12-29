# SPDX-License-Identifier: MIT
"""SSH key recovery from the boot partition and the Bluetooth unblock, against fakes.
Never run on hardware."""

import os
import stat
import unittest

import helpers  # noqa: F401
from fakes import FakeRoot, Recorder
from nightbase import radio, sshkeys

KEY1 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleExampleExampleExampleExampleExam one@host"
KEY2 = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQExampleExampleExampleExample two@host"
AUTH = "/home/astro/.ssh/authorized_keys"


class SshRecovery(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot("asiair-plus-cm4")
        self.root.write("/etc/shadow", "root:*:1:0:99999:7:::\nastro:!:1:0:99999:7:::\n")

    def tearDown(self):
        self.root.close()

    def test_valid_lines_are_added_invalid_skipped_and_the_file_removed(self):
        self.root.write(sshkeys.KEYS_FILE, "# my keys\n%s\nnot a key\n\n%s\nssh-ed25519 short\n" % (KEY1, KEY2))
        rec = Recorder()
        self.assertEqual(sshkeys.run(rec), 0)
        self.assertEqual(self.root.read(AUTH).splitlines(), [KEY1, KEY2])
        self.assertEqual(stat.S_IMODE(os.stat(self.root.p(AUTH)).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.root.p("/home/astro/.ssh")).st_mode), 0o700)
        self.assertFalse(self.root.exists(sshkeys.KEYS_FILE))
        # key login only: the locked account becomes "no password", never a password
        self.assertEqual(rec.ran("usermod"), [["usermod", "-p", "*", "astro"]])

    def test_existing_keys_are_kept_and_nothing_is_duplicated(self):
        self.root.write(AUTH, KEY1 + "\n", 0o600)
        self.root.write(sshkeys.KEYS_FILE, "%s\n%s\n" % (KEY1, KEY2))
        sshkeys.run(Recorder())
        self.assertEqual(self.root.read(AUTH).splitlines(), [KEY1, KEY2])

    def test_a_real_password_is_never_touched(self):
        self.root.write("/etc/shadow", "astro:$y$j9T$abcdefghijklmnopqrstu.$ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk0123:1:0:99999:7:::\n")
        self.root.write(sshkeys.KEYS_FILE, KEY1 + "\n")
        rec = Recorder()
        sshkeys.run(rec)
        self.assertEqual(rec.ran("usermod"), [])

    def test_no_file_does_nothing(self):
        rec = Recorder()
        self.assertEqual(sshkeys.run(rec), 0)
        self.assertEqual(rec.calls, [])
        self.assertFalse(self.root.exists(AUTH))

    def test_a_file_with_no_valid_key_adds_nothing_and_is_removed(self):
        self.root.write(sshkeys.KEYS_FILE, "hello\nworld\n")
        rec = Recorder()
        self.assertEqual(sshkeys.run(rec), 0)
        self.assertFalse(self.root.exists(AUTH))
        self.assertEqual(rec.ran("usermod"), [])
        self.assertFalse(self.root.exists(sshkeys.KEYS_FILE))

    def test_it_runs_again_at_a_later_boot_when_a_new_file_is_put_there(self):
        self.root.write(sshkeys.KEYS_FILE, KEY1 + "\n")
        sshkeys.run(Recorder())
        self.root.write(sshkeys.KEYS_FILE, KEY2 + "\n")
        sshkeys.run(Recorder())
        self.assertEqual(self.root.read(AUTH).splitlines(), [KEY1, KEY2])

    def test_failures_are_soft(self):
        self.root.write(sshkeys.KEYS_FILE, KEY1 + "\n")
        old = sshkeys.write_atomic
        sshkeys.write_atomic = lambda *a, **k: (_ for _ in ()).throw(OSError("read-only file system"))
        try:
            self.assertEqual(sshkeys.run(Recorder()), 0)
        finally:
            sshkeys.write_atomic = old
        self.assertTrue(self.root.exists(sshkeys.KEYS_FILE))  # kept, so the next boot tries again
        self.root.write(sshkeys.KEYS_FILE, "x" * (sshkeys.MAX_BYTES + 10))
        self.assertEqual(sshkeys.run(Recorder()), 0)

    def test_a_directory_in_place_of_the_file_is_ignored(self):
        os.makedirs(self.root.p(sshkeys.KEYS_FILE))
        self.assertEqual(sshkeys.run(Recorder()), 0)


class RadioTests(unittest.TestCase):
    def test_bluetooth_is_unblocked_on_boxes_that_have_it(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            rec = Recorder()
            self.assertEqual(radio.run(rec, root.box), 0)
            self.assertEqual(rec.calls, [["rfkill", "unblock", "bluetooth"]])
        finally:
            root.close()

    def test_nothing_on_a_box_without_bluetooth(self):
        rec = Recorder()
        box = {"radio": {"wifi_interface": "wlan0"}}
        self.assertEqual(radio.run(rec, box), 0)
        self.assertEqual(rec.calls, [])

    def test_a_failing_rfkill_is_soft(self):
        class Boom(Recorder):
            def run(self, argv, input=None, check=True):
                raise OSError("rfkill: not found")

        self.assertEqual(radio.run(Boom(), {"radio": {"bluetooth_chip": "x"}}), 0)
        self.assertEqual(Recorder().calls, [])
        class Fails(Recorder):
            def run(self, argv, input=None, check=True):
                return 1, ""

        self.assertEqual(radio.run(Fails(), {"radio": {"bluetooth_chip": "x"}}), 0)

    def test_wifi_stays_blocked_without_a_country(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            rec = Recorder()
            radio.run(rec, {"radio": {"bluetooth_chip": "x", "wifi_interface": "wlan0"}})
            self.assertNotIn(["rfkill", "unblock", "wifi"], rec.calls)
            self.assertEqual(rec.calls, [["rfkill", "unblock", "bluetooth"]])
        finally:
            root.close()

    def test_wifi_is_unblocked_with_a_country_even_when_the_hotspot_is_off(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write("/etc/nightbase/network.d/country", "US\n")
            root.write("/etc/nightbase/network.d/hotspot.enabled", "false\n")
            rec = Recorder()
            self.assertEqual(radio.run(rec, {"radio": {"wifi_interface": "wlan0"}}), 0)
            self.assertEqual(rec.calls, [["iw", "reg", "set", "US"], ["rfkill", "unblock", "wifi"]])
        finally:
            root.close()

    STATE = "/var/lib/NetworkManager/NetworkManager.state"

    def test_a_country_sets_networkmanagers_wifi_switch_on_before_it_starts(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write("/etc/nightbase/network.d/country", "US\n")
            root.write(self.STATE, "[main]\nNetworkingEnabled=true\nWirelessEnabled=false\nWWANEnabled=true\n")
            radio.run(Recorder(), {"radio": {"wifi_interface": "wlan0"}})
            self.assertEqual(root.read(self.STATE), "[main]\nNetworkingEnabled=true\nWirelessEnabled=true\nWWANEnabled=true\n")
        finally:
            root.close()

    def test_the_state_file_is_created_or_completed(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write("/etc/nightbase/network.d/country", "US\n")
            radio.run(Recorder(), {"radio": {"wifi_interface": "wlan0"}})
            self.assertEqual(root.read(self.STATE), "[main]\nWirelessEnabled=true\n")
            root.write(self.STATE, "[main]\nNetworkingEnabled=true\n[device]\nx=1\n")
            radio.run(Recorder(), {"radio": {"wifi_interface": "wlan0"}})
            self.assertEqual(root.read(self.STATE), "[main]\nNetworkingEnabled=true\nWirelessEnabled=true\n[device]\nx=1\n")
        finally:
            root.close()

    def test_without_a_country_the_state_file_is_not_touched(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write(self.STATE, "[main]\nWirelessEnabled=false\n")
            radio.run(Recorder(), {"radio": {"wifi_interface": "wlan0"}})
            self.assertEqual(root.read(self.STATE), "[main]\nWirelessEnabled=false\n")
            self.assertEqual(radio.late(Recorder()), 0)
        finally:
            root.close()

    def test_late_switches_the_radio_on_with_a_country(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write("/etc/nightbase/network.d/country", "US\n")
            rec = Recorder()
            self.assertEqual(radio.late(rec), 0)
            self.assertEqual(rec.calls[-1], ["nmcli", "radio", "wifi", "on"])
            self.assertIn(["rfkill", "unblock", "wifi"], rec.calls)
        finally:
            root.close()

    def test_late_does_nothing_without_a_country_and_fails_soft(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            rec = Recorder()
            self.assertEqual(radio.late(rec), 0)
            self.assertEqual(rec.calls, [])
            root.write("/etc/nightbase/network.d/country", "US\n")

            class Boom(Recorder):
                def run(self, argv, input=None, check=True):
                    raise OSError("nmcli: not found")

            self.assertEqual(radio.late(Boom()), 0)
        finally:
            root.close()

    def test_the_services_are_ordered_around_networkmanager(self):
        units = os.path.join(helpers.REPO, "packages", "nightbase", "root", "usr", "lib", "systemd", "system")
        early = open(os.path.join(units, "nightbase-radio.service")).read()
        late = open(os.path.join(units, "nightbase-radio-late.service")).read()
        self.assertRegex(early, r"(?m)^Before=.*NetworkManager\.service")
        self.assertRegex(late, r"(?m)^After=.*NetworkManager\.service")
        self.assertIn("nightbase-radio-late.service", open(os.path.join(helpers.REPO, "packages", "nightbase", "postinst")).read())

    def test_the_image_bakes_no_wifi_off_state(self):
        script = open(os.path.join(helpers.REPO, "flavours", "rpi", "build", "in-container.sh")).read()
        self.assertIn('rm -f "$R"/var/lib/NetworkManager/NetworkManager.state', script)
        self.assertIn("WirelessEnabled", script)
        self.assertNotIn("radio wifi off", script)

    def test_a_malformed_country_is_not_used(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write("/etc/nightbase/network.d/country", "usa; reboot\n")
            rec = Recorder()
            radio.run(rec, {"radio": {"wifi_interface": "wlan0"}})
            self.assertEqual(rec.calls, [])
        finally:
            root.close()

    def test_a_failing_wifi_unblock_is_soft(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            root.write("/etc/nightbase/network.d/country", "ES\n")

            class Boom(Recorder):
                def run(self, argv, input=None, check=True):
                    raise OSError("iw: not found")

            self.assertEqual(radio.run(Boom(), {"radio": {"bluetooth_chip": "x"}}), 0)
        finally:
            root.close()


if __name__ == "__main__":
    unittest.main()
