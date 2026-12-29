# SPDX-License-Identifier: MIT
"""Removable drives, against fakes (udevadm, lsblk, findmnt and systemd-mount answered from a table).
Never run on hardware."""

import os
import re
import unittest

import helpers
from fakes import FakeRoot, Recorder
from nightbase import media

PKG = os.path.join(helpers.REPO, "packages", "nightbase", "root")


def read(path):
    with open(os.path.join(PKG, path)) as f:
        return f.read()


def props(fs="exfat", label="CARD", usage="filesystem", uuid="1234-ABCD", **extra):
    d = {"ID_FS_USAGE": usage, "ID_FS_TYPE": fs, "ID_FS_LABEL": label, "ID_FS_UUID": uuid}
    d.update(extra)
    return "\n".join("%s=%s" % kv for kv in d.items()) + "\n"


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()
        self.root.write("/dev/sda1", b"")
        self.root.write("/proc/self/mounts", "/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/mmcblk0p7 /srv/data ext4 rw 0 0\n")

    def tearDown(self):
        self.root.close()

    def rec(self, p=None, disk="sda", root_src="/dev/mmcblk0p2", root_disk="mmcblk0", mount_code=0):
        answers = {
            ("udevadm", "info"): (0, p if p is not None else props()),
            ("findmnt",): (0, root_src + "\n"),
            ("lsblk", "-ndo", "PKNAME", "/dev/sda1"): (0, disk + "\n"),
            ("lsblk", "-ndo", "PKNAME", root_src): (0, root_disk + "\n"),
            ("systemd-mount",): (mount_code, ""),
        }
        return Recorder(answers)

    def mount(self, rec, ids=(1000, 46)):
        return media.add("sda1", rec, ids)

    def test_a_card_is_mounted_under_media_astro_with_its_label(self):
        rec = self.rec()
        self.assertEqual(self.mount(rec), "/media/astro/CARD")
        cmd = rec.ran("systemd-mount")[0]
        self.assertEqual(cmd[-2:], ["/dev/sda1", "/media/astro/CARD"])
        self.assertIn("--type=exfat", cmd)
        self.assertIn("--fsck=no", cmd, "systemd-mount checks the file system first unless told not to")
        opts = next(c for c in cmd if c.startswith("--options=")).split("=", 1)[1].split(",")
        for o in ("nosuid", "nodev", "noatime", "uid=1000", "gid=46", "umask=0002", "rw"):
            self.assertIn(o, opts)
        self.assertTrue(os.path.isdir(self.root.p("/media/astro/CARD")))

    def test_vfat_flushes_and_ext4_keeps_its_own_owners(self):
        t, o = media.options_for("vfat", 1000, 46)
        self.assertEqual(t, "vfat")
        self.assertIn("flush", o.split(","))
        t, o = media.options_for("ext4", 1000, 46)
        self.assertEqual(t, "ext4")
        self.assertFalse(any(x.startswith(("uid=", "gid=", "umask=")) for x in o.split(",")))
        self.assertEqual(media.options_for("ntfs", None, None)[0], "ntfs3")

    def test_nothing_runs_fsck_or_formats(self):
        rec = self.rec()
        self.mount(rec)
        for c in rec.calls:
            self.assertFalse(re.match(r"(fsck|mkfs|mke2fs|wipefs|sgdisk|sfdisk)", os.path.basename(c[0])), c)

    def test_a_label_that_is_taken_gets_a_number(self):
        self.root.write("/proc/self/mounts", "/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/sdb1 /media/astro/CARD exfat rw 0 0\n")
        self.assertEqual(self.mount(self.rec()), "/media/astro/CARD1")

    def test_an_empty_leftover_folder_is_reused_a_full_one_is_not(self):
        os.makedirs(self.root.p("/media/astro/CARD"))
        self.assertEqual(self.mount(self.rec()), "/media/astro/CARD")
        self.root.write("/media/astro/OTHER/x", "x")
        self.assertEqual(media.choose_mountpoint("/media/astro/OTHER", set()), "/media/astro/OTHER1")

    def test_a_label_with_slashes_or_nothing_is_made_safe(self):
        self.assertEqual(media.clean_label("../etc/x", "f"), "_etc_x")
        self.assertEqual(media.clean_label("", "1234-ABCD"), "1234-ABCD")
        self.assertEqual(media.clean_label("My Card (2)", "f"), "My Card (2)")
        self.assertNotIn("/", media.clean_label("a/b\x00c", "f"))
        self.assertLessEqual(len(media.clean_label("x" * 200, "f")), 40)
        rec = self.rec(props(label=""))
        self.assertEqual(self.mount(rec), "/media/astro/1234-ABCD")

    def test_the_disk_of_the_root_file_system_is_never_mounted(self):
        rec = self.rec(disk="mmcblk0")
        self.assertIsNone(self.mount(rec))
        self.assertEqual(rec.ran("systemd-mount"), [])

    def test_a_whole_disk_root_is_compared_as_itself(self):
        self.root.write("/dev/sda", b"")
        rec = Recorder({("udevadm", "info"): (0, props()), ("findmnt",): (0, "/dev/sda2\n"),
                        ("lsblk", "-ndo", "PKNAME", "/dev/sda1"): (0, "sda\n"), ("lsblk", "-ndo", "PKNAME", "/dev/sda2"): (0, "sda\n")})
        self.assertIsNone(self.mount(rec))

    def test_when_the_root_disk_is_unknown_nothing_is_mounted(self):
        for src in ("/dev/root", "overlay", ""):
            rec = self.rec(root_src=src)
            self.assertIsNone(self.mount(rec), src)
            self.assertEqual(rec.ran("systemd-mount"), [])

    def test_only_plain_known_file_systems(self):
        for p in (props(usage="raid"), props(usage="other", fs="LVM2_member"), props(fs="crypto_LUKS", usage="crypto"),
                  props(fs="swap", usage="other"), props(fs="iso9660"), props(usage="")):
            rec = self.rec(p)
            self.assertIsNone(self.mount(rec), p)
            self.assertEqual(rec.ran("systemd-mount"), [])

    def test_a_property_can_opt_a_device_out(self):
        for extra in ({"NIGHTBASE_MEDIA_IGNORE": "1"}, {"UDISKS_IGNORE": "1"}):
            rec = self.rec(props(**extra))
            self.assertIsNone(self.mount(rec))

    def test_a_device_that_is_already_mounted_is_left_alone(self):
        self.root.write("/proc/self/mounts", "/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/sda1 /mnt/x vfat rw 0 0\n")
        rec = self.rec()
        self.assertIsNone(self.mount(rec))
        self.assertEqual(rec.ran("systemd-mount"), [])

    def test_a_drive_that_will_not_mount_read_write_is_mounted_read_only(self):
        rec = self.rec()
        calls = iter([1, 0])
        rec.run_real = rec.run

        def run(argv, input=None, check=True):
            if argv[0] == "systemd-mount":
                rec.calls.append(list(argv))
                return next(calls), ""
            return rec.run_real(argv, input, check)
        rec.run = run
        self.assertEqual(self.mount(rec), "/media/astro/CARD")
        mounts = rec.ran("systemd-mount")
        self.assertEqual(len(mounts), 2)
        self.assertTrue(any(c.startswith("--options=") and c.endswith(",ro") for c in mounts[1]))

    def test_a_drive_that_will_not_mount_at_all_leaves_no_folder(self):
        rec = self.rec(mount_code=1)
        with self.assertRaises(media.MediaError):
            self.mount(rec)
        self.assertFalse(os.path.exists(self.root.p("/media/astro/CARD")))

    def test_bad_names_are_refused(self):
        for n in ("../sda1", "sda1; reboot", "", "-x"):
            with self.assertRaises(media.MediaError):
                media.add(n, self.rec())

    def test_removal_detaches_a_left_over_mount_and_the_empty_folder(self):
        self.root.write("/proc/self/mounts", "/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/sda1 /media/astro/CARD exfat rw 0 0\n/dev/sdb1 /media/astro/B exfat rw 0 0\n")
        os.makedirs(self.root.p("/media/astro/GONE"))
        self.root.write("/media/astro/KEEP/file", "x")
        rec = Recorder()
        done = media.remove("sda1", rec)
        self.assertEqual(rec.ran("umount"), [["umount", "--lazy", "/media/astro/CARD"]])
        self.assertIn("/media/astro/GONE", done)
        self.assertFalse(os.path.exists(self.root.p("/media/astro/GONE")))
        self.assertTrue(os.path.exists(self.root.p("/media/astro/KEEP/file")), "a folder with files is never removed")


class PackageFiles(unittest.TestCase):
    def test_the_rule_starts_the_unit_on_add_only(self):
        rules = read("usr/lib/udev/rules.d/90-nightbase-media.rules")
        self.assertRegex(rules, r'ACTION=="add".*SYSTEMD_WANTS\}\+="nightbase-media@%k\.service"')
        self.assertNotIn('ACTION=="change"', rules)
        self.assertIn("nightbase-media-remove@%k.service", rules)
        self.assertRegex(rules, r'KERNEL=="loop\*.*dm-\*.*md\*')
        self.assertIn("mmcblk*boot*", rules)

    def test_the_units_and_the_script_agree(self):
        u = read("usr/lib/systemd/system/nightbase-media@.service")
        self.assertIn("ExecStart=/usr/sbin/nightbase-media add %I", u)
        self.assertIn("BindsTo=dev-%i.device", u)
        r = read("usr/lib/systemd/system/nightbase-media-remove@.service")
        self.assertIn("ExecStart=/usr/sbin/nightbase-media remove %I", r)
        self.assertTrue(os.access(os.path.join(PKG, "usr/sbin/nightbase-media"), os.X_OK))

    def test_the_polkit_rule_allows_only_stopping_media_mounts_for_plugdev(self):
        rule = read("usr/share/polkit-1/rules.d/50-nightbase-media.rules")
        self.assertIn("org.freedesktop.systemd1.manage-units", rule)
        self.assertIn('"stop"', rule)
        self.assertIn("media-astro-", rule)
        self.assertIn('isInGroup("plugdev")', rule)
        self.assertNotIn("YES", rule.replace("polkit.Result.YES", ""))

    def test_media_folder_is_made_at_boot_and_the_base_recommends_polkit(self):
        self.assertIn("d /media/astro 0755 root root -", read("usr/lib/tmpfiles.d/nightbase.conf"))
        with open(os.path.join(PKG, "..", "control")) as f:
            self.assertIn("polkitd", f.read())

    def test_both_flavours_check_the_rule_and_install_polkit(self):
        for path in ("flavours/rockchip/build/customize.sh", "flavours/rpi/build/in-container.sh"):
            with open(os.path.join(helpers.REPO, path)) as f:
                s = f.read()
            self.assertIn("udevadm verify /usr/lib/udev/rules.d/90-nightbase-media.rules", s, path)
        with open(os.path.join(helpers.REPO, "flavours/rockchip/build/packages-base.txt")) as f:
            self.assertIn("polkitd", f.read().split())
        with open(os.path.join(helpers.REPO, "flavours/rpi/build/in-container.sh")) as f:
            self.assertIn("python3-libgpiod polkitd", f.read())


if __name__ == "__main__":
    unittest.main()
