# Nightbase

A base Linux for astronomy boxes, based on Debian.

> **Status: beta (v0.1.0-beta.7).** Releases with whole-disk images are published (see
> [Releases](https://github.com/skyctl-space/nightbase/releases)). The `rpi` flavour's
> ASIAIR Plus (CM4) image has booted on a real unit, written with SkyCtl Imager (from
> v0.1.0-beta.2): USB 3, the data partition, the SD slot, the buzzer and a Bluetooth scan
> were seen. **Nothing else has been booted**: a plain Raspberry Pi, the `rockchip` flavour
> and the other boxes are unverified, and what is still open on the CM4 is in the
> `hardware-verification` [issues](https://github.com/skyctl-space/nightbase/issues).
> Every statement about a box's hardware below that is not confirmed there comes from other
> people's notes and is unverified by this project. Do not put this on a box you rely on.

Nightbase is a plain Debian 13 ("trixie") system for small astronomy computers
such as the ZWO ASIAIR Plus. It runs no astronomy application of its own. It
brings up the box's hardware and describes it in documented, stable places,
so that anyone can put their own software on top: a shell script, Python,
INDI, or a full application such as [SkyCtl](https://github.com/skyctl-space/skyctl)
(whose image, `skyctl-os`, is planned as one such layer). **Nightbase never
knows which application runs on it.**

## Flavours and boxes

One repository, two **flavours** (how the system is built and booted), and
under each flavour the **boxes** (the hardware it is built for):

| Flavour | Base | Boxes |
|---|---|---|
| `rockchip` (`flavours/rockchip/`) | our own Debian 13 build (pinned snapshot), a kernel written to the box's `boot` partition, partition images for the vendor's download mode | `asiair-plus-rk3568`: ZWO ASIAIR Plus (RK3568), flashing only, no case opening |
| `rpi` (`flavours/rpi/`) | Raspberry Pi OS Lite arm64 (Debian 13), Raspberry Pi's kernel and firmware, one whole-disk image | `asiair-plus-cm4`: ZWO ASIAIR Plus (Raspberry Pi CM4), the case opened once to short the nRPIBOOT pads; `touptek-stellavita-cm4`: ToupTek StellaVita, original model (Raspberry Pi CM4), the same procedure, **not verified on hardware**; `raspberry-pi`: a plain Pi 4 / Pi 5 on an SD card or USB drive |

What both flavours share is built into Nightbase's own packages
(`packages/nightbase/`: the 12 V power layer and `power.toml`, the first-boot
seed, the hotspot, the data-partition rules, the schema; and one
`nightbase-box-<box>` package per box with its `box.json`), so a layer sees the
same paths and commands on every flavour. See `docs/flavours.md`, `docs/flavour-rpi.md`, `docs/box-asiair-plus-cm4.md`, `docs/box-touptek-stellavita-cm4.md`, `docs/box-raspberry-pi.md`.

## Credits

Nightbase builds on the work of **Joey Troy** ([@joeytroy](https://github.com/joeytroy))
and **OpenAstro** ([github.com/open-astro](https://github.com/open-astro),
[openastro.net](https://www.openastro.net/)), who did a great job of opening up
the ASIAIR Plus: the hardware inventory, the recovered device tree, the
mainline kernel bring-up, Bluetooth, the backup and recovery procedures, all in
[open-astro/araos-zwo-asiair-plus-rk3568](https://github.com/open-astro/araos-zwo-asiair-plus-rk3568)
and, for the Raspberry Pi CM4 version,
[open-astro/araos-zwo-asiair-plus-cm4](https://github.com/open-astro/araos-zwo-asiair-plus-cm4)
(both GPL-2.0). His YouTube channel, [JT Astro](https://www.youtube.com/@JTAstro),
is well worth watching. Nightbase reads those projects' documentation as a
source of hardware facts and reimplements what it needs; it copies none of
their code or files into any image or MIT file. Nightbase is an independent
project: OpenAstro and Joey Troy do not endorse it and are not responsible for
it. The ToupTek StellaVita (original model) box uses facts from
[open-astro/araos-touptek-stellavita-cm4](https://github.com/open-astro/araos-touptek-stellavita-cm4)
(GPL-2.0) the same way, with nothing copied. If you want a working
system on your ASIAIR Plus or StellaVita today, use theirs.

## What the base gives you

| Piece | Where | Status |
|---|---|---|
| Debian 13 root file system from a pinned `snapshot.debian.org` date, with Armbian's mainline kernel package pinned by SHA-256; as a tarball and as an ext4 image for the box's root partition | `build/`, `flavours/<flavour>/boxes/<box>/pins.env`, `docs/building.md` | builds in CI on arm64; two local builds gave identical results; **never booted on the rockchip flavour; the `rpi` flavour's CM4 image has** |
| A box description for programs: ports, LEDs, buzzer, button, radio, partitions | `/usr/share/nightbase/box.json`, schema in `schema/box.schema.json` | the hardware facts are unverified |
| A "ready" beep on boxes with a buzzer on a plain GPIO line (the ASIAIR Plus CM4): `nightbase-beep ready\|error\|test`, once per boot by `nightbase-beep-ready.service`; **off with `echo false \| sudo tee /etc/nightbase/buzzer.enabled`** | `docs/buzzer.md` | tested against a fake line only; **the buzzer pin and type are unverified** |
| 12 V power ports: links `/run/nightbase/power/dc1..dc4`, group `power`, the `nightbase-power` command, a boot-state service reading `/etc/nightbase/power/power.toml` (writable by group `power`) | `docs/power.md` | **all ports off by default**; tested against a fake sysfs only |
| First boot: Wi-Fi and Bluetooth firmware from **your own backup**, host name, login and hotspot, through a "seed" an installer writes to the box | `docs/seed-format.md` | tested against fake partitions only |
| A data partition: ext4, label `data`, at `/srv/data`, formatted only when you asked for it; on the `rpi` flavour grown to the end of the disk at boot | `docs/data-partition.md` | tested against fakes only |
| Removable drives: a card or a stick plugged in is mounted at `/media/astro/<label>` (FAT, exFAT, NTFS, ext4; never the root disk; never formatted or checked), unmounted with `systemd-umount` | `docs/removable-drives.md` | tested against fakes only |
| A hotspot (`10.42.0.1/24`, DHCP, no routing) with the name and password you chose; Ethernet by DHCP; `<hostname>.local` | `docs/network.md` | no hotspot exists until you give it a name and password |
| SSH with **no default password**: one user, `astro`, locked until the seed gives a password hash or a key; host keys made on each box | `docs/network.md` | |
| What a layer (your software, or SkyCtl) may rely on | `docs/layer-contract.md` | |
| A check that fails the build if any ZWO or Broadcom file is in the repository or the image | `build/check-forbidden.py` | runs in CI on the tree and on every built root file system |

Not there yet: the device tree and the boot image for the box's `boot`
partition (so nothing built here can boot a box yet), the image bundle and
layer tool, Bluetooth bring-up details, LEDs, buzzer and button services, and
the installer (SkyCtl Imager, a separate project). See `docs/roadmap.md`. The `rpi` flavour does
have a boot image (the whole disk, built in CI); it has booted on an ASIAIR Plus (CM4), not yet on a plain Raspberry Pi.

## Never in this repository or its images

No file from ZWO (kernel, modules, U-Boot, loader, the ASIAIR software) and no
Broadcom firmware (`fw_bcm43456c5_ag.bin`, `nvram_ap6256.txt`,
`BCM4345C5.hcd` or anything else under `brcm/`). The box needs three Broadcom
firmware files for Wi-Fi and Bluetooth; they are not in linux-firmware, so
they come from **the user's own backup of their own box**, at first boot,
through the seed. `build/check-forbidden.py` enforces this on every pull
request and on every image built.

## Building

The root file system builds on an arm64 Linux machine with Docker (GitHub's
`ubuntu-24.04-arm` runners, or a Mac with Apple silicon through Colima):

```sh
flavours/rockchip/build/build-rootfs.sh asiair-plus-rk3568 out/
```

See `docs/building.md`. The tests need Python 3.11 or later and nothing else:

```sh
python3 -m unittest discover -s tests -v
python3 build/check-forbidden.py --tree .
```

## Licences

- Build scripts, tools, schema and documentation: **MIT** (`LICENSE`).
- `flavours/*/kernel/` and `flavours/*/boxes/*/dts/`: **GPL-2.0**, each folder with its own
  `LICENSE`. Device trees and kernel patches go there and nowhere else.
- A built image is an aggregate: each Debian package and the kernel keep their
  own licences, and each build lists its packages and the sources it used.

See `NOTICE.md`.
