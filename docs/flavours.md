# Flavours, boxes and the shared packages

Nightbase is one repository with two **flavours**. A flavour is a way of
building and booting a system; a **box** is a piece of hardware built with it.

```
packages/nightbase/            shared: the tools, units and defaults (deb source)
packages/nightbase-box/        shared: the box package's maintainer script
schema/box.schema.json         shared: the box description schema
build/                         shared: make-deb.py, make-nightbase-debs.py,
                               check-forbidden.py, make-ext4.py
flavours/rockchip/             our Debian 13 build, kernel in the boot partition,
                               partition images for the vendor's download mode
flavours/rockchip/boxes/<box>/ box.json, pins.env, packages.txt, files/, dts/
flavours/rpi/                  Raspberry Pi OS Lite base, Raspberry Pi kernel
                               and firmware, one whole-disk image
flavours/rpi/boxes/<box>/      box.json, pins.env, config fragments, files/
```

## What is shared, and how

Everything a layer (SkyCtl, or your own software) relies on
(`docs/layer-contract.md`) comes from two Debian packages that **both
flavours install** and that this repository builds itself
(`build/make-nightbase-debs.py`, the standard library only, the same bytes for
the same inputs):

| Package | Holds |
|---|---|
| `nightbase` | the 12 V power layer (`nightbase-power`, its service, the group `power`, the links), the first-boot seed, the hotspot, the data-partition rules, the automount of removable drives, SSH host keys at first boot, the box schema; its `postinst` makes the locked user `astro` and enables these services |
| `nightbase-box-<box>` | `/usr/share/nightbase/box.json` and the box's own files, notably the boot states `/etc/nightbase/power/power.toml` (a conffile: your edits survive an upgrade) |

The layer therefore sees identical paths, commands and files whatever the
flavour. What differs is only below that line: how the box boots, where the
kernel comes from, how the partitions are laid out and written.

The forbidden-files check (`build/check-forbidden.py`) is common too.

## Boxes

| Flavour | Box | Page |
|---|---|---|
| `rockchip` | `asiair-plus-rk3568` | README, `docs/building.md` |
| `rpi` | `asiair-plus-cm4` | `docs/flavour-rpi.md`, `docs/box-asiair-plus-cm4.md` |
| `rpi` | `touptek-stellavita-cm4` (not verified on hardware) | `docs/flavour-rpi.md`, `docs/box-touptek-stellavita-cm4.md`, `docs/stellavita-first-capture.md` |
| `rpi` | `raspberry-pi` (Pi 4 / Pi 5) | `docs/flavour-rpi.md`, `docs/box-raspberry-pi.md` |

## Release names

Per flavour and box: `nightbase-<flavour>-<box>-<YYYY.MM.N>`, for example
`nightbase-rockchip-asiair-plus-rk3568-2027.01.0`,
`nightbase-rpi-asiair-plus-cm4-2027.01.0`,
`nightbase-rpi-raspberry-pi-2027.01.0`. No release exists yet.
