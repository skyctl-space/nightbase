# `nightbase-box`: the few things a layer may ask of the box

Not run on a real unit: tested on a fake boot partition only.

`/usr/sbin/nightbase-box <verb>` (root) takes one fixed verb and no other argument:

| Verb | What it does |
|---|---|
| `antenna-internal`, `antenna-external` | Rewrites **only** the antenna line of the box's boot file (`box.json`, `boot_config.file`; the CM4 box: `/boot/firmware/nightbase-user.txt`, `dtparam=ant1` internal, `dtparam=ant2` external). Every other line and comment stays; the file is replaced atomically; two antenna lines become one. Takes effect at the **next boot**. Exit 2, nothing written, on a box whose `box.json` has no antenna choice (the plain Raspberry Pi, the RK3568 ASIAIR). |
| `record-boot` | Run at boot by `nightbase-box-boot.service`: writes the choice the boot file held at start to `/run/nightbase/boot-config.json` (`{"antenna": "external"}`). |
| `status` | Prints `{"antenna": {"configured": ..., "running": ...}}`. |

A layer starts a verb through the unit `nightbase-box@<verb>.service` (for example
`systemctl start nightbase-box@antenna-internal`), so a polkit rule can allow exactly those two units
and nothing else: SkyCtl's `50-skyctl-computer.rules` does. The *configured* choice is the boot file
(world-readable); the *running* one is `/run/nightbase/boot-config.json`; a restart is pending when
they differ. The box's default is ZWO's own: external.
