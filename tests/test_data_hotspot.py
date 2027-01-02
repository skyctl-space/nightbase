# SPDX-License-Identifier: MIT
"""Data partition and hotspot, against fakes. Never run on hardware."""

import os
import unittest

import helpers  # noqa: F401
from fakes import FakeRoot, Recorder
from nightbase import data, hotspot, seed

DATA_LINK = "/dev/disk/by-partlabel/asiair"


class DataTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()
        self.dev = os.path.realpath(self.root.write("/dev/mmcblk1p5", b""))
        os.makedirs(self.root.p("/dev/disk/by-partlabel"), exist_ok=True)
        os.symlink(self.dev, self.root.p(DATA_LINK))
        self.root.write("/proc/self/mounts", "/dev/mmcblk1p7 / ext4 rw 0 0\n")

    def tearDown(self):
        self.root.close()

    def recorder(self, fs_type="vfat", label="", same_disk=True, root_dev="/dev/mmcblk1p7"):
        return Recorder({
            ("blkid", "-o", "value", "-s", "TYPE"): (0, fs_type + "\n"),
            ("blkid", "-o", "value", "-s", "LABEL"): (0, label + "\n"),
            ("findmnt",): (0, root_dev + "\n"),
            ("lsblk", "-ndo", "PKNAME", self.dev): (0, "mmcblk1\n"),
            ("lsblk", "-ndo", "PKNAME", root_dev): (0, ("mmcblk1" if same_disk else "sda") + "\n"),
            ("systemd-escape",): (0, "srv-data.mount\n"),
        })

    def test_never_formats_without_a_request(self):
        rec = self.recorder()
        self.assertEqual(data.setup(rec, self.root.box), 0)
        self.assertEqual(rec.ran("mkfs.ext4"), [])
        self.assertEqual(rec.ran("systemctl"), [])

    def test_formats_when_the_seed_asked_then_mounts(self):
        self.root.write(seed.DATA_REQUEST, "x")
        rec = self.recorder()
        self.assertEqual(data.setup(rec, self.root.box), 0)
        self.assertEqual(rec.ran("mkfs.ext4"), [["mkfs.ext4", "-F", "-q", "-L", "data", "-m", "0", self.dev]])
        self.assertEqual(rec.ran("systemctl"), [["systemctl", "start", "srv-data.mount"]])
        self.assertFalse(self.root.exists(seed.DATA_REQUEST))

    def test_an_existing_data_file_system_is_never_formatted_again(self):
        self.root.write(seed.DATA_REQUEST, "x")
        rec = self.recorder(fs_type="ext4", label="data")
        self.assertEqual(data.setup(rec, self.root.box), 0)
        self.assertEqual(rec.ran("mkfs.ext4"), [])
        self.assertEqual(rec.ran("systemctl"), [["systemctl", "start", "srv-data.mount"]])
        self.assertFalse(self.root.exists(seed.DATA_REQUEST))

    def test_refuses_a_partition_on_another_disk_and_drops_the_request(self):
        self.root.write(seed.DATA_REQUEST, "x")
        rec = self.recorder(same_disk=False)
        with self.assertRaises(data.DataError):
            data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("mkfs.ext4"), [])
        self.assertFalse(self.root.exists(seed.DATA_REQUEST))

    def test_refuses_a_mounted_partition(self):
        self.root.write(seed.DATA_REQUEST, "x")
        self.root.write("/proc/self/mounts", "/dev/mmcblk1p7 / ext4 rw 0 0\n%s /media/x vfat rw 0 0\n" % self.dev)
        rec = self.recorder()
        with self.assertRaises(data.DataError):
            data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("mkfs.ext4"), [])

    def test_refuses_the_root_file_system(self):
        self.root.write(seed.DATA_REQUEST, "x")
        rec = self.recorder(root_dev=self.dev)
        with self.assertRaises(data.DataError):
            data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("mkfs.ext4"), [])

    def test_a_failing_grow_still_mounts_and_a_failing_tool_does_not_crash(self):
        link = os.path.join(self.root.dir, "dev/disk/by-partlabel/asiair")
        rec = self.recorder(fs_type="ext4", label="data")
        old = data.grow_to_end
        data.grow_to_end = lambda *a: (_ for _ in ()).throw(RuntimeError("sgdisk failed (4): boom"))
        try:
            box = dict(self.root.box)
            box["data"] = dict(box["data"], grow_to_end=True)
            self.assertEqual(data.setup(rec, box), 0)
        finally:
            data.grow_to_end = old
        self.assertEqual(rec.ran("systemctl"), [["systemctl", "start", "srv-data.mount"]])
        self.assertTrue(os.path.islink(link))


class HotspotTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()

    def tearDown(self):
        self.root.close()

    def test_no_profile_no_hotspot(self):
        rec = Recorder()
        self.assertEqual(hotspot.run(rec, self.root.box), 0)
        self.assertEqual(rec.calls, [])
        self.assertEqual(rec.execs, [])

    def test_switch_off(self):
        self.root.write(seed.HOTSPOT_PROFILE, "x")
        for value in ("false\n", "no", "0", "OFF"):
            self.root.write(hotspot.SWITCH, value)
            rec = Recorder()
            hotspot.run(rec, self.root.box)
            self.assertEqual(rec.execs, [], value)
        self.root.write(hotspot.SWITCH, "true\n")
        self.assertTrue(hotspot.enabled())
        os.unlink(self.root.p(hotspot.SWITCH))
        self.assertTrue(hotspot.enabled())

    def test_up_then_dhcp_without_routing(self):
        self.root.write(seed.HOTSPOT_PROFILE, "x")
        self.root.write(seed.COUNTRY_FILE, "ES\n")
        rec = Recorder()
        hotspot.run(rec, self.root.box)
        self.assertEqual(rec.calls, [["iw", "reg", "set", "ES"], ["rfkill", "unblock", "wifi"], ["nmcli", "connection", "up", "nightbase-hotspot"]])
        argv = rec.execs[0]
        self.assertEqual(argv[0], "dnsmasq")
        self.assertIn("--interface=wlan0", argv)
        self.assertIn("--port=0", argv)  # no DNS server
        self.assertIn("--dhcp-option=option:router", argv)  # empty: no default route
        self.assertIn("--dhcp-option=option:dns-server", argv)

    def test_a_hotspot_that_cannot_start_fails_soft_and_never_runs_dhcp(self):
        class NoRadio(Recorder):
            def run(self, argv, input=None, check=True):
                if argv[:3] == ["nmcli", "connection", "up"]:
                    raise RuntimeError("nmcli failed (10): no Wi-Fi device found")
                return super().run(argv, input=input, check=check)

        self.root.write(seed.HOTSPOT_PROFILE, "x")
        rec = NoRadio()
        self.assertEqual(hotspot.run(rec, self.root.box), 1)  # the service retries; eth0 is untouched
        self.assertEqual(rec.execs, [])
        self.assertEqual([c for c in rec.calls if c[0] not in ("rfkill", "iw", "nmcli")], [])

    def test_a_connected_home_network_keeps_the_radio_and_no_hotspot_starts(self):
        self.root.write(seed.HOTSPOT_PROFILE, "x")
        self.root.write(seed.WIFI_PROFILE_DIR + "/nightbase-wifi-1.nmconnection", "x")
        rec = Recorder({("nmcli", "-t", "-f", "DEVICE,STATE", "device"): (0, "eth0:connected\nwlan0:connected\n")})
        self.assertEqual(hotspot.run(rec, self.root.box), 0)
        self.assertEqual(rec.ran("nmcli", "connection"), [])
        self.assertEqual(rec.execs, [])

    def test_no_home_network_in_range_falls_back_to_the_hotspot(self):
        self.root.write(seed.HOTSPOT_PROFILE, "x")
        self.root.write(seed.WIFI_PROFILE_DIR + "/nightbase-wifi-1.nmconnection", "x")
        old = hotspot.HOME_WAIT_S
        hotspot.HOME_WAIT_S = 0
        try:
            rec = Recorder({("nmcli", "-t", "-f", "DEVICE,STATE", "device"): (0, "eth0:connected\nwlan0:disconnected\n")})
            hotspot.run(rec, self.root.box)
        finally:
            hotspot.HOME_WAIT_S = old
        self.assertEqual(rec.ran("nmcli", "connection"), [["nmcli", "connection", "up", "nightbase-hotspot"]])
        self.assertEqual(len(rec.execs), 1)

    def test_the_wait_polls_until_the_home_network_joins(self):
        answers = iter(["wlan0:disconnected\n", "wlan0:connecting\n", "wlan0:connected\n"])

        class Slow(Recorder):
            def run(self, argv, input=None, check=True):
                return 0, next(answers)

        naps = []
        self.assertTrue(hotspot.wait_for_home(Slow(), "wlan0", 45, sleep=naps.append))
        self.assertEqual(len(naps), 2)


if __name__ == "__main__":
    unittest.main()
