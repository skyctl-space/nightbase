# SPDX-License-Identifier: MIT
"""The Raspberry Pi flavour: its boxes, config fragments, overlay, and the code paths it adds
(seed boot options and the USB firmware reload, growing the data partition). Against fakes;
nothing here has run on a real Raspberry Pi or ASIAIR Plus."""

import json
import os
import re
import sys
import unittest

import helpers
from fakes import FakeRoot, Recorder
from nightbase import data, seed

RPI = os.path.join(helpers.FLAVOURS, "rpi")
CM4 = os.path.join(RPI, "boxes", "asiair-plus-cm4")
PI = os.path.join(RPI, "boxes", "raspberry-pi")
SV = os.path.join(RPI, "boxes", "touptek-stellavita-cm4")


def box(path):
    with open(os.path.join(path, "box.json")) as f:
        return json.load(f)


def read(path):
    with open(path) as f:
        return f.read()


class BoxFiles(unittest.TestCase):
    def test_cm4_default_antenna_is_one_line_in_the_user_file_not_in_the_fragment(self):
        frag = read(os.path.join(CM4, "config.txt.fragment"))
        active = [l.strip() for l in frag.splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual([l for l in active if l.startswith("dtparam=ant")], [])
        self.assertIn("include nightbase-user.txt", active)
        cfg = box(CM4)["boot_config"]
        self.assertEqual(cfg["defaults"], {"antenna": "external"})
        self.assertEqual(cfg["options"]["antenna"]["internal"], ["dtparam=ant1"])
        self.assertEqual(cfg["options"]["antenna"]["external"], ["dtparam=ant2"])
        script = read(os.path.join(RPI, "build", "in-container.sh"))
        self.assertIn("boot_config.defaults", script)
        self.assertIn("nightbase-user.txt", script)

    def test_bluetooth_is_not_disabled_on_the_cm4(self):
        frag = read(os.path.join(CM4, "config.txt.fragment"))
        active = [l.strip() for l in frag.splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual([l for l in active if "disable-bt" in l], [])
        script = read(os.path.join(RPI, "build", "in-container.sh"))
        self.assertIn("bluetooth.service", script)
        self.assertIn("libnss-mdns", script)
        self.assertIn("mdns4_minimal", script)

    def test_the_image_build_brings_up_ethernet_without_a_seed_or_a_hotspot(self):
        script = read(os.path.join(RPI, "build", "in-container.sh"))
        self.assertIn("systemctl enable ssh.service NetworkManager.service avahi-daemon.service", script)
        self.assertIn("nightbase-ethernet.nmconnection", script)
        self.assertIn("chmod 0600", script)
        profile = script.split("<<'NMC'")[1].split("\nNMC")[0]
        self.assertIn("type=ethernet", profile)
        self.assertIn("method=auto", profile)
        self.assertNotIn("interface-name", profile)  # any wired port
        self.assertNotIn("wifi", profile)

    def test_both_boxes_share_one_layout(self):
        a, b = box(CM4), box(PI)
        self.assertEqual(a["image"], b["image"])
        self.assertEqual(a["partitions"], b["partitions"])
        self.assertEqual([p["role"] for p in a["image"]["partitions"]], ["boot", "root", "seed", "data"])
        self.assertTrue(a["data"]["grow_to_end"])
        self.assertEqual(a["flavour"], "rpi")

    def test_cm4_ports_and_what_can_dim(self):
        b = box(CM4)
        pins = {p["id"]: p["pin"] for p in b["power_outputs"]}
        self.assertEqual(pins, {"dc1": "GPIO12", "dc2": "GPIO13", "dc3": "GPIO26", "dc4": "GPIO18"})
        dim = {p["id"]: p["can_dim"] for p in b["power_outputs"]}
        self.assertEqual(dim, {"dc1": True, "dc2": True, "dc3": False, "dc4": True})
        for p in b["power_outputs"]:
            self.assertIn("unverified", p["notes"])
        self.assertEqual(b["buzzer"]["gpio"], 19)
        self.assertFalse(b["verified_on_hardware"])

    def test_12v_lines_are_driven_low_never_high(self):
        frag = read(os.path.join(CM4, "config.txt.fragment"))
        lines = [l for l in frag.splitlines() if l.startswith("gpio=")]
        self.assertEqual(len(lines), 1)
        pins, mode = lines[0][len("gpio="):].split("=")
        self.assertEqual(sorted(int(x) for x in pins.split(",")), [12, 13, 18, 26])
        self.assertIn("op", mode.split(","))
        self.assertIn("dl", mode.split(","))
        self.assertNotIn("dh", mode.split(","))
        self.assertNotIn("pu", mode.split(","))

    def test_overlay_matches_box_json(self):
        b = box(CM4)
        dts = read(os.path.join(CM4, "dts", "nightbase-asiair-plus.dts"))
        for p in b["power_outputs"]:
            node = p["of_node"].lstrip("/")
            m = re.search(r"%s \{.*?gpios = <&gpio (\d+) 0>;" % re.escape(node), dts, re.S)
            self.assertIsNotNone(m, node)
            self.assertEqual("GPIO" + m.group(1), p["pin"])
        self.assertIn('compatible = "pwm-gpio"', dts)
        # the buzzer's line is not claimed by the overlay
        self.assertNotIn("<&gpio 19", dts)

    def test_plain_pi_has_no_asiair_lines(self):
        frag = read(os.path.join(PI, "config.txt.fragment"))
        code = [l for l in frag.splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(code, [])
        b = box(PI)
        self.assertEqual(b["power_outputs"], [])
        self.assertNotIn("buzzer", b)
        self.assertEqual(b["firmware"], [])
        self.assertFalse(os.path.exists(os.path.join(PI, "dts")))

    def test_the_build_refuses_a_base_image_without_the_pi_5_boot_files(self):
        script = read(os.path.join(RPI, "build", "in-container.sh"))
        for name in ("kernel_2712.img", "initramfs_2712", "bcm2712-rpi-5-b.dtb", "auto_initramfs=1"):
            self.assertIn(name, script)
        self.assertIn("rpt-rpi-2712", read(os.path.join(RPI, "pins.env")))

    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib (Python 3.11 or later)")
    def test_boot_states_all_off(self):
        import tomllib
        with open(os.path.join(CM4, "files", "etc", "nightbase", "power", "power.toml"), "rb") as f:
            boot = tomllib.load(f)["boot"]
        self.assertEqual(boot, {"dc1": "off", "dc2": "off", "dc3": "off", "dc4": "off"})
        with open(os.path.join(PI, "files", "etc", "nightbase", "power", "power.toml"), "rb") as f:
            self.assertEqual(tomllib.load(f)["boot"], {})

    def test_the_renesas_firmware_comes_only_from_the_seed(self):
        fw = box(CM4)["firmware"]
        self.assertEqual([f["seed_name"] for f in fw], ["renesas_usb_fw.mem"])
        self.assertEqual(fw[0]["for"], "usb")
        self.assertFalse(fw[0]["required"])
        # and nothing in the tree carries it
        for dirpath, _, files in os.walk(helpers.REPO):
            if ".git" in dirpath.split(os.sep):
                continue
            for name in files:
                self.assertNotIn("renesas_usb_fw", name.lower())
                self.assertFalse(name.lower().endswith(".mem"), name)


class StellaVitaBox(unittest.TestCase):
    """The ToupTek StellaVita (original, CM4). Facts from open-astro's notes; never run on a unit."""

    def active(self, name):
        return [l.strip() for l in read(os.path.join(SV, name)).splitlines() if l.strip() and not l.startswith("#")]

    def test_ports_hub_and_buzzer_pins(self):
        b = box(SV)
        self.assertEqual({p["id"]: p["pin"] for p in b["power_outputs"]},
                         {"dc1": "GPIO18", "dc2": "GPIO10", "dc3": "GPIO17", "dc4": "GPIO4"})
        self.assertEqual({u["pin"] for u in b["usb_power"]}, {"GPIO9", "GPIO11"})
        self.assertEqual(b["buzzer"]["gpio"], 12)
        self.assertFalse(b["verified_on_hardware"])
        self.assertEqual(b["flavour"], "rpi")
        self.assertEqual(b["image"], box(CM4)["image"])
        for p in b["power_outputs"]:
            self.assertIn("unverified", p["notes"])
            # the hub's power lines are never offered as ports
            self.assertNotIn(p["pin"], ("GPIO9", "GPIO11"))
        self.assertEqual(b["install"]["method"], "rpiboot-usb-disk")
        self.assertTrue(b["install"]["requires_full_backup"])
        self.assertTrue(b["install"]["opens_case"])

    def test_12v_lines_low_and_hub_lines_high(self):
        gpio = {}
        for l in self.active("config.txt.fragment"):
            if l.startswith("gpio="):
                pins, mode = l[len("gpio="):].split("=")
                gpio[tuple(sorted(int(x) for x in pins.split(",")))] = mode.split(",")
        self.assertEqual(set(gpio), {(4, 10, 17, 18), (9, 11)})
        ports, hub = gpio[(4, 10, 17, 18)], gpio[(9, 11)]
        self.assertIn("dl", ports)
        self.assertNotIn("dh", ports)
        self.assertIn("dh", hub)
        self.assertNotIn("dl", hub)

    def test_host_mode_antenna_and_no_bluetooth_disable(self):
        act = self.active("config.txt.fragment")
        self.assertIn("dtoverlay=dwc2,dr_mode=host", act)
        # dwc2 only under [cm4], and the section ends before the include
        self.assertLess(act.index("[cm4]"), act.index("dtoverlay=dwc2,dr_mode=host"))
        self.assertEqual(act[-2:], ["[all]", "include nightbase-user.txt"])
        self.assertEqual([l for l in act if l.startswith("dtparam=ant") or "disable-bt" in l], [])
        self.assertEqual(box(SV)["boot_config"]["defaults"], {"antenna": "external"})

    def test_overlay_matches_box_json_and_leaves_hub_and_buzzer_alone(self):
        b = box(SV)
        dts = read(os.path.join(SV, "dts", "nightbase-touptek-stellavita.dts"))
        for p in b["power_outputs"]:
            node = p["of_node"].lstrip("/")
            m = re.search(r"%s \{.*?gpios = <&gpio (\d+) 0>;" % re.escape(node), dts, re.S)
            self.assertIsNotNone(m, node)
            self.assertEqual("GPIO" + m.group(1), p["pin"])
        for pin in (9, 11, 12):
            self.assertNotIn("<&gpio %d " % pin, dts)
        self.assertEqual(re.search(r"brcm,pins = <([^>]*)>", dts).group(1).split(), ["18", "10", "17", "4"])
        self.assertIn("dtoverlay=nightbase-touptek-stellavita", self.active("config.txt.fragment"))

    def test_boot_states_all_off(self):
        for rel in (("etc", "nightbase", "power", "power.toml"),):
            text = read(os.path.join(SV, "files", *rel))
            for port in ("dc1", "dc2", "dc3", "dc4"):
                self.assertIn('%s = "off"' % port, text)

    def test_the_renesas_firmware_comes_only_from_the_seed(self):
        fw = box(SV)["firmware"]
        self.assertEqual([f["seed_name"] for f in fw], ["renesas_usb_fw.mem"])
        self.assertFalse(fw[0]["required"])
        for dirpath, _, files in os.walk(SV):
            for name in files:
                self.assertNotIn("renesas_usb_fw", name.lower())
                self.assertFalse(name.lower().endswith(".mem"), name)

    def test_the_buzzer_is_a_plain_gpio_and_not_a_port(self):
        from nightbase import beep
        b = box(SV)
        self.assertEqual(beep.buzzer_gpio(b), 12)
        self.assertNotIn(12, beep.power_gpios(b))
        self.assertEqual(b["buzzer"]["kind"], "passive")


class SeedOnCm4(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot("asiair-plus-cm4")
        self.box = self.root.box

    def tearDown(self):
        self.root.close()

    def settings(self, **over):
        s = {"format": 1, "box": "asiair-plus-cm4", "hostname": "scope-2"}
        s.update(over)
        return s

    def test_antenna_option_is_written_for_the_next_boot(self):
        s = seed.validate_settings(self.settings(boot={"antenna": "external"}), self.box)
        applied = seed.apply_settings(s, self.box, Recorder())
        self.assertIn("boot-config (next boot)", applied)
        text = self.root.read("/boot/firmware/nightbase-user.txt")
        self.assertIn("dtparam=ant2", text.splitlines())
        self.assertNotIn("dtparam=ant1", text)

    def test_the_seed_rewrites_the_whole_file_so_there_is_one_antenna_line(self):
        self.root.write("/boot/firmware/nightbase-user.txt", "dtparam=ant2\n")
        s = seed.validate_settings(self.settings(boot={"antenna": "internal"}), self.box)
        seed.apply_settings(s, self.box, Recorder())
        lines = [l for l in self.root.read("/boot/firmware/nightbase-user.txt").splitlines() if l.startswith("dtparam=")]
        self.assertEqual(lines, ["dtparam=ant1"])

    def test_a_seed_with_other_boot_settings_keeps_the_default_antenna(self):
        box = json.loads(json.dumps(self.box))
        box["boot_config"]["options"]["other"] = {"on": ["dtparam=x=on"]}
        s = seed.validate_settings(self.settings(boot={"other": "on"}), box)
        seed.apply_settings(s, box, Recorder())
        lines = self.root.read("/boot/firmware/nightbase-user.txt").splitlines()
        self.assertIn("dtparam=ant2", lines)
        self.assertIn("dtparam=x=on", lines)

    def test_unknown_boot_options_and_values_are_refused(self):
        for bad in ({"antenna": "both"}, {"overclock": "yes"}, "x"):
            with self.assertRaises(seed.SeedError):
                seed.validate_settings(self.settings(boot=bad), self.box)

    def test_a_box_without_boot_options_refuses_any(self):
        other = FakeRoot("raspberry-pi")
        try:
            with self.assertRaises(seed.SeedError):
                seed.validate_settings({"format": 1, "box": "raspberry-pi", "boot": {"antenna": "external"}}, other.box)
        finally:
            other.close()

    def test_renesas_firmware_goes_to_the_firmware_folder_and_the_controller_is_probed_not_unloaded(self):
        blob = os.urandom(256)
        installed = seed.install_firmware(self.box, {"renesas_usb_fw.mem": blob})
        with open(self.root.p("/usr/lib/firmware/renesas_usb_fw.mem"), "rb") as f:
            self.assertEqual(f.read(), blob)
        os.makedirs(self.root.p("/sys/module/xhci_pci"))
        rec = Recorder()
        seed.reload_modules(installed, rec)
        self.assertEqual(rec.calls, [])  # a device with a "probe" entry is probed again by address, no module unload
        for f in installed:
            f.pop("probe")
        seed.reload_modules(installed, rec)  # the module path, for a firmware without one
        self.assertEqual(rec.calls, [["modprobe", "-r", "xhci_pci"], ["modprobe", "-r", "xhci_pci_renesas"], ["modprobe", "xhci_pci"]])

    def test_without_the_firmware_nothing_is_installed_or_reloaded(self):
        self.assertEqual(seed.install_firmware(self.box, {}), [])
        rec = Recorder()
        seed.reload_modules([], rec)
        self.assertEqual(rec.calls, [])

    def test_a_seed_member_for_another_box_firmware_is_refused(self):
        with self.assertRaises(seed.SeedError):
            seed.unpack_members(seed_payload({"firmware/fw_bcm43456c5_ag.bin": b"x", "settings.json": b"{}"}), self.box)


def seed_payload(members):
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tf:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


class GrowData(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot("asiair-plus-cm4")
        self.dev = os.path.realpath(self.root.write("/dev/mmcblk0p4", b""))
        os.makedirs(self.root.p("/dev/disk/by-partlabel"), exist_ok=True)
        os.symlink(self.dev, self.root.p("/dev/disk/by-partlabel/data"))
        self.root.write("/sys/class/block/mmcblk0p4/partition", "4\n")
        self.root.write("/proc/self/mounts", "/dev/mmcblk0p2 / ext4 rw 0 0\n%s /srv/data ext4 rw 0 0\n" % self.dev)

    def tearDown(self):
        self.root.close()

    def recorder(self, total=62333952, last=True, same_disk=True):
        # 32 GB disk; partitions as the image lays them out
        parts = "mmcblk0p1 part 8192 1048576\nmmcblk0p2 part 1056768 12582912\nmmcblk0p3 part 13639680 32768\nmmcblk0p4 part 13672448 524288\n"
        if not last:
            parts += "mmcblk0p5 part 14200000 2048\n"
        return Recorder({
            ("blkid", "-o", "value", "-s", "TYPE"): (0, "ext4\n"),
            ("blkid", "-o", "value", "-s", "LABEL"): (0, "data\n"),
            ("findmnt",): (0, "/dev/mmcblk0p2\n"),
            ("lsblk", "-ndo", "PKNAME", self.dev): (0, "mmcblk0\n"),
            ("lsblk", "-ndo", "PKNAME", "/dev/mmcblk0p2"): (0, ("mmcblk0" if same_disk else "sda") + "\n"),
            ("lsblk", "-bnro"): (0, "".join("%s %s %s %d\n" % ((l.split()[0], l.split()[1], l.split()[2], int(l.split()[3]) * 512)) for l in parts.splitlines())),
            ("blockdev", "--getsz"): (0, "%d\n" % total),
            ("systemd-escape",): (0, "srv-data.mount\n"),
        })

    def test_grows_the_last_partition_and_its_file_system_online(self):
        rec = self.recorder()
        self.assertEqual(data.setup(rec, self.root.box), 0)
        self.assertEqual(rec.ran("sgdisk"), [["sgdisk", "-e", "/dev/mmcblk0"]])
        self.assertEqual(rec.ran("sfdisk", "--no-reread"), [["sfdisk", "--no-reread", "-N", "4", "/dev/mmcblk0"]])
        self.assertEqual(rec.inputs[rec.calls.index(rec.ran("sfdisk", "--no-reread")[0])], ", +\n")
        self.assertEqual(rec.ran("resize2fs"), [["resize2fs", self.dev]])
        self.assertEqual(rec.ran("e2fsck"), [])  # mounted: no fsck
        self.assertEqual(rec.ran("mkfs.ext4"), [])

    def test_no_free_space_no_change(self):
        rec = self.recorder(total=14196224 + 34 + 100)
        data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("sgdisk"), [])
        self.assertEqual(rec.ran("resize2fs"), [])

    def test_not_the_last_partition_no_change(self):
        rec = self.recorder(last=False)
        data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("sfdisk", "--no-reread"), [])

    def test_another_disk_no_change(self):
        rec = self.recorder(same_disk=False)
        data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("sfdisk", "--no-reread"), [])

    def test_a_box_without_the_flag_never_grows(self):
        box = dict(self.root.box)
        box["data"] = {k: v for k, v in box["data"].items() if k != "grow_to_end"}
        rec = self.recorder()
        data.setup(rec, box)
        self.assertEqual(rec.ran("sfdisk", "--no-reread"), [])

    def test_not_a_nightbase_data_partition_is_left_alone(self):
        rec = self.recorder()
        rec.answers[("blkid", "-o", "value", "-s", "TYPE")] = (0, "vfat\n")
        data.setup(rec, self.root.box)
        self.assertEqual(rec.ran("sfdisk", "--no-reread"), [])


if __name__ == "__main__":
    unittest.main()
