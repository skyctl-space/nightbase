# SPDX-License-Identifier: MIT
"""nightbase-box against a fake boot partition. Never run on hardware."""

import json
import os
import stat
import unittest

import helpers
from fakes import FakeRoot
from nightbase import boxcmd

BOOT = "/boot/firmware/nightbase-user.txt"
START = "# Nightbase: options chosen in the seed or written here.\n# one line\ndtparam=ant2\n"


class CM4(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot("asiair-plus-cm4")
        self.root.write(BOOT, START, 0o644)

    def tearDown(self):
        self.root.close()

    def run_verb(self, verb):
        return boxcmd.main([verb])

    def test_internal_and_back_changes_only_the_antenna_line(self):
        self.root.write(BOOT, "# keep me\ndtparam=ant2\ngpu_mem=16\n# and me\n")
        self.assertEqual(self.run_verb("antenna-internal"), 0)
        self.assertEqual(self.root.read(BOOT), "# keep me\ndtparam=ant1\ngpu_mem=16\n# and me\n")
        self.assertEqual(self.run_verb("antenna-external"), 0)
        self.assertEqual(self.root.read(BOOT), "# keep me\ndtparam=ant2\ngpu_mem=16\n# and me\n")

    def test_the_same_choice_again_changes_nothing(self):
        before = self.root.read(BOOT)
        self.assertEqual(self.run_verb("antenna-external"), 0)
        self.assertEqual(self.root.read(BOOT), before)

    def test_two_antenna_lines_become_one_and_a_missing_one_is_added(self):
        self.root.write(BOOT, "dtparam=ant1\nx=1\ndtparam=ant2\n")
        self.assertEqual(self.run_verb("antenna-internal"), 0)
        self.assertEqual(self.root.read(BOOT), "dtparam=ant1\nx=1\n")
        self.root.write(BOOT, "x=1\n")
        self.assertEqual(self.run_verb("antenna-external"), 0)
        self.assertEqual(self.root.read(BOOT), "x=1\ndtparam=ant2\n")

    def test_a_missing_file_is_created_and_no_temporary_file_stays(self):
        os.unlink(self.root.p(BOOT))
        self.assertEqual(self.run_verb("antenna-internal"), 0)
        self.assertEqual(self.root.read(BOOT), "dtparam=ant1\n")
        self.assertEqual(os.listdir(os.path.dirname(self.root.p(BOOT))), ["nightbase-user.txt"])

    def test_the_file_mode_is_kept(self):
        os.chmod(self.root.p(BOOT), 0o600)
        self.run_verb("antenna-internal")
        self.assertEqual(stat.S_IMODE(os.stat(self.root.p(BOOT)).st_mode), 0o600)

    def test_configured_reads_the_file_and_falls_back_to_the_default(self):
        box = self.root.box
        self.assertEqual(boxcmd.configured(box), "external")
        self.root.write(BOOT, "dtparam=ant1\n")
        self.assertEqual(boxcmd.configured(box), "internal")
        self.root.write(BOOT, "# nothing\n")
        self.assertEqual(boxcmd.configured(box), "external")

    def test_record_boot_keeps_what_the_system_started_with(self):
        self.root.write(BOOT, "dtparam=ant1\n")
        self.assertEqual(self.run_verb("record-boot"), 0)
        self.assertEqual(json.loads(self.root.read(boxcmd.BOOT_RECORD)), {"antenna": "internal"})
        self.run_verb("antenna-external")  # takes effect at the next boot: the record stays
        self.assertEqual(boxcmd.running(), "internal")
        self.assertEqual(boxcmd.configured(self.root.box), "external")

    def test_status_prints_both(self):
        import contextlib
        import io

        self.run_verb("record-boot")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.run_verb("status"), 0)
        self.assertEqual(json.loads(out.getvalue()), {"antenna": {"configured": "external", "running": "external"}})

    def test_only_the_fixed_verbs(self):
        for argv in ([], ["antenna-both"], ["antenna-internal", "x"], ["../etc"], ["antenna-internal; reboot"]):
            self.assertEqual(boxcmd.main(argv), 2)
        self.assertEqual(self.root.read(BOOT), START)

    def test_the_units_and_the_polkit_names_agree(self):
        unit = os.path.join(helpers.REPO, "packages/nightbase/root/usr/lib/systemd/system/nightbase-box@.service")
        with open(unit) as f:
            self.assertIn("ExecStart=/usr/sbin/nightbase-box %i", f.read())
        for v in ("antenna-internal", "antenna-external"):
            self.assertIn(v, boxcmd.VERBS)
        script = os.path.join(helpers.REPO, "packages/nightbase/root/usr/sbin/nightbase-box")
        self.assertTrue(os.access(script, os.X_OK))


class OtherBoxes(unittest.TestCase):
    def test_boxes_without_the_choice_refuse_and_write_nothing(self):
        for box in ("raspberry-pi", "asiair-plus-rk3568"):
            root = FakeRoot(box)
            try:
                for verb in ("antenna-internal", "antenna-external"):
                    self.assertEqual(boxcmd.main([verb]), 2, box)
                self.assertFalse(root.exists(BOOT))
                self.assertEqual(boxcmd.main(["record-boot"]), 0)
                self.assertFalse(root.exists(boxcmd.BOOT_RECORD))
                self.assertIsNone(boxcmd.configured(root.box))
            finally:
                root.close()


if __name__ == "__main__":
    unittest.main()
