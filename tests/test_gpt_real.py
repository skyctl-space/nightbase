# SPDX-License-Identifier: MIT
"""The real sgdisk and sfdisk on a sparse file: an image written to a bigger disk (the CM4 case).

The disk is a file. The runner only swaps the device name for the file, so the tools that are
run are the ones the box runs; nothing needs root or a loop device. Skipped where sgdisk or
sfdisk is missing (the Mac).
"""

import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

import helpers  # noqa: F401
from nightbase import data

SS = 512
SMALL = 100 * 2048   # the image's own disk, in sectors
BIG = 400 * 2048     # the eMMC
DATA = "/dev/fakedisk4"


def tools():
    return shutil.which("sgdisk") and shutil.which("sfdisk")


class FileDisk:
    """Runs commands with /dev/fakedisk replaced by the file; answers the root-disk questions."""

    def __init__(self, path):
        self.path = path

    def run(self, argv, input=None, check=True):
        if argv[0] == "findmnt":
            return 0, "/dev/root\n"  # as a kernel started with root=PARTUUID may answer
        if argv[0] == "lsblk" and "PKNAME" in argv:
            if "/dev/root" in argv:
                return 1, ""
            return 0, "fakedisk\n"
        if argv[0] == "blockdev":
            return 0, "%d\n" % (os.path.getsize(self.path) // SS)
        if argv[0] == "partx":
            return 0, ""
        argv = [self.path if a == "/dev/fakedisk" else a for a in argv]
        r = subprocess.run(argv, input=input, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise RuntimeError("%s failed: %s" % (argv[0], r.stderr))
        return r.returncode, r.stdout


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, check=True, **kw).stdout


def break_like_beta1(path):
    """Primary header says the alternate is at the old end and the backup is gone from the end,
    while the last partition runs past it: what the kernel saw on the box."""
    with open(path, "r+b") as f:
        f.seek(SS)
        h = bytearray(f.read(92))
        struct.pack_into("<Q", h, 32, SMALL - 1)         # alternate LBA
        struct.pack_into("<Q", h, 48, SMALL - 34)        # last usable LBA
        struct.pack_into("<I", h, 16, 0)
        struct.pack_into("<I", h, 16, zlib.crc32(bytes(h)) & 0xFFFFFFFF)
        f.seek(SS)
        f.write(bytes(h))
        f.seek((BIG - 33) * SS)
        f.write(b"\0" * (33 * SS))


@unittest.skipUnless(tools(), "needs sgdisk and sfdisk")
class RealTables(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="nightbase-gpt-")
        self.img = os.path.join(self.dir, "disk.img")
        with open(self.img, "wb") as f:
            f.truncate(SMALL * SS)
        sh("sgdisk", "-o", self.img)
        sh("sgdisk", "-n1:2048:+10M", "-n2:0:+20M", "-n3:0:+8M", "-n4:0:+10M", self.img)
        with open(self.img, "r+b") as f:
            f.truncate(BIG * SS)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def last_sector_is_backup_header(self):
        with open(self.img, "rb") as f:
            f.seek((BIG - 1) * SS)
            return f.read(8) == b"EFI PART"

    def lastlba(self):
        return json.loads(sh("sfdisk", "-J", self.img))["partitiontable"]["lastlba"]

    def verify(self):
        r = subprocess.run(["sgdisk", "-v", self.img], capture_output=True, text=True)
        return r.stdout

    def test_the_image_alone_on_a_bigger_disk_is_moved_once(self):
        self.assertFalse(self.last_sector_is_backup_header())
        d = FileDisk(self.img)
        self.assertTrue(data.relocate_backup_gpt(d, DATA))
        self.assertTrue(self.last_sector_is_backup_header())
        self.assertEqual(self.lastlba(), BIG - 34)
        self.assertIn("No problems found", self.verify())
        sh("sfdisk", "--verify", self.img)
        self.assertFalse(data.relocate_backup_gpt(d, DATA))  # a second boot writes nothing

    def test_the_beta1_state_is_repaired_and_the_grow_after_it_stays_valid(self):
        d = FileDisk(self.img)
        data.relocate_backup_gpt(d, DATA)  # a good table first, then break it as the box was
        d.run(["sfdisk", "--no-reread", "-N", "4", "/dev/fakedisk"], input=", +\n")
        break_like_beta1(self.img)
        self.assertNotEqual(self.lastlba(), BIG - 34)
        self.assertTrue(data.relocate_backup_gpt(d, DATA))
        self.assertTrue(self.last_sector_is_backup_header())
        self.assertEqual(self.lastlba(), BIG - 34)
        self.assertIn("No problems found", self.verify())
        sh("sfdisk", "--verify", self.img)
        self.assertFalse(data.relocate_backup_gpt(d, DATA))

    def test_the_grow_sequence_ends_valid(self):
        d = FileDisk(self.img)
        data.relocate_backup_gpt(d, DATA)
        d.run(["sfdisk", "--no-reread", "-N", "4", "/dev/fakedisk"], input=", +\n")
        self.assertTrue(self.last_sector_is_backup_header())
        self.assertIn("No problems found", self.verify())
        out = json.loads(sh("sfdisk", "-J", self.img))["partitiontable"]
        self.assertEqual(out["partitions"][-1]["start"] + out["partitions"][-1]["size"], BIG - 33)


if __name__ == "__main__":
    unittest.main()
