# SPDX-License-Identifier: MIT
"""The backup GPT header goes to the end of a bigger disk, once, before the data partition grows."""

import json
import unittest

import helpers  # noqa: F401
from fakes import FakeRoot, Recorder
from nightbase import data

TOTAL = 61071360  # sectors of a 31.3 GB eMMC


def table(lastlba, label="gpt"):
    return (0, json.dumps({"partitiontable": {"label": label, "lastlba": lastlba}}))


def rec(lastlba, over=None):
    answers = {
        ("findmnt",): (0, "/dev/mmcblk0p2\n"),
        ("lsblk", "-ndo", "PKNAME"): (0, "mmcblk0\n"),
        ("blockdev", "--getsz"): (0, "%d\n" % TOTAL),
        ("sfdisk", "-J"): table(lastlba),
    }
    answers.update(over or {})
    return Recorder(answers)


class BackupGpt(unittest.TestCase):
    def test_a_header_in_the_middle_is_moved_with_sgdisk(self):
        r = rec(14198750)  # the seen case: 14198783 != 61071359
        self.assertTrue(data.relocate_backup_gpt(r))
        self.assertEqual(r.ran("sgdisk"), [["sgdisk", "-e", "/dev/mmcblk0"]])
        self.assertEqual(r.ran("sfdisk", "--relocate"), [])

    def test_the_data_partition_names_the_disk_when_root_is_dev_root(self):
        r = rec(14198750, {("findmnt",): (0, "/dev/root\n"), ("lsblk", "-ndo", "PKNAME", "/dev/root"): (1, "")})
        self.assertTrue(data.relocate_backup_gpt(r, "/dev/mmcblk0p4"))
        self.assertEqual(r.ran("sgdisk"), [["sgdisk", "-e", "/dev/mmcblk0"]])

    def test_a_header_at_the_end_is_not_written(self):
        r = rec(TOTAL - 34)
        self.assertFalse(data.relocate_backup_gpt(r))
        self.assertEqual(r.ran("sgdisk"), [])
        self.assertEqual(r.ran("sfdisk", "--relocate"), [])

    def test_sfdisk_is_the_fallback(self):
        r = rec(14198750, {("sgdisk",): (1, "")})
        self.assertTrue(data.relocate_backup_gpt(r))
        self.assertEqual(r.ran("sfdisk", "--relocate"), [["sfdisk", "--relocate", "gpt-bak-std", "/dev/mmcblk0"]])

    def test_failure_is_soft_and_only_partx_follows_success(self):
        r = rec(14198750, {("sgdisk",): (1, ""), ("sfdisk", "--relocate"): (1, "")})
        self.assertFalse(data.relocate_backup_gpt(r))
        self.assertEqual(r.ran("partx"), [])
        self.assertFalse(data.relocate_backup_gpt(rec(1, {("sfdisk", "-J"): (1, "")})))
        self.assertFalse(data.relocate_backup_gpt(rec(1, {("sfdisk", "-J"): (0, "not json")})))

    def test_an_unknown_root_disk_or_a_dos_table_is_left_alone(self):
        r = rec(1, {("lsblk", "-ndo", "PKNAME"): (1, "")})
        self.assertFalse(data.relocate_backup_gpt(r))
        r = rec(1, {("sfdisk", "-J"): table(1, "dos")})
        self.assertFalse(data.relocate_backup_gpt(r))
        self.assertEqual(r.ran("sgdisk"), [])

    def test_it_runs_before_the_grow_and_only_where_the_box_grows(self):
        root = FakeRoot("asiair-plus-cm4")
        try:
            box = root.box
            self.assertTrue(box["data"].get("grow_to_end"))
            order = []
            old_r, old_g = data.relocate_backup_gpt, data.grow_to_end
            data.relocate_backup_gpt = lambda *a: order.append("relocate")
            data.grow_to_end = lambda *a: order.append("grow")
            try:
                root.write("/dev/disk/by-partlabel/" + box["data"]["partlabel"], b"")
                r = Recorder({("blkid", "-o", "value", "-s", "TYPE"): (0, box["data"]["filesystem"]),
                              ("blkid", "-o", "value", "-s", "LABEL"): (0, box["data"]["fs_label"])})
                data.setup(r, box)
            finally:
                data.relocate_backup_gpt, data.grow_to_end = old_r, old_g
            self.assertEqual(order, ["relocate", "grow"])
        finally:
            root.close()


if __name__ == "__main__":
    unittest.main()
