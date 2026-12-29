# SPDX-License-Identifier: MIT
"""nightbase-power against a fake sysfs. Never run on hardware."""

import contextlib
import io
import json
import os
import sys
import unittest

import helpers  # noqa: F401  (puts the library on sys.path)
from fakes import FakeRoot
from nightbase import power

PERIOD = 10_000_000


@unittest.skipIf(sys.version_info < (3, 11), "Nightbase runs on Python 3.11 or later (tomllib); the Mac's system Python 3.9 cannot read the config")
class PowerTests(unittest.TestCase):
    def setUp(self):
        power.CHIP_WAIT_S = 0.2
        self.root = FakeRoot()
        # Probe order differs from port order, and an unrelated PWM chip sits in between.
        self.chips = {
            "dc1": self.root.add_pwm_chip(3, "/pwm-dc1", exported=[0]),
            "dc2": self.root.add_pwm_chip(0, "/pwm-dc2", exported=[0]),
            "dc3": self.root.add_pwm_chip(5, "/pwm-dc3", exported=[0]),
            "dc4": self.root.add_pwm_chip(1, "/pwm-dc4", exported=[0], period=PERIOD, duty=PERIOD, enable=1),
        }
        self.root.add_pwm_chip(2, "/pwm@fe6e0000", exported=[0])

    def tearDown(self):
        self.root.close()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = power.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_ports_are_found_by_device_tree_node_not_chip_number(self):
        ports = {p.id: p for p in power.ports()}
        self.assertEqual(sorted(ports), ["dc1", "dc2", "dc3", "dc4"])
        for pid, chip in self.chips.items():
            self.assertEqual(os.path.realpath(ports[pid].chip()), os.path.realpath(chip))

    def test_boot_apply_turns_every_port_off_by_default(self):
        self.root.write("/etc/nightbase/power/power.toml", "")  # an empty file: all off
        self.assertEqual(power.boot_apply(power.ports()), 0)
        for pid, chip in self.chips.items():
            self.assertEqual(self.root.channel(chip)["enable"], 0, pid)
        # dc4 was on (as if left by the stock system): now off
        self.assertEqual(self.root.channel(self.chips["dc4"])["duty_cycle"], 0)

    def test_boot_apply_without_a_config_file_is_all_off_too(self):
        self.assertEqual(power.boot_apply(power.ports()), 0)
        for chip in self.chips.values():
            self.assertEqual(self.root.channel(chip)["enable"], 0)

    def test_boot_apply_makes_stable_links(self):
        power.boot_apply(power.ports())
        for pid, chip in self.chips.items():
            link = self.root.p("/run/nightbase/power/" + pid)
            self.assertTrue(os.path.islink(link))
            self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(chip, "pwm0")))

    def test_boot_states_from_the_config(self):
        self.root.write("/etc/nightbase/power/power.toml", '[boot]\ndc1 = "on"\ndc2 = 40\ndc3 = "off"\n')
        self.assertEqual(power.boot_apply(power.ports()), 0)
        self.assertEqual(self.root.channel(self.chips["dc1"]), {"period": PERIOD, "duty_cycle": PERIOD, "enable": 1})
        self.assertEqual(self.root.channel(self.chips["dc2"]), {"period": PERIOD, "duty_cycle": PERIOD * 40 // 100, "enable": 1})
        self.assertEqual(self.root.channel(self.chips["dc3"])["enable"], 0)
        self.assertEqual(self.root.channel(self.chips["dc4"])["enable"], 0)

    def test_a_bad_config_keeps_ports_off(self):
        self.root.write("/etc/nightbase/power/power.toml", "[boot\ndc1 = on\n")
        self.assertEqual(power.boot_apply(power.ports()), 0)
        self.assertEqual(self.root.channel(self.chips["dc1"])["enable"], 0)

    def test_bad_values_are_kept_off_and_others_still_apply(self):
        self.root.write("/etc/nightbase/power/power.toml", '[boot]\ndc1 = 250\ndc2 = true\ndc9 = "on"\ndc3 = "on"\n')
        states, problems = power.read_boot_states(power.ports())
        self.assertEqual(states, {"dc1": 0, "dc2": 0, "dc3": 100, "dc4": 0})
        self.assertEqual(len(problems), 3)

    def test_a_missing_chip_is_reported_and_the_others_still_go_off(self):
        os.unlink(self.root.p("/sys/class/pwm/pwmchip5"))  # dc3 gone
        self.assertEqual(power.boot_apply(power.ports()), 1)
        self.assertEqual(self.root.channel(self.chips["dc4"])["enable"], 0)

    def test_export_that_never_appears_fails_cleanly(self):
        chip = self.root.add_pwm_chip(9, "/pwm-extra")
        port = power.Port({"id": "x", "name": "X", "of_node": "/pwm-extra", "channel": 0, "can_dim": False, "period_ns": PERIOD})
        old = power.EXPORT_WAIT_S
        power.EXPORT_WAIT_S = 0.1
        try:
            with self.assertRaises(power.PowerError):
                port.channel_dir(export=True)
        finally:
            power.EXPORT_WAIT_S = old
        with open(os.path.join(chip, "export")) as f:
            self.assertEqual(f.read(), "0")

    def test_cli_on_off_duty_and_status(self):
        code, out, _ = self.cli("dc1", "on")
        self.assertEqual(code, 0)
        self.assertIn("dc1", out)
        self.assertIn("on", out)
        code, out, _ = self.cli("dc2", "duty", "25", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["duty_percent"], 25)
        code, out, _ = self.cli("dc1", "off")
        self.assertEqual(self.root.channel(self.chips["dc1"])["enable"], 0)
        code, out, _ = self.cli("--json")
        states = {s["id"]: s for s in json.loads(out)}
        self.assertTrue(states["dc2"]["on"])
        self.assertFalse(states["dc1"]["on"])

    def test_cli_refuses_bad_input(self):
        self.assertEqual(self.cli("dc1", "duty", "101")[0], 2)
        self.assertEqual(self.cli("dc7", "on")[0], 2)
        self.assertEqual(self.cli("dc1", "dim")[0], 2)

    def test_a_port_that_cannot_dim_is_on_or_off_only(self):
        box = dict(self.root.box)
        box["power_outputs"] = [dict(box["power_outputs"][0], can_dim=False)]
        port = power.ports(box)[0]
        with self.assertRaises(power.PowerError):
            port.set(50)
        port.set(100)
        self.assertEqual(self.root.channel(self.chips["dc1"])["duty_cycle"], PERIOD)

    def test_changing_the_period_never_leaves_duty_above_it(self):
        d = os.path.join(self.chips["dc1"], "pwm0")
        self.root.export_channel(self.chips["dc1"], 0, period=50_000_000, duty=50_000_000, enable=1)
        power.ports()[0].set(100)
        self.assertEqual(self.root.channel(self.chips["dc1"]), {"period": PERIOD, "duty_cycle": PERIOD, "enable": 1})
        self.assertTrue(os.path.isdir(d))

    def test_boot_set_writes_the_config_and_boot_shows_it(self):
        self.assertEqual(self.cli("boot", "dc2", "on")[0], 0)
        self.assertEqual(self.cli("boot", "dc3", "30")[0], 0)
        code, out, _ = self.cli("boot", "--json")
        self.assertEqual(json.loads(out), {"dc1": 0, "dc2": 100, "dc3": 30, "dc4": 0})
        self.assertIn('dc2 = "on"', self.root.read("/etc/nightbase/power/power.toml"))

    def test_a_rewrite_keeps_group_and_mode_and_leaves_no_temp_file(self):
        path = self.root.write("/etc/nightbase/power/power.toml", '[boot]\ndc1 = "off"\n', 0o664)
        os.chmod(path, 0o664)
        other = [g for g in os.getgroups() if g != os.stat(path).st_gid]
        if other:
            os.chown(path, -1, other[0])
        before = os.stat(path)
        self.assertEqual(self.cli("boot", "dc2", "on")[0], 0)
        after = os.stat(path)
        self.assertEqual((after.st_mode & 0o7777, after.st_gid, after.st_uid), (0o664, before.st_gid, before.st_uid))
        self.assertIn('dc2 = "on"', self.root.read("/etc/nightbase/power/power.toml"))
        self.assertEqual(os.listdir(os.path.dirname(path)), ["power.toml"])

    def test_a_rewrite_restores_a_mode_that_was_narrowed(self):
        path = self.root.write("/etc/nightbase/power/power.toml", "[boot]\n", 0o600)
        self.assertEqual(self.cli("boot", "dc1", "on")[0], 0)
        self.assertEqual(os.stat(path).st_mode & 0o7777, 0o664)

    def test_a_new_file_is_0664_even_under_a_strict_umask(self):
        old = os.umask(0o077)
        try:
            self.assertEqual(self.cli("boot", "dc1", "on")[0], 0)
        finally:
            os.umask(old)
        self.assertEqual(os.stat(self.root.p("/etc/nightbase/power/power.toml")).st_mode & 0o7777, 0o664)

    def test_the_old_path_still_reads(self):
        self.root.write("/etc/nightbase/power.toml", '[boot]\ndc3 = "on"\n')
        states, problems = power.read_boot_states(power.ports())
        self.assertEqual((states["dc3"], problems), (100, []))

    def test_a_file_broken_by_a_group_member_leaves_every_port_off(self):
        self.root.write("/etc/nightbase/power/power.toml", "dc1 = on\n[boot\n", 0o664)
        self.assertEqual(power.boot_apply(power.ports()), 0)
        for pid, chip in self.chips.items():
            self.assertEqual(self.root.channel(chip)["enable"], 0, pid)

    def test_the_layout_gives_the_group_the_file_and_one_directory_only(self):
        with open(os.path.join(helpers.REPO, "packages/nightbase/root/usr/lib/tmpfiles.d/nightbase.conf")) as f:
            tmpfiles = f.read().split("\n")
        self.assertIn("d /etc/nightbase/power 2775 root power -", tmpfiles)
        self.assertIn("z /etc/nightbase/power/power.toml 0664 root power -", tmpfiles)
        for line in tmpfiles:
            parts = line.split()
            if len(parts) > 1 and parts[1].startswith("/etc/nightbase"):
                self.assertTrue(parts[1].startswith("/etc/nightbase/power"), line)
        etc = os.path.join(helpers.box_dir("asiair-plus-rk3568"), "files", "etc", "nightbase")
        self.assertTrue(os.path.islink(os.path.join(etc, "power.toml")))
        self.assertEqual(os.path.realpath(os.path.join(etc, "power.toml")), os.path.realpath(os.path.join(etc, "power", "power.toml")))

    def test_the_shipped_config_is_all_off(self):
        path = os.path.join(helpers.box_dir("asiair-plus-rk3568"), "files", "etc", "nightbase", "power", "power.toml")
        with open(path) as f:
            self.root.write("/etc/nightbase/power/power.toml", f.read())
        states, problems = power.read_boot_states(power.ports())
        self.assertEqual(problems, [])
        self.assertEqual(set(states.values()), {0})
        self.assertEqual(set(states), {"dc1", "dc2", "dc3", "dc4"})

    def test_no_box_file_means_no_ports(self):
        os.unlink(self.root.p("/usr/share/nightbase/box.json"))
        self.assertEqual(power.ports(), [])
        self.assertEqual(self.cli("boot-apply")[0], 0)


if __name__ == "__main__":
    unittest.main()
