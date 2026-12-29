# Raspberry Pi 4 / Pi 5 (`raspberry-pi`)

Flavour `rpi` (`docs/flavour-rpi.md`). **Never booted on any Raspberry Pi.** A
plain Pi on an SD card or a USB drive, for people who want Nightbase's base
without an ASIAIR.

- Same image as `asiair-plus-cm4`: Raspberry Pi OS Lite arm64 with Raspberry
  Pi's kernel and firmware (the base supports the Pi 3, 4, 5 and the CMs; Nightbase
  targets the Pi 4 and 5), the same GPT layout, the same shared packages.
- **Pi 5**: the boot partition carries `kernel_2712.img`, `initramfs_2712` and
  `bcm2712-rpi-5-b.dtb` next to the Pi 4 ones (the build refuses a base image without
  them), `config.txt` keeps `auto_initramfs=1`, and the kernel `6.18.34+rpt-rpi-2712` is
  installed. `box.json`'s `soc` names the BCM2711 only; nothing reads it for the boot.
  Never booted on a Pi 5.
- **No 12 V ports, no buzzer, no extra firmware**: `box.json` lists no power
  outputs (the power layer is installed and reports none). The Wi-Fi and Bluetooth
  are the Pi's own, with the firmware Raspberry Pi OS ships.
- **No ASIAIR GPIO lines in `config.txt`**: those pins may belong to a HAT. The
  box's fragment adds nothing and no overlay is installed.
- Write the image to a card or drive of at least 8 GB (the data partition grows
  to the end); then write the seed raw into partition 3 (`manifest.json` gives
  its offset) or let an installer do it. Raspberry Pi Imager can write the image
  but not the seed.
- **Unverified**: that the Pi's bootloader boots the GPT layout from an SD card
  or USB (the Pi 5 and recent Pi 4 firmware are expected to; an old Pi 4 EEPROM
  may not: update it with Raspberry Pi's own tools first, which Nightbase never
  does for you), and everything listed in `docs/flavour-rpi.md`.
