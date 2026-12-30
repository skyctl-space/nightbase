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
| `/etc/nightbase/power/power.toml` | the boot state of each port; owner `root:power`, mode 0664, so the group may change it (`/etc/nightbase/power.toml` is a link to it, for old readers; write the real path) |
| `nightbase-power.service` | exports the channels, sets the group, makes the links, applies the boot states; early in boot, before any application |

Chip numbers change with probe order, so the base finds each port by its
device-tree node (`/sys/class/pwm/pwmchipN/device/of_node`, compared with
`of_node` in `box.json`). Use the links, never `pwmchipN` directly.

Duty 100 % is on, 0 is off; in between is software PWM (dew heaters). A port
whose `can_dim` is false is on or off only.

When the application that switched a port stops or crashes, the port keeps
its state: the level lives in the kernel. A power cut turns everything off;
the next boot applies `power.toml`.

## On the ASIAIR Plus (Raspberry Pi CM4)

The same layer, with one kernel `pwm-gpio` chip per port created by the box's
overlay (`/pwm-dc1` .. `/pwm-dc4`, software PWM, all low until user space acts);
the lines are also driven low by `config.txt` from the moment the firmware reads
it. `dc3` (GPIO 26) is on/off only. See `docs/box-asiair-plus-cm4.md`.
Unverified on hardware.

The ToupTek StellaVita (original) is the same, on GPIO 18, 10, 17 and 4, all four
able to dim; GPIO 9 and 11 (its USB hub) are held high by `config.txt` and are not
ports (`docs/box-touptek-stellavita-cm4.md`). Unverified on hardware.

## Command

```sh
nightbase-power                  # every port: off / on / 40 %
nightbase-power list --json
nightbase-power dc1 on
nightbase-power dc2 duty 40
nightbase-power dc1 off
nightbase-power boot             # boot states
nightbase-power boot dc1 on      # dc1 on at every power-on (root or group power)
```

Add a user to the group to drive the ports without sudo:
`sudo adduser <user> power` (the user `astro` is in it already).

## power.toml

The file is `/etc/nightbase/power/power.toml`, owned `root:power`, mode `0664`.
It sits in a directory of its own, `/etc/nightbase/power/` (`root:power`, mode
`2775`, setgid), because replacing a file atomically (write a temporary file,
rename it) needs write access to the directory. Members of `power` can
replace this file and create files in this one directory, and nothing else in
`/etc/nightbase`, which stays root-only. `systemd-tmpfiles` repairs the owner
and modes at every boot; the image build checks them.

An application layer on top of Nightbase (SkyCtl, whose service user is
`skyctl`, is one) adds its own user to `power` (`usermod -aG power <user>`) and
writes the file with a temporary file in the same directory, `chmod 0664`, and
a rename. `nightbase-power boot PORT STATE` does exactly that and works for
any member of `power`. The group and the mode survive a rewrite. A rewrite by
root keeps the owner too; a member cannot give a file away, so after its
rewrite the file belongs to that member (group `power`, mode 0664 as before).

Anyone in the group can therefore choose which ports come on at power-on,
as they can already switch the ports. A file that a member breaks (does not
parse, wrong values) keeps those ports off at boot, never on.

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
