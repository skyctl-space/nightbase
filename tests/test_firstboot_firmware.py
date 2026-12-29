# SPDX-License-Identifier: MIT
"""The USB 3 firmware must be in place before udev's first probe of the controller, and a
controller that failed anyway is probed again, alone. Mocked sysfs; never run on hardware."""

import os
import re
import tempfile
import unittest

import helpers
from fakes import FakeRoot, Recorder
from nightbase import seed

UNITS = os.path.join(helpers.REPO, "packages", "nightbase", "root", "usr", "lib", "systemd", "system")
FW = "renesas_usb_fw.mem"


def unit(name):
    """{key: [values]} of a unit file, every space separated word of a dependency key apart."""
    out = {}
    with open(os.path.join(UNITS, name)) as f:
        for line in f:
            m = re.match(r"^([A-Za-z]+)=(.*)$", line.strip())
            if m:
                out.setdefault(m.group(1), []).extend(m.group(2).split() if m.group(1) in ("After", "Before", "Wants", "Requires") else [m.group(2)])
    return out


class UnitOrdering(unittest.TestCase):
    def test_the_firmware_unit_runs_before_udev_coldplug(self):
        u = unit("nightbase-seed-firmware.service")
        self.assertEqual(u["DefaultDependencies"], ["no"])
        self.assertIn("systemd-udev-trigger.service", u["Before"])
        self.assertIn("systemd-remount-fs.service", u["After"])
        self.assertIn("/usr/sbin/nightbase-seed firmware", u["ExecStart"])

    def test_no_cycle_with_udev(self):
        u = unit("nightbase-seed-firmware.service")
        for later in ("systemd-udev-trigger.service", "systemd-udevd.service", "local-fs.target", "local-fs-pre.target"):
            self.assertNotIn(later, u["After"], later)
        self.assertNotIn("network.target", u.get("After", []))

    def test_the_main_seed_unit_still_runs_after_udev_and_before_the_network(self):
        u = unit("nightbase-seed.service")
        self.assertIn("systemd-udev-trigger.service", u["After"])
        self.assertIn("NetworkManager.service", u["Before"])
        self.assertTrue(any("nightbase-seed check" in x for x in u["ExecStartPost"]))

    def test_it_is_enabled_by_the_package_and_checked_in_the_builds(self):
        with open(os.path.join(helpers.REPO, "packages", "nightbase", "postinst")) as f:
            self.assertIn("nightbase-seed-firmware.service", f.read())
        for p in ("flavours/rpi/build/in-container.sh", "flavours/rockchip/build/customize.sh"):
            with open(os.path.join(helpers.REPO, p)) as f:
                self.assertIn("nightbase-seed-firmware.service", f.read(), p)


class CM4(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot("asiair-plus-cm4")
        self.box = self.root.box
        self.fwdir = tempfile.mkdtemp(prefix="nightbase-fw-")
        self.data = os.urandom(300)
        with open(os.path.join(self.fwdir, FW), "wb") as f:
            f.write(self.data)

    def tearDown(self):
        self.root.close()

    def partition(self, path="/dev/disk/by-partlabel/seed"):
        blob = seed.make(self.box, {"format": 1, "box": self.box["id"]}, self.fwdir)
        self.root.write(path, blob.ljust(1024 * 1024, b"\xaa"))

    def pci(self, addr, vendor, device, bound):
        d = self.root.p("/sys/bus/pci/devices/" + addr)
        os.makedirs(d, exist_ok=True)
        for n, v in (("vendor", "0x" + vendor), ("device", "0x" + device)):
            with open(os.path.join(d, n), "w") as f:
                f.write(v + "\n")
        if bound:
            os.makedirs(self.root.p("/sys/bus/pci/drivers/xhci-pci-renesas"), exist_ok=True)
            os.symlink(self.root.p("/sys/bus/pci/drivers/xhci-pci-renesas"), os.path.join(d, "driver"))
        with open(self.root.p("/sys/bus/pci/drivers_probe"), "w"):
            pass

    def probed(self):
        with open(self.root.p("/sys/bus/pci/drivers_probe")) as f:
            return f.read()

    def installed(self):
        return self.root.exists("/usr/lib/firmware/" + FW)

    def test_the_firmware_is_installed_early_and_nothing_else_changes(self):
        self.partition()
        rec = Recorder()
        self.assertEqual(seed.early_firmware(rec, self.box), 0)
        self.assertTrue(self.installed())
        self.assertEqual(rec.calls, [])
        self.assertFalse(self.root.exists(seed.STATE_FILE))
        # the seed is left for 'apply'
        self.assertEqual(seed.apply(Recorder(), self.box), 0)

    def test_the_early_unit_finds_the_partition_without_udev_links(self):
        self.partition("/dev/mmcblk0p3")
        rec = Recorder({("blkid",): (0, self.root.p("/dev/mmcblk0p3").replace(self.root.dir, "") + "\n")})
        seed.early_firmware(rec, self.box)
        self.assertEqual(rec.calls[0][:3], ["blkid", "-t", "PARTLABEL=seed"])
        self.assertTrue(self.installed())

    def test_no_partition_or_a_bad_seed_never_fails_the_boot(self):
        self.assertEqual(seed.early_firmware(Recorder(), self.box), 0)
        self.root.write("/dev/disk/by-partlabel/seed", b"garbage" * 100)
        self.assertEqual(seed.early_firmware(Recorder(), self.box), 0)
        self.assertFalse(self.installed())

    def test_nothing_is_read_once_the_seed_was_used(self):
        self.root.write(seed.STATE_FILE, '{"status": "applied"}')
        self.partition()
        seed.early_firmware(Recorder(), self.box)
        self.assertFalse(self.installed())

    def test_a_controller_without_a_driver_is_probed_again_and_only_it(self):
        self.pci("0000:01:00.0", "1912", "0014", bound=False)
        self.pci("0000:00:00.0", "14e4", "2711", bound=False)  # another device with no driver
        self.partition()
        rec = Recorder()
        seed.apply(rec, self.box)
        self.assertEqual(self.probed(), "0000:01:00.0")
        self.assertNotIn(["modprobe", "-r", "xhci_pci"], rec.calls)  # no module reload for it

    def test_a_controller_that_already_works_is_left_alone(self):
        self.pci("0000:01:00.0", "1912", "0014", bound=True)
        self.partition()
        rec = Recorder()
        seed.apply(rec, self.box)
        self.assertEqual(self.probed(), "")
        self.assertEqual([c for c in rec.calls if c[0] == "modprobe"], [])

    def test_no_such_controller_is_not_an_error(self):
        self.partition()
        self.assertEqual(seed.apply(Recorder(), self.box), 0)

    def test_the_boot_check_warns_when_the_file_is_missing(self):
        import io
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            missing = seed.check_firmware(self.box)
        self.assertEqual([t for _, t in missing], [FW])
        self.assertIn(FW, err.getvalue())
        self.assertIn("not in /usr/lib/firmware", err.getvalue())
        self.root.write("/usr/lib/firmware/" + FW, b"x")
        self.assertEqual(seed.check_firmware(self.box), [])

    def test_the_probe_ids_in_box_json_are_the_renesas_ones(self):
        f = self.box["firmware"][0]
        self.assertEqual(f["probe"], {"bus": "pci", "ids": ["1912:0014", "1912:0015"]})


class EveryBoot(CM4):
    """Second and later boots: the seed is used up, the file is on the root partition, and the
    driver probed (from the initramfs) before it could see it."""

    def done(self):
        self.root.write(seed.STATE_FILE, '{"status": "applied"}')

    def test_a_failed_probe_is_probed_again_at_every_boot(self):
        self.done()
        self.root.write("/usr/lib/firmware/" + FW, b"x")
        self.pci("0000:01:00.0", "1912", "0014", bound=False)
        self.assertEqual(seed.reprobe_boot(Recorder(), self.box), 0)
        self.assertEqual(self.probed(), "0000:01:00.0")

    def test_a_bound_controller_is_left_alone(self):
        self.done()
        self.root.write("/usr/lib/firmware/" + FW, b"x")
        self.pci("0000:01:00.0", "1912", "0015", bound=True)
        rec = Recorder()
        seed.reprobe_boot(rec, self.box)
        self.assertEqual(self.probed(), "")
        self.assertEqual(rec.calls, [])

    def test_without_the_file_it_logs_and_does_nothing(self):
        import io
        import contextlib
        self.pci("0000:01:00.0", "1912", "0014", bound=False)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(seed.reprobe_boot(Recorder(), self.box), 0)
        self.assertEqual(self.probed(), "")
        self.assertIn(FW + " is not installed", err.getvalue())

    def test_another_box_does_nothing(self):
        other = FakeRoot("asiair-plus-rk3568")
        try:
            os.makedirs(other.p("/sys/bus/pci/devices/0000:01:00.0"), exist_ok=True)
            rec = Recorder()
            self.assertEqual(seed.reprobe_boot(rec, other.box), 0)
            self.assertEqual(rec.calls, [])
        finally:
            other.close()
            os.environ["NIGHTBASE_ROOT"] = self.root.dir

    def test_no_such_device_is_fine(self):
        self.root.write("/usr/lib/firmware/" + FW, b"x")
        self.assertEqual(seed.reprobe_boot(Recorder(), self.box), 0)

    def test_the_initramfs_is_refreshed_once_per_change(self):
        self.root.write("/usr/lib/firmware/" + FW, b"one")
        rec = Recorder()
        seed.refresh_initramfs(rec, self.box)
        self.assertEqual(rec.ran("update-initramfs"), [["update-initramfs", "-u"]])
        seed.refresh_initramfs(rec, self.box)
        self.assertEqual(len(rec.ran("update-initramfs")), 1)
        self.root.write("/usr/lib/firmware/" + FW, b"two")
        seed.refresh_initramfs(rec, self.box)
        self.assertEqual(len(rec.ran("update-initramfs")), 2)

    def test_a_failed_initramfs_update_is_tried_again_next_boot(self):
        self.root.write("/usr/lib/firmware/" + FW, b"one")
        rec = Recorder({("update-initramfs",): (1, "")})
        seed.refresh_initramfs(rec, self.box)
        self.assertFalse(self.root.exists(seed.INITRAMFS_MARKER))

    def test_no_firmware_no_initramfs_update(self):
        rec = Recorder()
        seed.refresh_initramfs(rec, self.box)
        self.assertEqual(rec.calls, [])

    def test_units_hook_and_ordering(self):
        u = unit("nightbase-usb-reprobe.service")
        for a in ("systemd-udev-trigger.service", "local-fs.target", "nightbase-seed.service"):
            self.assertIn(a, u["After"])
        self.assertIn("sysinit.target", u["Before"])
        self.assertIn("/usr/sbin/nightbase-seed reprobe", u["ExecStart"][0])
        hook = os.path.join(helpers.REPO, "packages", "nightbase", "root", "usr", "share", "initramfs-tools", "hooks", "nightbase-firmware")
        self.assertTrue(os.access(hook, os.X_OK))
        with open(hook) as f:
            self.assertIn(FW, f.read())
        with open(os.path.join(helpers.REPO, "packages", "nightbase", "postinst")) as f:
            pi = f.read()
        self.assertIn("nightbase-usb-reprobe.service", pi)
        self.assertIn("nightbase-initramfs-firmware.service", pi)


if __name__ == "__main__":
    unittest.main()
