# Notices

## Licences in this repository

| Path | Licence |
|---|---|
| everything not listed below | MIT, `LICENSE` |
| `flavours/*/kernel/` | GPL-2.0, the folder's `LICENSE` |
| `flavours/*/boxes/*/dts/` | GPL-2.0, the folder's `LICENSE` |

Code under GPL-2.0 stays in those folders. Nothing from a GPL-2.0 source is
pasted into an MIT file. A file taken from another project keeps its own
header and is listed here.

## Upstream: OpenAstro

The ASIAIR Plus (RK3568) support is based on the hardware knowledge published
by Joey Troy ([@joeytroy](https://github.com/joeytroy)) and OpenAstro
([github.com/open-astro](https://github.com/open-astro),
[openastro.net](https://www.openastro.net/), YouTube
[JT Astro](https://www.youtube.com/@JTAstro)) in
[open-astro/araos-zwo-asiair-plus-rk3568](https://github.com/open-astro/araos-zwo-asiair-plus-rk3568),
licensed GPL-2.0.

What Nightbase uses from it, as facts, reimplemented:

- the partition layout of the ASIAIR Plus eMMC (partition names and roles);
- the pin map: the four 12 V ports on GPIO4_C6, C5, C2 and C3, the LEDs, the
  buzzer, the button and the USB power enables, and the device-tree node names
  `pwm-dc1` to `pwm-dc4`, `pwm-buzzer` and the LED labels `airplus:*` of its
  mainline-style device tree;
- the Wi-Fi and Bluetooth chip (AP6256: BCM43456 and BCM4345C5) and the names
  of the three firmware files the stock system holds;
- the Armbian kernel package it pins (`linux-image-current-rockchip64`
  6.18.43, SHA-256 checked again by this project).

No file of that repository is copied here. No file of it is in any image.
OpenAstro does not endorse Nightbase.

### The ASIAIR Plus (Raspberry Pi CM4)

The `asiair-plus-cm4` box uses facts from
[open-astro/araos-zwo-asiair-plus-cm4](https://github.com/open-astro/araos-zwo-asiair-plus-cm4)
(GPL-2.0; Joey Troy, OpenAstro, JT Astro): the module (CM4 with 32 GB eMMC), the
four 12 V outputs on GPIO 12, 13, 26 and 18, the buzzer on GPIO 19, the USB 3
controller (Renesas uPD72020x, `xhci-pci-renesas`, needing `renesas_usb_fw.mem`),
and that the board is flashed through the CM4's USB boot with the nRPIBOOT pads
shorted. Nightbase reimplements what it needs (its own overlay, its own
`config.txt` lines, its own build); it copies none of that repository's scripts,
and **does not use its copy of the Renesas firmware** (no stated licence): the
firmware comes from the user's own backup through the seed. Where Nightbase
differs on purpose: the 12 V outputs are driven low (off) at power-on.
OpenAstro does not endorse Nightbase.

The external antenna (`dtparam=ant2`), the stock disk layout and the place of
`renesas_usb_fw.mem` were read by the project owner from their own backup of
their ASIAIR Plus on 2026-12-28. Only those facts are used; no file from the
backup is in this repository.

That Bluetooth works on this carrier (the radio comes up soft-blocked and is
unblocked at boot) is a fact from the release notes of open-astro/araos-zwo-asiair-plus-cm4,
used as a fact only; no code is copied.

### The ToupTek StellaVita (Raspberry Pi CM4, original model)

The `touptek-stellavita-cm4` box uses facts from
[open-astro/araos-touptek-stellavita-cm4](https://github.com/open-astro/araos-touptek-stellavita-cm4)
(GPL-2.0; Joey Troy, OpenAstro, JT Astro) and the notes of its AlpacaBridge power-port
driver: the module (CM4, inspected with 4 GB RAM and 32 GB eMMC), the four 12 V outputs
on GPIO 18, 10, 17 and 4, GPIO 9 and 11 as the power of the internal USB hub, the
buzzer on GPIO 12, the Renesas uPD720201 USB 3 controller needing `renesas_usb_fw.mem`,
the external antenna (`dtparam=ant2`), the `dwc2` host mode for the internal USB 2
hub, and that the board is flashed through the CM4's USB boot with the nRPIBOOT pads
shorted. Nightbase reimplements what it needs (its own overlay and `config.txt` lines);
it copies **no** script, file or code from that repository or from AlpacaBridge
(AGPL-3.0), **nothing from its `hardware/` folder** (ToupTek's files, published without
a licence) and **not its copy of the Renesas firmware**: the firmware comes from the
unit's own backup through the seed. Where Nightbase differs on purpose: the 12 V outputs
are driven low (off) at power-on, and the hub lines are kept apart from the ports.
OpenAstro does not endorse Nightbase. "ToupTek", "StellaVita" and "AstroStation" are
ToupTek's names, used only to say which hardware the box is for; Nightbase is not
affiliated with or endorsed by ToupTek.

## Raspberry Pi OS

The `rpi` flavour's images are Raspberry Pi OS Lite (arm64, Debian 13), pinned
by SHA-256 in `flavours/rpi/pins.env`, as published by Raspberry Pi Ltd. Its
kernel (the Linux kernel, GPL-2.0, <https://github.com/raspberrypi/linux>),
firmware and packages keep their own licences (`/usr/share/doc/*/copyright`,
`LICENCE.broadcom` on the boot partition). Nightbase changes the image by
installing its own packages and files and removing a few Raspberry Pi packages
(`flavours/rpi/build/in-container.sh`); it is not endorsed by Raspberry Pi Ltd.

## Kernel

The ASIAIR Plus image installs Armbian's `linux-image-current-rockchip64`
package, pinned by version and SHA-256 in
`flavours/rockchip/boxes/asiair-plus-rk3568/pins.env`. It is GPL-2.0; its source is Armbian's
build framework (<https://github.com/armbian/build>) at the version in the
package name, and the Linux kernel 6.18.43. Each build records the package
URL and checksum.

## Debian

The root file system is Debian 13 from `snapshot.debian.org` at the date
pinned in `pins.env`. Each package keeps its own licence
(`/usr/share/doc/*/copyright` in the image). Only Debian's `main` component
is used: no `non-free-firmware`.

## Firmware that is never here

The box's Wi-Fi and Bluetooth firmware (Broadcom) and anything from ZWO's
system are never in this repository or an image. They are read from the
user's own backup at install time (`docs/seed-format.md`).
