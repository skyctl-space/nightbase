# The Raspberry Pi flavour

**Booted on an ASIAIR Plus (CM4) from v0.1.0-beta.2; never on a plain Raspberry Pi.**
Everything here that depends on a real Pi or an ASIAIR Plus unit and is not checked
in the `hardware-verification` issues is marked unverified.

One whole-disk image per box, built on Raspberry Pi OS Lite (Debian 13 "trixie",
arm64): Raspberry Pi's own kernel, firmware, bootloader files and package
archive, unchanged. Boxes: `asiair-plus-cm4` (`docs/box-asiair-plus-cm4.md`), `touptek-stellavita-cm4` (`docs/box-touptek-stellavita-cm4.md`, not verified on hardware) and
`raspberry-pi` (`docs/box-raspberry-pi.md`). They share the root file system
recipe and the packages; only `box.json`, the `config.txt` lines and, for the
ASIAIR Plus, one device-tree overlay differ.

## What the image is

- **Base**: Raspberry Pi OS Lite `2026-06-18-raspios-trixie-arm64-lite`, pinned
  by URL and SHA-256 in `flavours/rpi/pins.env` (the value Raspberry Pi
  publishes beside the file; the build refuses a mismatch). Kernels read from it:
  `6.18.34+rpt-rpi-v8` (Pi 3, 4, CM4) and `6.18.34+rpt-rpi-2712` (Pi 5).
  No Armbian, no kernel of ours.
- **What is changed** (`flavours/rpi/build/in-container.sh`, native arm64 in a
  chroot): `cloud-init`, `rpi-cloud-init-mods` and `userconf-pi` are removed (the
  seed does what they did, and there is no default user or password); Nightbase's
  two packages (`nightbase`, `nightbase-box-<box>`, `docs/flavours.md`) are
  installed; `rpi-eeprom-update`, `rpi-resize`, `regenerate_ssh_host_keys` and
  the user wizard are masked; SSH is enabled; `fstab` and `cmdline.txt` name
  the partitions by PARTUUID; the box's `config.txt` lines are appended in a
  marked block and its overlay is compiled onto the boot partition; a udev rule
  unblocks Bluetooth (Raspberry Pi OS kernels can leave it soft-blocked;
  unverified). The Wi-Fi hotspot is Nightbase's own (`docs/network.md`).
- **The EEPROM is never updated by the image.** `rpi-eeprom-update` would rewrite
  the CM4's bootloader by itself; a bad write is only recoverable with the case
  open. A person may run it by hand.
- **Disk layout** (GPT; `image.partitions` in `box.json`):

  | # | GPT name | What | Size in the image |
  |---|---|---|---|
  | 1 | `boot` | FAT32, firmware, kernels, `config.txt`, `cmdline.txt`, overlays | 512 MiB |
  | 2 | `rootfs` | ext4, `/` | 6 GiB (full: the file system fills it) |
  | 3 | `seed` | raw: the first-boot seed (`docs/seed-format.md`), zeroed after use | 16 MiB |
  | 4 | `data` | ext4, label `data`, `/srv/data`; **grows to the end of the disk at boot** | 256 MiB |

  GPT, not the MBR Raspberry Pi OS uses, so that the seed and data partitions
  are found by name exactly as on the rockchip flavour. **Unverified**: that the
  bootloader EEPROM of a given CM4 or Pi reads a GPT boot partition (Raspberry
  Pi documents GPT support for the Pi 4 family's EEPROM bootloader; the unit's
  EEPROM version is not known). If a unit refuses it, the answer is a hybrid
  MBR (`sgdisk --hybrid`) or an MBR layout, a change to `flavours/rpi/build/disk.py`.
- The root partition is 6 GiB and deliberately does not grow; big data goes on
  `/srv/data`, which takes the rest of the card or eMMC.

## Output of a build

| File | |
|---|---|
| `nightbase-rpi-<box>-<version>.img.zst` | the whole disk (about 6.5 GiB uncompressed; written to the start of the storage) |
| `manifest.json` | the image bundle manifest (design 15.4): box, base, the partitions and offsets, the seed's offset, checksums, sources; `"signature": null` |
| `rootfs.tar.zst` | the root partition only, for layers to build on |
| `packages.tsv`, `build-info.json`, `SHA256SUMS` | package list, inputs, checksums |

The forbidden-files check runs on the whole content (root and boot) and on the
root tarball. Broadcom's Wi-Fi and Bluetooth firmware that **Raspberry Pi OS's
own packages** ship (`firmware-brcm80211`, `bluez-firmware`) is let through by
exact path, from dpkg's file lists; any such file that no package owns is
refused. A ZWO file is refused whatever the lists say.

## Building

```sh
flavours/rpi/build/build-image.sh asiair-plus-cm4 out/
```

Arm64 Docker, privileged container (it loop-mounts the base image's two
partitions; no real disk is touched). CI does this on `ubuntu-24.04-arm`.
The image is not claimed to be bit-for-bit reproducible (FAT time stamps and
the base image's own contents); the root file system is built with fixed
UUIDs, hash seed and clock.

## First boot

1. Firmware reads `config.txt` (the box's lines), loads the kernel and
   `initramfs8`, root by PARTUUID.
2. `nightbase-seed.service` reads the seed partition: login, host name, hotspot,
   data request, boot options, and **firmware files from the person's backup**
   (the Renesas USB 3 firmware on the ASIAIR Plus).
3. `nightbase-power.service` makes the 12 V links and applies `power.toml` (all
   off); `nightbase-data.service` grows the data partition to the end of the disk
   and mounts it; the hotspot starts if the seed gave one.

## Unverified, all of it

Boot from GPT on the unit's EEPROM; the kernel command line and `initramfs8`
with `root=PARTUUID`; growing a partition and an ext4 online
(`sgdisk -e`, `sfdisk -N`, `resize2fs`); the Bluetooth rfkill rule; `include`
of a missing or empty file in `config.txt`; Wi-Fi AP mode in 5 GHz on the CM4's
radio.
