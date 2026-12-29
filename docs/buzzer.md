# The buzzer and the ready beep

Status: **not run on hardware. The buzzer pin (GPIO 19 on the ASIAIR Plus CM4,
from OpenAstro's notes) and the buzzer type (active or passive) are unverified.**

## What it does

`nightbase-beep [ready|error|test] [--pattern ON,OFF,ON,...] [--tone HZ]`

| Name | Sound |
|---|---|
| `ready` | two short beeps (120 ms each) |
| `error` | three beeps (200 ms each) |
| `test` | one beep (150 ms) |

`--pattern` is milliseconds, alternating beep and silence (`120,120,120` is the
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

## Active or passive: not known yet

- **Active** buzzer (default): the line is held high for the length of a beep.
- **Passive** buzzer (needs a tone): the line is toggled by software at a given
  frequency (100 to 20000 Hz). Choose it with `--tone 2700`, or in
  `/etc/nightbase/buzzer.conf`:

  ```
  mode=tone
  tone_hz=2700
  ```

  or in `box.json` as `"buzzer": {"gpio": 19, "kind": "passive", "tone_hz": 2700}`.
  The order is: command line, `buzzer.conf`, `box.json`, default (high).

Software toggling from Python is good for a few kHz; the pitch is not exact and
does not need to be.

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
