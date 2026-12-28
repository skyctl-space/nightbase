# Roadmap

Nightbase has **never been booted on hardware**. This page says what exists,
what is next and what nobody has checked.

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

## Next

1. **The device tree** for the ASIAIR Plus in `flavours/rockchip/boxes/asiair-plus-rk3568/dts/`
   (GPL-2.0), with the kernel's own `pwm-gpio` driver for the ports, and the
   **boot image** for the `boot` partition (kernel, device tree, initramfs).
   Then a first boot on a real unit, by the owner, with the way back to stock
   checked first.
2. The root file system as an ext4 image for the `rootfs` partition and the
   image bundle (`manifest.json`, section 15.4 of the design) for SkyCtl
   Imager.
3. The layer tool (put packages on a pinned base release, repack) and the
   base's own apt component for its packages.
4. Bluetooth bring-up (the controller needs a retried power-on after attach,
   per OpenAstro's notes), LEDs, buzzer, button, USB port power.
5. A weekly second build compared with `diffoscope`.

## Unverified (all of it, on hardware)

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
