# The buzzer and the ready beep

Status: **the pin (GPIO 19 on the ASIAIR Plus CM4) and the type (passive) were
verified on a live unit by the owner on 2026-12-29, with a test script driving the
line as a plain output through python gpiod. The `nightbase-beep` code itself has not
been run on hardware.**

## What it does

`nightbase-beep [ready|error|test] [--pattern ON,OFF,ON,...] [--tone HZ]`

| Name | Sound |
|---|---|
| `ready` | two beeps of 50 ms at 1900 Hz with a 120 ms gap |
| `error` | two long low beeps (1200 Hz, 300 ms each, 150 ms gap, on a passive buzzer) |
| `test` | one beep (150 ms) |

`--pattern` is milliseconds, alternating beep and silence (`50,120,50` is the
`ready` pattern). `nightbase-beep-ready.service` plays `ready` once per boot, after
`multi-user.target`; its `ExecStart` has a `-` so a missing buzzer, a busy line or
a missing library never fails the boot.

A box whose `box.json` has no `buzzer.gpio` (the Raspberry Pi box) logs one line
and does nothing. A `buzzer` that names an `of_node` (a driver owns it) is not
driven either.

## Turn it off

```sh
echo false | sudo tee /etc/nightbase/buzzer.enabled     # off ("false", "0", "off", "no")
sudo rm /etc/nightbase/buzzer.enabled                   # back to the default: on
```

A layer such as SkyCtl OS may beep once when its own app is usable instead of at
`multi-user.target` and mask `nightbase-beep-ready.service`. A switch in the
layer's settings (through the planned `nightbase-box` verbs) is still to do; the
web app has no access to the line and none is added.

## Safety rules (they are tested)

On the BCM2711, GPIO 19 shares a hardware PWM channel with GPIO 13, which drives
the 12 V output `dc2` (GPIO 12 and 18 share the other channel). So:

- The line is **only ever a plain GPIO output**, driven through libgpiod
  (`python3-libgpiod`, the character device). Never a PWM or other alternate
  function, never `/sys/class/pwm`, never sysfs GPIO, never a pinmux change for
  GPIO 12, 13, 18 or 26. Hardware PWM or the kernel's `pwm-beeper` are not used
  and stay off.
- A buzzer pin that is also a pin of a 12 V output in `box.json` is refused.
- The line is **LOW and released at the end**, also on an error and on SIGTERM,
  SIGINT and SIGHUP.
- The line is **never high for more than 1 s in total**, and one beep or gap is
  at most 500 ms, whatever the pattern or the configuration say.

## Active or passive

- **Active** buzzer (the default when box.json does not say passive): the line is
  held high for the length of a beep.
- **Passive** buzzer (needs a tone): the line is toggled by software at a given
  frequency (100 to 20000 Hz). Choose it with `--tone 1900`, or in
  `/etc/nightbase/buzzer.conf`:

  ```
  mode=tone
  tone_hz=1900
  ```

  or in `box.json` as `"buzzer": {"gpio": 19, "kind": "passive", "tone_hz": 1900}`,
  which makes the tone the default. The order is: command line, `buzzer.conf`,
  `box.json`, default (high).

The ASIAIR Plus CM4's buzzer is passive (verified 2026-12-29 by the owner): holding
the line high gives only a click. A tone made with `time.sleep()` half-periods sounded
like noise (sleep jitter of about 100 us); a tone timed by a busy-wait on
`time.perf_counter()` sounded clean. 1500 Hz sounded best at first, 2000 and 2700 are fine, 4000 is too piercing; the owner
then chose **1900 Hz by ear on a live unit, 2026-12-29**. The ready beep is two beeps of 50 ms at 1900 Hz with a
120 ms gap, high for only 25% of each period (softer, less metallic than 50%); the error beep
is two long low beeps, 1200 Hz, 300 ms each with a 150 ms gap, duty 20%. All chosen by ear on a live
unit, 2026-12-29. The duty is per pattern (0.05 to 0.5, default 0.5); total sound is capped at 1 s.
A pattern may give a beep its own tone (`--pattern 1900:50,120,1200:150`); `--tone` overrides every tone.
The tone loop sets the line high, spins until the on-time ends, sets it low, and spins until the next
period deadline, with the deadline accumulated (`t += period`) so it never drifts.
It runs at normal priority, needs no realtime scheduling, and costs one core for the
length of the beep (well under a second). The safety rules are unchanged: a plain
gpiod output only, the line ends low and released, 1 s in total, 500 ms per beep.

## Checking it once on a unit, as root

Read-only first (is GPIO 19 free and a plain input or output?):

```sh
gpioinfo | grep -n -E 'line +19:'          # no "used" and no consumer
pinctrl get 19                              # function must be "ip" or "op", never a "a0".."a5" alternate
pinctrl get 12,13,18,19,26                  # read only; leave 12, 13, 18, 26 alone
```

Then one 150 ms beep, a plain output and low again at the end (`python3-libgpiod` 2.x):

```sh
sudo python3 - <<'PY'
import time, gpiod
from gpiod.line import Direction, Value
req = gpiod.request_lines("/dev/gpiochip0", consumer="beep-test",
    config={19: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE)})
try:
    req.set_value(19, Value.ACTIVE); time.sleep(0.15)
finally:
    req.set_value(19, Value.INACTIVE); req.release()
PY
```

(With libgpiod 1.x tools: `sudo gpioset -m time -u 150000 gpiochip0 19=1`.) Or simply
`nightbase-beep test`, and `nightbase-beep test --tone 2700` if that makes no sound
(a passive buzzer). The `gpiochip0` name is the SoC's pin
controller on a CM4 (check with `gpioinfo | head`).
