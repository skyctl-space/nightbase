# SPDX-License-Identifier: MIT
"""A fake root for the tools: sysfs PWM chips, a box file, block devices as files."""

import json
import os
import shutil
import tempfile

from helpers import box_dir


class FakeRoot:
    def __init__(self, box_id="asiair-plus-rk3568"):
        self.dir = tempfile.mkdtemp(prefix="nightbase-test-")
        with open(os.path.join(box_dir(box_id), "box.json")) as f:
            self.box = json.load(f)
        self.write("/usr/share/nightbase/box.json", json.dumps(self.box))
        self._old = os.environ.get("NIGHTBASE_ROOT")
        os.environ["NIGHTBASE_ROOT"] = self.dir

    def close(self):
        if self._old is None:
            os.environ.pop("NIGHTBASE_ROOT", None)
        else:
            os.environ["NIGHTBASE_ROOT"] = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def p(self, path):
        return os.path.join(self.dir, path.lstrip("/"))

    def write(self, path, data, mode=0o644):
        full = self.p(path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb" if isinstance(data, bytes) else "w") as f:
            f.write(data)
        os.chmod(full, mode)
        return full

    def read(self, path):
        with open(self.p(path)) as f:
            return f.read()

    def exists(self, path):
        return os.path.lexists(self.p(path))

    # -- sysfs PWM --------------------------------------------------------------

    def add_pwm_chip(self, number, node, exported=(), period=0, duty=0, enable=0):
        """A pwmchip<number> whose device-tree node is <node> (e.g. '/pwm-dc1')."""
        dt = self.p("/sys/firmware/devicetree/base" + node)
        os.makedirs(dt, exist_ok=True)
        dev = self.p("/sys/devices/platform" + node)
        chip = os.path.join(dev, "pwm", "pwmchip%d" % number)
        os.makedirs(chip, exist_ok=True)
        os.symlink(dt, os.path.join(dev, "of_node"))
        os.symlink(dev, os.path.join(chip, "device"))
        for name, value in (("export", ""), ("unexport", ""), ("npwm", "1\n")):
            with open(os.path.join(chip, name), "w") as f:
                f.write(value)
        os.makedirs(self.p("/sys/class/pwm"), exist_ok=True)
        os.symlink(chip, self.p("/sys/class/pwm/pwmchip%d" % number))
        for ch in exported:
            self.export_channel(chip, ch, period, duty, enable)
        return chip

    @staticmethod
    def export_channel(chip, ch, period=0, duty=0, enable=0):
        d = os.path.join(chip, "pwm%d" % ch)
        os.makedirs(d, exist_ok=True)
        for name, value in (("period", period), ("duty_cycle", duty), ("enable", enable), ("polarity", "normal")):
            with open(os.path.join(d, name), "w") as f:
                f.write("%s\n" % value)
        return d

    def channel(self, chip, ch=0):
        d = os.path.join(chip, "pwm%d" % ch)
        out = {}
        for name in ("period", "duty_cycle", "enable"):
            with open(os.path.join(d, name)) as f:
                out[name] = int(f.read().strip() or 0)
        return out


class Recorder:
    """Stands in for nightbase.common.Runner: records commands, answers from a table."""

    def __init__(self, answers=None):
        self.calls = []
        self.inputs = []
        self.execs = []
        self.answers = answers or {}

    def run(self, argv, input=None, check=True):
        self.calls.append(list(argv))
        self.inputs.append(input)
        for prefix, answer in self.answers.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return answer
        return 0, ""

    def exec(self, argv):
        self.execs.append(list(argv))

    def ran(self, *prefix):
        return [c for c in self.calls if tuple(c[: len(prefix)]) == prefix]
