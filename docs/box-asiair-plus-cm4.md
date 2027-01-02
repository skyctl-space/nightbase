# ZWO ASIAIR Plus (Raspberry Pi CM4) (`asiair-plus-cm4`)

Flavour `rpi` (`docs/flavour-rpi.md`). **Booted on a real unit (from v0.1.0-beta.2,
2026-12-29); only what the `hardware-verification` issues record as checked
has run, the rest is unverified.** Hardware facts come from OpenAstro's notes
(`araos-zwo-asiair-plus-cm4`, GPL-2.0, credited in `NOTICE.md`; nothing is copied
from it) and from Raspberry Pi's documentation of the CM4.

## Hardware, as encoded in `box.json`

| | | Status |
|---|---|---|
| Module | Raspberry Pi CM4, 32 GB eMMC | OpenAstro's notes |
| 12 V outputs | GPIO 12, 13, 26, 18 = `dc1`..`dc4` | pins from OpenAstro; **which port on the case is which is not known** |
| Dimming | `dc1` (12), `dc2` (13), `dc4` (18) `can_dim: true`; `dc3` (26) on/off only | inference that 12, 13 and 18 are hardware-PWM pins on the BCM2711 and 26 is not; **unverified** |
| Buzzer | GPIO 19 | pin and type **verified on a live unit** (the owner, 2026-12-29): **passive**, a held level only clicks, it needs a tone, **1900 Hz, chosen by ear on a live unit, 2026-12-29** (`tone_hz` in box.json); left a plain GPIO, claimed by no driver; driven only by `nightbase-beep` as a plain output through libgpiod, never in a PWM function (`docs/buzzer.md`) |
| USB 3 | Renesas uPD72020x behind PCIe (`xhci-pci-renesas`), needs `renesas_usb_fw.mem` | OpenAstro; the firmware is a **file** on the stock root partition, see below |
| Wi-Fi | the CM4's own radio (CYW43455, `brcmfmac`) | the stock root file system carries the CYW43455 firmware (`brcmfmac43455`); the module variant is **still unconfirmed by part number** |
| Bluetooth | the same chip over UART | **works**: open-astro verified it on Raspberry Pi OS trixie on this carrier (powered on and scanning; the radio comes up soft-blocked by rfkill, `Powered: no`, and has to be unblocked at boot). Stock ZWO only disables it (`pi3-disable-bt`); Nightbase does not carry that line and runs `rfkill unblock bluetooth` at boot (`nightbase-radio.service`). Not verified by Nightbase itself |
| Antenna | **external** (`dtparam=ant2`) | **confirmed**: stock `config.txt` has `dtparam=ant2` and the owner confirms an external antenna (below) |
| LEDs, button, fan | none known | not documented upstream |

## 12 V ports: all off at power-on

Unlike OpenAstro's image (which drives the four lines high), Nightbase:

1. drives them **low** as soon as the firmware reads `config.txt`
   (`gpio=12,13,26,18=op,dl,pd`); before that line is read the pins keep the SoC's
   reset state (a pull-down on these GPIOs per the BCM2711 documentation;
   **unverified** on this board, and the board's own pull resistors are unknown);
2. gives each port a software-PWM chip with the kernel's own `pwm-gpio` driver
   (overlay `nightbase-asiair-plus`, `dts/`, GPL-2.0), named `/pwm-dc1` ..
   `/pwm-dc4`, starting low;
3. leaves the rest to the shared power layer (`docs/power.md`): links
   `/run/nightbase/power/dc1..dc4`, group `power`, `nightbase-power`, boot
   states in `/etc/nightbase/power/power.toml` (all `off`).

Software PWM is used for all four because the hardware channels are shared on
the BCM2711 (GPIO 12 and 18 are both PWM0 channel 0; GPIO 13 and 19, the buzzer, are
both channel 1), so the four ports could not be independent in hardware. `can_dim`
is only a statement about which ports the owner's notes call hardware-PWM
capable; the software driver could dim `dc3` too. A heater on a software-PWM
line sees a 100 Hz signal (`period_ns` 10 ms): fine for a dew heater, never use
it for anything that needs a clean frequency. Whether the ports actually
switch the right sockets is the first thing to check on a unit, with a meter
and nothing connected.

## USB 3 and `renesas_usb_fw.mem`

The ports sit behind a controller whose driver needs a firmware file the
kernel will not find in any Debian or Raspberry Pi package (checked: it is
not in Debian 13's firmware packages or in `linux-firmware`).

- **Not in the image, ever.** OpenAstro's copy has no stated licence and is not
  used. The forbidden-files check refuses the name.
- **From the seed**: the installer (SkyCtl Imager) reads it from the **person's
  own backup** of the stock system and puts it in the seed as
  `firmware/renesas_usb_fw.mem`. In the owner's stock backup (2026-12-28) it is a
  regular file, `/lib/firmware/renesas_usb_fw.mem` (13,012 bytes), on the root
  partition (ext4, label `ROOTFS`, partition 2): a file, not an EEPROM
  image. (The file itself is never committed here.) At first boot the seed installs
  it at `/usr/lib/firmware/renesas_usb_fw.mem` and reloads `xhci_pci`.
- **Fallback, by hand**: Renesas distributes firmware for these controllers on its own
  site, under its own licence; the person gets the file for their chip
  revision, copies it to `/usr/lib/firmware/renesas_usb_fw.mem` over SSH
  (Ethernet or Wi-Fi work without it), then
  `sudo modprobe -r xhci_pci xhci_pci_renesas && sudo modprobe xhci_pci` or reboots.
- **Without it: the USB 3 ports are dead** (everything that hangs off them:
  cameras, mounts, drives). The box still boots; Ethernet, Wi-Fi, SSH and the
  12 V ports work. `dmesg | grep -i renesas` says what the driver wants.

## Antenna

**External.** ZWO's stock `config.txt` has `dtparam=ant2` and the owner confirms
that the board has an external antenna (read from the stock backup, 2026-12-28).
The box's default is therefore `dtparam=ant2`, written by the image to
`/boot/firmware/nightbase-user.txt` (`box.json`, `boot_config.defaults`), **not** to
the `config.txt` lines: the file holds exactly one antenna line. The seed can
switch it:

- in the seed: `"boot": {"antenna": "internal" | "external"}` writes
  `dtparam=ant1` or `dtparam=ant2` to `/boot/firmware/nightbase-user.txt`
  (applied at the **next boot**). The seed **rewrites the whole file**, so
  there is never both `ant1` and `ant2` in it; or
- by writing that file on the boot partition from a computer (one antenna line); or
- on the running box, by `nightbase-box antenna-internal` / `antenna-external` (`docs/box-command.md`), which rewrites only that line;
  the choice the running system started with is in `/run/nightbase/boot-config.json`.

## The stock system, as read from the owner's backup (2026-12-28)

Nothing from the backup is in this repository; these are facts only.

- **Disk**: MBR. `BOOT` (FAT, 100 MiB), `ROOTFS` (ext4, 6.5 GiB), `PI` (ext4,
  512 MiB, `/home/pi`), and an extended partition holding `ASIAIR` (FAT, 20 GiB,
  shared over Samba as the image storage) and swap (2 GiB).
- **System**: Raspberry Pi OS of 2020-12-02 (Debian 10.7), kernel 5.10.27-v7l
  (32-bit), read-only root.
- **Stock `config.txt`**: `dtparam=ant2`; `dtoverlay=dwc2,dr_mode=otg`;
  `pi3-disable-bt` (Bluetooth off in stock only; it works, see above); `enable_uart=1`; I2C on;
  `gpio=18,12,13,26=op,dh,pu`: **ZWO drives the four 12 V lines HIGH at boot**.
  Nightbase deliberately drives them **low** (`op,dl,pd`).

## Data partition on a 32 GB eMMC

The image's data partition is 256 MiB with an ext4 file system labelled `data`;
at every boot, if it is the last partition and there is free space behind it,
`nightbase-data.service` moves the GPT's backup header to the end of the disk
and grows the partition and the file system (online) to the end:
about 24 GiB on a 32 GB eMMC after the 6 GiB root. It never formats (the file
system is already there and Nightbase's). The root stays 6 GiB; the other
option, growing the root over the whole eMMC, was not taken because it would
mix applications' recordings with the system and make the root file system the
thing that fills up. Recording to `/srv/data` is therefore the supported way.
eMMC write speed and wear are not measured.

## Installing

Not Nightbase's job: SkyCtl Imager. The case is opened once to short the two
nRPIBOOT pads, a **full backup of the eMMC via rpiboot is required before the
first flash**, the image is written as a USB disk, then the seed is written
raw to partition 3 (`manifest.json` says where). Whether the unit's EEPROM
boots the GPT layout is the first thing the first flash will tell.

## Credits

Joey Troy and OpenAstro (JT Astro) opened up this hardware; see `NOTICE.md`.
Nightbase is independent; OpenAstro does not endorse it. If you want a working
system on your ASIAIR Plus today, use theirs.

## Open questions

1. Does the unit's bootloader EEPROM boot a GPT disk?
2. Which socket on the case is `dc1` .. `dc4`; do they switch with the lines low?
3. ~~Where does the stock system keep the Renesas firmware?~~ Answered: a file on the stock root partition (above). Does the file work with Raspberry Pi's current kernel driver (unverified)?
4. ~~Internal or external antenna~~ Answered: external. Is the module a wireless variant (part number)? The stock system carries the CYW43455 firmware.
5. ~~Bluetooth~~ Answered by open-astro: it works on this carrier (stock only disables it). Does it work with Nightbase's image (unverified)?
6. LEDs, button, fan: none documented.
