# SPDX-License-Identifier: MIT
"""nightbase-beep: a short beep on the box's buzzer, for "ready" and "error".

Only a box whose box.json names a buzzer on a plain GPIO line (`buzzer.gpio`,
no `of_node`) beeps; any other box (the Raspberry Pi box has none) logs one line
and exits 0.

HARD SAFETY RULES (see docs/buzzer.md):
- The line is driven as a plain GPIO output through libgpiod (the character device,
  never sysfs). It is never put in a PWM or other alternate function, and nothing
  here opens or even names the kernel's PWM interface: on the BCM2711 GPIO 19
  shares a hardware channel with GPIO 13, which drives a 12 V output.
- A buzzer pin that is also the pin of a 12 V output in box.json is refused.
- The line ends LOW and is released at the end, also on an error and on SIGTERM,
  SIGINT and SIGHUP (try/finally).
- The line is never HIGH for more than 1 s in total (MAX_HIGH_S), whatever the
  pattern, the config or the command line say; one element is at most 500 ms.

Drive modes:
  high  (default) the line is held high for the length of a beep: an ACTIVE buzzer
  tone  the line is toggled at HZ (100 to 20000) for the length of a beep: a PASSIVE
        buzzer. `--tone HZ`, or `mode=tone` and `tone_hz=1900` in /etc/nightbase/buzzer.conf,
        or `buzzer.kind: "passive"` and `buzzer.tone_hz` in box.json (the default when
        box.json says passive). The half-periods are timed by a busy-wait on
        time.perf_counter() against accumulated deadlines (time.sleep() jitter of about
        100 us sounds like noise); it costs one core for the length of the beep (well
        under a second) and needs no realtime scheduling.

Switch it off: `echo false | sudo tee /etc/nightbase/buzzer.enabled` (a missing file
means on).

Usage:
  nightbase-beep [ready|error|test] [--pattern ON,OFF,ON,...] [--tone HZ]
  (in a pattern a beep may be HZ:MS, e.g. 1900:50,120,1200:150, its own tone)
"""

import argparse
import os
import signal
import sys
import time

from nightbase.common import ETC_DIR, load_box, log, path_of

ENABLED_FILE = ETC_DIR + "/buzzer.enabled"
CONF_FILE = ETC_DIR + "/buzzer.conf"

MAX_HIGH_S = 1.0  # the line is never high longer than this in total
MAX_ELEMENT_S = 0.5  # one beep, or one gap
MIN_TONE_HZ, MAX_TONE_HZ = 100, 20000
DEFAULT_TONE_HZ = 1900
CONSUMER = "nightbase-beep"

# milliseconds, alternating on, off, on, ...
# A beep is a number of ms, or (hz, ms) for its own tone; a gap is ms.
PATTERNS = {
    "ready": [(1900, 50), 120, (1900, 50)],
    "error": [(1200, 300), 150, (1200, 300)],
    "test": [150],
}
# the share of each tone period the line is high (0.05 to 0.5); less is softer. Chosen by ear.
DUTY = {"ready": 0.25, "error": 0.2}
DEFAULT_DUTY = 0.5
MIN_DUTY, MAX_DUTY = 0.05, 0.5
OFF_WORDS = {"false", "0", "off", "no", "disabled"}


class BeepError(Exception):
    pass


# -- libgpiod, plain output only ------------------------------------------------


class GpiodLine:
    """One GPIO line as a plain output, through python3-libgpiod (v2 API, or v1 as fallback)."""

    def __init__(self, offset):
        import gpiod  # python3-libgpiod; imported here so the tests need none

        self.offset = offset
        self._req = self._line = self._gpiod = None
        if hasattr(gpiod, "request_lines"):  # libgpiod 2.x
            path = self._chip_path_v2(gpiod)
            self._gpiod = gpiod
            self._req = gpiod.request_lines(
                path,
                consumer=CONSUMER,
                config={offset: gpiod.LineSettings(direction=gpiod.line.Direction.OUTPUT, output_value=gpiod.line.Value.INACTIVE)},
            )
        else:  # libgpiod 1.x
            chip = self._chip_v1(gpiod)
            self._chip = chip
            self._line = chip.get_line(offset)
            self._line.request(consumer=CONSUMER, type=gpiod.LINE_REQ_DIR_OUT, default_val=0)

    @staticmethod
    def _chip_path_v2(gpiod):
        # The SoC's own pin controller ("pinctrl-bcm2711"); gpiochip0 is the usual number.
        for n in range(0, 8):
            path = "/dev/gpiochip%d" % n
            if not os.path.exists(path):
                continue
            try:
                with gpiod.Chip(path) as chip:
                    label = chip.get_info().label
            except OSError:
                continue
            if label.startswith("pinctrl-bcm"):
                return path
        return "/dev/gpiochip0"

    @staticmethod
    def _chip_v1(gpiod):
        for n in range(0, 8):
            try:
                chip = gpiod.Chip("gpiochip%d" % n)
            except OSError:
                continue
            if chip.label().startswith("pinctrl-bcm"):
                return chip
            chip.close()
        return gpiod.Chip("gpiochip0")

    def set(self, high):
        if self._req is not None:
            v = self._gpiod.line.Value.ACTIVE if high else self._gpiod.line.Value.INACTIVE
            self._req.set_value(self.offset, v)
        else:
            self._line.set_value(1 if high else 0)

    def release(self):
        if self._req is not None:
            self._req.release()
        elif self._line is not None:
            self._line.release()
            self._chip.close()


def real_sleep(seconds):
    """A sleep that is exact enough for a tone: a short wait spins instead of sleeping."""
    if seconds <= 0:
        return
    if seconds < 0.003:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            pass
    else:
        time.sleep(seconds)


def spin_until(deadline, clock=time.perf_counter):
    """Busy-wait until `clock()` reaches `deadline` (a tone's half-periods need exact edges)."""
    while clock() < deadline:
        pass


class Guard:
    """Wraps a line: counts the time it was high and refuses more than MAX_HIGH_S in total."""

    def __init__(self, line, clock=time.perf_counter, sleep=real_sleep, spin=spin_until):
        self.line, self.clock, self.sleep, self.spin = line, clock, sleep, spin
        self.spent = 0.0
        self.sound = 0.0  # the time a tone has played, whatever its duty
        self._since = None

    def remaining(self):
        used = self.spent + ((self.clock() - self._since) if self._since is not None else 0.0)
        return max(0.0, MAX_HIGH_S - used)

    def low(self):
        self.line.set(False)
        if self._since is not None:
            self.spent += self.clock() - self._since
            self._since = None

    def high_for(self, seconds):
        """Hold the line high for `seconds`, cut to what the 1 s budget still allows."""
        seconds = min(seconds, MAX_ELEMENT_S, self.remaining())
        if seconds <= 0:
            return False
        self._since = self.clock()
        self.line.set(True)
        try:
            self.sleep(seconds)
        finally:
            self.low()
        return True

    def tone_for(self, seconds, hz, duty=DEFAULT_DUTY):
        """A square wave at `hz` for `seconds`, high for `duty` of each period.

        Every edge is a deadline accumulated from the start (t += period), so the
        frequency does not drift, and the wait for it is a busy-wait. The tones of
        one run total at most MAX_HIGH_S of sound, whatever the duty."""
        duty = min(max(duty, MIN_DUTY), MAX_DUTY)
        period = 1.0 / hz
        on = period * duty
        t = start = self.clock()
        end = t + max(0.0, min(seconds, MAX_ELEMENT_S, MAX_HIGH_S - self.sound))
        try:
            while t + period <= end and self.remaining() >= on:
                self._since = self.clock()
                self.line.set(True)
                self.spin(t + on)
                self.low()
                t += period
                self.spin(t)
        finally:
            self.low()
            self.sound += max(0.0, self.clock() - start)


# -- configuration ----------------------------------------------------------------


def enabled():
    try:
        with open(path_of(ENABLED_FILE)) as f:
            return f.read().strip().lower() not in OFF_WORDS
    except OSError:
        return True


def read_conf():
    """/etc/nightbase/buzzer.conf: `key=value` lines, `#` comments. Unknown keys are ignored."""
    out = {}
    try:
        with open(path_of(CONF_FILE)) as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip().lower()] = v.strip().lower()
    except OSError:
        pass
    return out


def valid_hz(value):
    try:
        hz = int(value)
    except (TypeError, ValueError):
        raise BeepError("tone frequency %r is not a number" % (value,))
    if not MIN_TONE_HZ <= hz <= MAX_TONE_HZ:
        raise BeepError("tone frequency %d Hz is outside %d to %d" % (hz, MIN_TONE_HZ, MAX_TONE_HZ))
    return hz


def buzzer_gpio(box):
    """The plain GPIO line of the buzzer, or None (no buzzer, or one a driver owns)."""
    b = (box or {}).get("buzzer")
    if not isinstance(b, dict) or "of_node" in b:
        return None
    gpio = b.get("gpio")
    if isinstance(gpio, bool) or not isinstance(gpio, int) or gpio < 0:
        return None
    return gpio


def power_gpios(box):
    out = set()
    for p in (box or {}).get("power_outputs", []):
        pin = str(p.get("pin", ""))
        if pin.upper().startswith("GPIO") and pin[4:].isdigit():
            out.add(int(pin[4:]))
    return out


def drive_mode(box, tone_arg):
    """('high', None) or ('tone', hz): command line, then buzzer.conf, then box.json, then high."""
    if tone_arg is not None:
        return "tone", valid_hz(tone_arg)
    conf = read_conf()
    b = (box or {}).get("buzzer", {})
    mode = conf.get("mode")
    if mode is None:
        mode = "tone" if b.get("kind") == "passive" else "high"
    if mode not in ("high", "tone"):
        raise BeepError("buzzer.conf: mode must be high or tone, not %r" % mode)
    if mode == "high":
        return "high", None
    return "tone", valid_hz(conf.get("tone_hz", b.get("tone_hz", DEFAULT_TONE_HZ)))


def parse_pattern(text):
    """`ON,OFF,ON,...` in ms; a beep (an even place) may be `HZ:MS` for its own tone."""
    parts = []
    try:
        for n, x in enumerate(x.strip() for x in text.split(",")):
            if x == "":
                continue
            if ":" in x and len(parts) % 2 == 0:
                hz, ms = x.split(":", 1)
                parts.append((valid_hz(hz), int(ms)))
            else:
                parts.append(int(x))
    except ValueError:
        raise BeepError("pattern is milliseconds separated by commas, like 120,120,120 (a beep may be HZ:MS)")
    if not parts or len(parts) > 15 or any((p[1] if isinstance(p, tuple) else p) < 0 for p in parts):
        raise BeepError("pattern needs 1 to 15 times, none negative")
    return parts


# -- playing ------------------------------------------------------------------------


def play(guard, pattern_ms, mode, hz, duty=DEFAULT_DUTY):
    for i, item in enumerate(pattern_ms):
        item_hz, ms = item if isinstance(item, tuple) else (None, item)
        seconds = min(ms / 1000.0, MAX_ELEMENT_S)
        if i % 2 == 0:
            if mode == "tone":
                guard.tone_for(seconds, item_hz or hz, duty)
            else:
                guard.high_for(seconds)
        else:
            guard.sleep(seconds)


class _Stop(BaseException):
    pass


def _on_signal(signum, frame):
    raise _Stop()


def beep(kind="ready", pattern=None, tone=None, opener=GpiodLine, clock=time.perf_counter, sleep=real_sleep, spin=None):
    """Returns the exit code. Never raises; never leaves the line high."""
    try:
        box = load_box(required=False)
        gpio = buzzer_gpio(box)
        if gpio is None:
            log("beep: this box has no buzzer on a plain GPIO line, nothing to do")
            return 0
        if gpio in power_gpios(box):
            log("beep: the buzzer pin GPIO%d is also a 12 V output pin in box.json, refusing" % gpio)
            return 1
        if not enabled():
            log("beep: switched off (%s says false)" % ENABLED_FILE)
            return 0
        mode, hz = drive_mode(box, tone)
        pat = parse_pattern(pattern) if pattern else PATTERNS[kind]
        if tone is not None:  # `--tone` is one tone for everything
            pat = [p[1] if isinstance(p, tuple) else p for p in pat]
    except BeepError as e:
        log("beep: %s" % e)
        return 2

    old = {}
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            old[s] = signal.signal(s, _on_signal)
        except ValueError:  # not the main thread (tests)
            pass
    line = guard = None
    code = 0
    try:
        line = opener(gpio)
        guard = Guard(line, clock, sleep, spin or (lambda d: spin_until(d, clock)))
        play(guard, pat, mode, hz, DUTY.get(kind, DEFAULT_DUTY) if not pattern else DEFAULT_DUTY)
    except _Stop:
        log("beep: interrupted")
        code = 143
    except Exception as e:  # a busy line, no libgpiod, no permission: never stop the boot
        log("beep: %s" % e)
        code = 1
    finally:
        try:
            if guard is not None:
                guard.low()
            elif line is not None:
                line.set(False)
        except BaseException:
            pass
        try:
            if line is not None:
                line.release()
        except BaseException:
            pass
        for s, h in old.items():
            signal.signal(s, h)
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nightbase-beep", description="Beep the box's buzzer (plain GPIO output, never PWM).")
    ap.add_argument("kind", nargs="?", default="ready", choices=sorted(PATTERNS))
    ap.add_argument("--pattern", metavar="ON,OFF,ON,...", help="milliseconds, alternating beep and silence")
    ap.add_argument("--tone", type=int, metavar="HZ", help="toggle the line at HZ (a passive buzzer); default follows box.json (a passive buzzer: tone; else held high, an active buzzer)")
    a = ap.parse_args(argv)
    return beep(a.kind, a.pattern, a.tone)
