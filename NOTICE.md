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
