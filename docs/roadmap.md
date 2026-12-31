# Roadmap

The `rpi` flavour's ASIAIR Plus (CM4) image has booted on a real unit (from
v0.1.0-beta.2, 2026-12-29: USB 3, the data partition, the SD slot, the buzzer
and Bluetooth scan were seen; see the 1.0 issues for what is still open). The
Raspberry Pi box and the RK3568 flavour have **never been booted on hardware**.
This page says what exists, what is next and what nobody has checked. Latest
release: v0.1.0-beta.4 (2026-12-30), whose antenna verbs (`nightbase-box`) are
not yet run on hardware.

## Stage 1 (this repository today)

- Repository layout, licences (MIT; GPL-2.0 only in `flavours/*/kernel/` and `flavours/*/boxes/*/dts/`).
- The box description schema (`schema/box.schema.json`) and the ASIAIR Plus
  (RK3568) box file.
- The root file system build: Debian 13 from a pinned `snapshot.debian.org`
  date, Armbian's kernel package pinned by SHA-256, `SOURCE_DATE_EPOCH`,
  built in GitHub Actions on arm64.
- The forbidden-files check, on the repository and on every built root file
  system.
- First boot: the seed (firmware from the user's own backup, host name,
  login, hotspot), SSH host keys, the data partition.
- The 12 V ports: links, group, CLI, boot-state service, all off by default.
- The hotspot service.
- One repository, two flavours (`rockchip`, `rpi`); the shared parts are
  Nightbase's own packages (`docs/flavours.md`).
- **The `rpi` flavour**: Raspberry Pi OS Lite base pinned by SHA-256, a
  whole-disk GPT image per box (`asiair-plus-cm4`, `raspberry-pi`), the image
  bundle manifest, the Renesas USB 3 firmware and the antenna through the
  seed, the data partition growing to the end of the disk, built natively on
  arm64 in CI (`docs/flavour-rpi.md`). Booted on a real CM4 unit; **never
  booted on a plain Raspberry Pi.**

## Next

1. **The device tree** for the ASIAIR Plus in `flavours/rockchip/boxes/asiair-plus-rk3568/dts/`
   (GPL-2.0), with the kernel's own `pwm-gpio` driver for the ports, and the
   **boot image** for the `boot` partition (kernel, device tree, initramfs).
   Then a first boot on a real unit, by the owner, with the way back to stock
   checked first.
2. For the rockchip flavour: the root file system as an ext4 image for the
   `rootfs` partition (exists) and its image bundle manifest (the `rpi`
   flavour's `manifest.json` is the model); the `rpi` flavour needs a first
   boot on a real CM4 unit and a plain Pi, by the owner, with the full eMMC
   backup (rpiboot) made first.
3. The layer tool (put packages on a pinned base release, repack) and the
   base's own apt component for its packages.
4. Bluetooth bring-up (the controller needs a retried power-on after attach,
   per OpenAstro's notes), LEDs, button, USB port power. (The buzzer has a first version: `nightbase-beep`,
   `docs/buzzer.md`; a switch from the layer's own settings, through the planned
   `nightbase-box` verbs, is still to do.)
5. A weekly second build compared with `diffoscope`.

## Unverified (all of it, on hardware)

Raspberry Pi flavour (`docs/flavour-rpi.md`, `docs/box-asiair-plus-cm4.md`):

- That a CM4's (or a Pi's) bootloader EEPROM boots a GPT disk; that `root=PARTUUID`
  with Raspberry Pi OS's `initramfs8` works with it.
- That the 12 V lines stay low from reset to the power layer, that
  `dc1`..`dc4` are the sockets they are named after, and that the `pwm-gpio`
  overlay probes on Raspberry Pi's kernel; which pins can dim.
- That the unit's USB 3 ports work after the seed installs
  `renesas_usb_fw.mem` and `xhci_pci` is reloaded; it is a file on the stock root partition (read from the owner's backup).
- The CM4's antenna is external (`dtparam=ant2`, read from the stock backup): that the seed's `internal` choice overrides it; whether the CM4 fitted has wireless by part number; that Bluetooth powers on with Nightbase's image (open-astro verified it on their trixie image; stock only disables it).
- Growing the data partition online at boot on a 32 GB eMMC.
- That removing cloud-init, `userconf-pi` and the first-boot resize leaves a
  system that boots and has no login until the seed gives one.

RK3568:

- That the box boots at all with this root file system and Armbian's kernel.
- The device-tree node names (`/pwm-dc1` ...) the power tools look for: they
  are the names in OpenAstro's unbuilt mainline-style tree.
- That brcmfmac and btbcm load the seeded firmware under the names in
  `box.json`, and that reloading the modules after the seed works.
- That the hotspot starts on this radio in 5 GHz on channel 36.
- That `x-systemd.growfs` grows the root on the `rootfs` partition.
- The kernel's configuration was read (`flavours/rockchip/kernel/README.md`: `pwm-gpio` is a
  module, LEDs and keys are built in, `pwm-beeper` is off), but none of it
  has run on the box.
