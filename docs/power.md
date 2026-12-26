# The 12 V power ports

**Every port is off at power-on unless you set it otherwise.** Not verified on
hardware: tested against a fake sysfs only, and the device tree that creates
the PWM chips on the ASIAIR Plus does not exist yet.

## What the base promises (the layer contract for power)

| Path or command | What |
|---|---|
| `/usr/share/nightbase/box.json`, `power_outputs` | the ports: id (`dc1` ...), name, whether it can dim, PWM period |
| `/run/nightbase/power/<id>` | a link to the port's PWM channel (`/sys/class/pwm/pwmchipN/pwmM`), whatever N the kernel gave it. Inside: `enable`, `period`, `duty_cycle` (nanoseconds), `polarity` |
| group `power` | may write `enable`, `period`, `duty_cycle` of every port |
| `nightbase-power` | the command below |
| `/etc/nightbase/power.toml` | the boot state of each port |
| `nightbase-power.service` | exports the channels, sets the group, makes the links, applies the boot states; early in boot, before any application |

Chip numbers change with probe order, so the base finds each port by its
device-tree node (`/sys/class/pwm/pwmchipN/device/of_node`, compared with
`of_node` in `box.json`). Use the links, never `pwmchipN` directly.

Duty 100 % is on, 0 is off; in between is software PWM (dew heaters). A port
whose `can_dim` is false is on or off only.

When the application that switched a port stops or crashes, the port keeps
its state: the level lives in the kernel. A power cut turns everything off;
the next boot applies `power.toml`.

## Command

```sh
nightbase-power                  # every port: off / on / 40 %
nightbase-power list --json
nightbase-power dc1 on
nightbase-power dc2 duty 40
nightbase-power dc1 off
nightbase-power boot             # boot states
sudo nightbase-power boot dc1 on # dc1 on at every power-on
```

Add a user to the group to drive the ports without sudo:
`sudo adduser <user> power` (the user `astro` is in it already).

## power.toml

```toml
[boot]
dc1 = "off"   # "off", "on", or a duty in percent for a port that can dim
dc2 = "on"
dc3 = 30
dc4 = "off"
```

A missing file, a file that does not parse, an unknown port or a wrong value
keeps that port **off**, with a line in the journal
(`journalctl -u nightbase-power`).
