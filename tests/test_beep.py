# SPDX-License-Identifier: MIT
"""nightbase-beep against a fake line, a fake clock and a fake root. Never run on hardware."""

import json
import os
import re
import signal
import unittest

import helpers
from fakes import FakeRoot
from nightbase import beep


class Clock:
    def __init__(self):
        self.now = 0.0
        self.spins = []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s

    def spin(self, deadline):
        self.spins.append(deadline)
        self.now = max(self.now, deadline)


class FakeLine:
    """Records (time, level); can fail on the n-th set, or raise a signal's exit in the middle."""

    def __init__(self, clock, fail_on=None, stop_on=None):
        self.clock, self.events, self.released = clock, [], False
        self.fail_on, self.stop_on, self.n = fail_on, stop_on, 0

    def set(self, high):
        self.n += 1
        if self.n == self.stop_on and high:
            raise beep._Stop()
        if self.n == self.fail_on:
            raise OSError("bus error")
        self.events.append((self.clock.now, bool(high)))

    def release(self):
        self.released = True

    def high_time(self):
        total, since = 0.0, None
        for t, v in self.events:
            if v and since is None:
                since = t
            elif not v and since is not None:
                total += t - since
                since = None
        if since is not None:
            total += float("inf")
        return total

    def pulses(self):
        out, since = [], None
        for t, v in self.events:
            if v and since is None:
                since = t
            elif not v and since is not None:
                out.append((round(since, 7), round(t - since, 7)))
                since = None
        return out

    def ends_low(self):
        return bool(self.events) and not self.events[-1][1] or not self.events


class BeepTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot("asiair-plus-cm4")
        self.clock = Clock()
        self.lines = []

    def tearDown(self):
        self.root.close()

    def opener(self, **kw):
        def make(gpio):
            self.assertEqual(gpio, 19)
            line = FakeLine(self.clock, **kw)
            self.lines.append(line)
            return line
        return make

    def run_beep(self, *a, opener=None, **kw):
        return beep.beep(*a, opener=opener or self.opener(), clock=self.clock, sleep=self.clock.sleep, spin=self.clock.spin, **kw)

    def make_active(self):
        box = dict(self.root.box, buzzer={"gpio": 19})
        self.root.write("/usr/share/nightbase/box.json", json.dumps(box))

    def test_ready_is_two_short_beeps(self):
        self.make_active()
        self.assertEqual(self.run_beep("ready"), 0)
        line = self.lines[0]
        self.assertEqual(len(line.pulses()), 2)
        self.assertEqual([d for _, d in line.pulses()], [0.05, 0.05])
        self.assertTrue(line.ends_low() and line.released)

    def test_error_is_three_and_test_is_one(self):
        self.make_active()
        self.run_beep("error")
        self.assertEqual(len(self.lines[0].pulses()), 2)
        self.run_beep("test")
        self.assertEqual(len(self.lines[1].pulses()), 1)

    def test_a_custom_pattern(self):
        self.make_active()
        self.run_beep("test", pattern="50,50,80")
        self.assertEqual([d for _, d in self.lines[0].pulses()], [0.05, 0.08])

    def test_ready_is_soft_1900_hz_and_error_is_two_long_1200_hz(self):
        self.run_beep("ready")
        for _, d in self.lines[0].pulses():  # high for 25% of a 1900 Hz period
            self.assertAlmostEqual(d, 0.25 / 1900, places=7)
        self.assertAlmostEqual(self.clock.now, 0.05 + 0.12 + 0.05, places=2)
        self.run_beep("error")
        line = self.lines[1]
        for _, d in line.pulses():  # 20% of a 1200 Hz period
            self.assertAlmostEqual(d, 0.2 / 1200, places=7)
        self.assertAlmostEqual(len(line.pulses()), 2 * 360, delta=2)  # two 300 ms beeps
        self.assertNotEqual(beep.PATTERNS["ready"], beep.PATTERNS["error"])
        self.assertTrue(line.ends_low())

    def test_the_duty_cycle_is_clamped_and_edges_stay_on_the_grid(self):
        g = beep.Guard(FakeLine(self.clock), self.clock, self.clock.sleep, self.clock.spin)
        g.tone_for(0.01, 1000, duty=0.9)  # clamped to 0.5
        g.tone_for(0.01, 1000, duty=0.0)  # clamped to 0.05
        durs = [d for _, d in g.line.pulses()]
        self.assertAlmostEqual(durs[0], 0.0005, places=7)
        self.assertAlmostEqual(durs[-1], 0.00005, places=7)

    def test_the_sound_is_capped_at_one_second_whatever_the_duty(self):
        self.run_beep("test", pattern="1900:500,10,1900:500,10,1900:500,10,1900:500")
        self.assertLessEqual(self.clock.now, 1.0 + 0.03 + 1e-6)
        self.assertTrue(self.lines[0].ends_low())

    def test_a_pattern_gives_a_tone_per_beep_and_keeps_the_caps(self):
        self.assertEqual(beep.parse_pattern("1900:50,120,1200:150"), [(1900, 50), 120, (1200, 150)])
        for bad in ("50:50", "1900:x", "10:50", "1900:50,120:30"):
            with self.assertRaises(beep.BeepError):
                beep.parse_pattern(bad)
        self.run_beep("test", pattern="1900:9000,10,1200:9000,10,1000:9000")
        line = self.lines[0]
        self.assertLessEqual(line.high_time(), 1.0 + 1e-9)
        self.assertTrue(line.ends_low())
        self.assertLessEqual(self.clock.now, 0.5 + 0.01 + 0.5 + 0.01 + 0.5 + 1e-6)

    def test_a_bad_pattern_does_not_touch_the_line(self):
        self.assertEqual(self.run_beep("test", pattern="a,b"), 2)
        self.assertEqual(self.lines, [])

    def test_a_file_saying_false_turns_it_off(self):
        for word in ("false\n", "0", "OFF", "no"):
            self.root.write("/etc/nightbase/buzzer.enabled", word)
            self.assertEqual(self.run_beep("ready"), 0)
        self.assertEqual(self.lines, [])

    def test_on_by_default_and_with_other_content(self):
        self.run_beep("test")
        self.root.write("/etc/nightbase/buzzer.enabled", "true\n")
        self.run_beep("test")
        self.assertEqual(len(self.lines), 2)

    def test_a_box_without_a_buzzer_is_a_no_op(self):
        root = FakeRoot("raspberry-pi")
        try:
            self.assertEqual(self.run_beep("ready"), 0)
            self.assertEqual(self.lines, [])
        finally:
            root.close()

    def test_a_buzzer_owned_by_a_driver_is_not_driven(self):
        box = dict(self.root.box, buzzer={"of_node": "/pwm-buzzer"})
        self.root.write("/usr/share/nightbase/box.json", json.dumps(box))
        self.run_beep("ready")
        self.assertEqual(self.lines, [])

    def test_a_buzzer_on_a_12v_pin_is_refused(self):
        box = dict(self.root.box, buzzer={"gpio": 13})
        self.root.write("/usr/share/nightbase/box.json", json.dumps(box))
        self.assertEqual(self.run_beep("ready", opener=lambda g: self.fail("opened")), 1)

    def test_the_line_ends_low_when_the_driver_fails(self):
        self.assertEqual(self.run_beep("ready", opener=self.opener(fail_on=3)), 1)
        line = self.lines[0]
        self.assertTrue(line.ends_low() and line.released)

    def test_the_line_ends_low_when_interrupted(self):
        # the signal arrives right after the line went high
        class Interrupting(FakeLine):
            def set(s, high):
                FakeLine.set(s, high)
                if high:
                    raise beep._Stop()
        line = Interrupting(self.clock)
        self.assertEqual(self.run_beep("ready", opener=lambda g: line), 143)
        self.assertEqual(line.events[-1], (0.0, False))
        self.assertTrue(line.released)

    def test_a_real_signal_handler_is_installed_and_restored(self):
        before = signal.getsignal(signal.SIGTERM)
        seen = []
        line = FakeLine(self.clock)
        orig = line.set

        def set_and_check(high):
            seen.append(signal.getsignal(signal.SIGTERM))
            orig(high)
        line.set = set_and_check
        self.run_beep("test", opener=lambda g: line)
        self.assertIs(seen[0], beep._on_signal)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_never_more_than_one_second_high(self):
        # a pattern asking for 10 s of beeps, held high
        self.run_beep("test", pattern=",".join(["500,10"] * 7 + ["500"]))
        self.assertLessEqual(self.lines[0].high_time(), 1.0 + 1e-9)
        self.assertTrue(self.lines[0].ends_low())

    def test_one_element_is_at_most_500_ms(self):
        self.make_active()
        self.run_beep("test", pattern="9000")
        self.assertEqual(self.lines[0].pulses()[0][1], 0.5)

    def test_a_tone_toggles_and_stays_inside_the_budget(self):
        self.run_beep("error", tone=2700)
        line = self.lines[0]
        self.assertGreater(len(line.events), 100)
        self.assertLessEqual(line.high_time(), 1.0 + 1e-9)
        self.assertTrue(line.ends_low())
        first = line.pulses()[0][1]
        self.assertAlmostEqual(first, 0.2 / 2700, places=5)  # the error duty

    def test_a_tone_waits_by_deadlines_not_by_sleeping(self):
        slept = []
        real = self.clock.sleep
        self.clock.sleep = lambda s: (slept.append(s), real(s))
        self.run_beep("test", tone=1500)
        self.assertGreater(len(self.clock.spins), 100)
        self.assertEqual(slept, [])  # no gap and no half-period was slept

    def test_a_tone_toggles_twice_f_times_duration_without_drift(self):
        self.run_beep("test", pattern="100", tone=1500)
        line = self.lines[0]
        self.assertEqual(sum(1 for _, v in line.events if v), 150)
        self.assertTrue(line.ends_low())
        half = 1 / 3000
        for k, (t, v) in enumerate(line.events[:300]):  # the rest are redundant lows
            self.assertAlmostEqual(t, k * half, places=9)  # every edge on its accumulated deadline
        self.assertAlmostEqual(self.clock.spins[-1], 0.1, places=9)

    def test_a_tone_with_late_spins_catches_up_instead_of_stretching(self):
        # the clock jumps a little past each deadline: the next deadline stays on the grid
        class Late(Clock):
            def spin(self, deadline):
                self.spins.append(deadline)
                self.now = max(self.now, deadline) + 0.00005
        self.clock = Late()
        self.run_beep("test", pattern="100", tone=1500)
        grid = [round(d * 3000, 6) for d in self.clock.spins]
        self.assertEqual(grid, [float(i + 1) for i in range(len(grid))])

    def test_a_tone_ends_low_when_the_wait_is_interrupted(self):
        class Boom(Clock):
            def spin(self, deadline):
                if len(self.spins) == 5:
                    raise beep._Stop()
                super().spin(deadline)
        self.clock = Boom()
        self.assertEqual(self.run_beep("test", tone=1500), 143)
        self.assertTrue(self.lines[0].ends_low())
        self.assertTrue(self.lines[0].released)

    def test_a_tone_out_of_range_is_refused(self):
        for hz in (0, 50, 30000):
            self.assertEqual(self.run_beep("test", tone=hz), 2)
        self.assertEqual(self.lines, [])

    def test_buzzer_conf_chooses_the_tone(self):
        self.root.write("/etc/nightbase/buzzer.conf", "# passive\nmode = tone\ntone_hz=4000\n")
        self.run_beep("test")
        self.assertAlmostEqual(self.lines[0].pulses()[0][1], 1 / 8000, places=5)

    def test_a_bad_buzzer_conf_is_reported_not_driven(self):
        self.root.write("/etc/nightbase/buzzer.conf", "mode=pwm\n")
        self.assertEqual(self.run_beep("test"), 2)
        self.assertEqual(self.lines, [])

    def test_box_json_can_say_passive(self):
        box = dict(self.root.box, buzzer={"gpio": 19, "kind": "passive", "tone_hz": 3000})
        self.root.write("/usr/share/nightbase/box.json", json.dumps(box))
        self.assertEqual(beep.drive_mode(box, None), ("tone", 3000))

    def test_a_passive_box_plays_a_tone_at_its_tone_hz_by_default(self):
        box = dict(self.root.box, buzzer={"gpio": 19, "kind": "passive", "tone_hz": 1900})
        self.root.write("/usr/share/nightbase/box.json", json.dumps(box))
        self.run_beep("test")
        self.assertAlmostEqual(self.lines[0].pulses()[0][1], 1 / 3800, places=6)

    def test_the_cm4_box_is_passive_at_1900_hz(self):
        self.assertEqual(beep.drive_mode(self.root.box, None), ("tone", 1900))
        self.assertEqual(beep.drive_mode(self.root.box, 2000), ("tone", 2000))

    def test_the_default_is_held_high(self):
        box = dict(self.root.box, buzzer={"gpio": 19})
        self.assertEqual(beep.drive_mode(box, None), ("high", None))

    def test_no_library_never_fails_the_boot_hard(self):
        def boom(gpio):
            raise ImportError("no gpiod")
        self.assertEqual(self.run_beep("ready", opener=boom), 1)

    def test_the_source_never_names_the_pwm_interface_or_pinmux(self):
        src = open(os.path.join(helpers.LIBDIR, "nightbase", "beep.py")).read()
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        code = re.sub(r'"""(.|\n)*?"""', "", code)
        for bad in ("/sys/class/pwm", "pwmchip", "pinctrl get", "pinctrl set", "raspi-gpio", "pinmux", "ALT", "gpio=", "/sys/class/gpio", "export"):
            self.assertNotIn(bad, code, bad)

    def test_the_unit_is_enabled_and_a_boot_beep_never_fails_the_boot(self):
        unit = open(os.path.join(helpers.REPO, "packages", "nightbase", "root", "usr", "lib", "systemd", "system", "nightbase-beep-ready.service")).read()
        self.assertRegex(unit, r"(?m)^After=multi-user\.target")
        self.assertRegex(unit, r"(?m)^ExecStart=-/usr/bin/nightbase-beep ready")
        self.assertIn("beep-ready", open(os.path.join(helpers.REPO, "packages", "nightbase", "postinst")).read())

    def test_the_rpi_image_checks_the_unit_and_the_library(self):
        script = open(os.path.join(helpers.REPO, "flavours", "rpi", "build", "in-container.sh")).read()
        self.assertIn("systemctl is-enabled nightbase-beep-ready.service", script)
        self.assertIn("python3-libgpiod", script)
        self.assertIn("nightbase-beep-ready.service", script.split("systemd-analyze verify")[1])

    def test_the_cm4_box_has_a_plain_gpio_buzzer_and_the_pi_none(self):
        self.assertEqual(beep.buzzer_gpio(self.root.box), 19)
        self.assertNotIn(19, beep.power_gpios(self.root.box))
        pi = json.load(open(os.path.join(helpers.box_dir("raspberry-pi"), "box.json")))
        self.assertIsNone(beep.buzzer_gpio(pi))


if __name__ == "__main__":
    unittest.main()
