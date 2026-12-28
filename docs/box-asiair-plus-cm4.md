# ZWO ASIAIR Plus (Raspberry Pi CM4) (`asiair-plus-cm4`)

Flavour `rpi` (`docs/flavour-rpi.md`). **Never booted; no part of this has run on
a real unit.** Hardware facts come from OpenAstro's notes
(`araos-zwo-asiair-plus-cm4`, GPL-2.0, credited in `NOTICE.md`; nothing is copied
from it) and from Raspberry Pi's documentation of the CM4.

## Hardware, as encoded in `box.json`

| | | Status |
|---|---|---|
| Module | Raspberry Pi CM4, 32 GB eMMC | OpenAstro's notes |
| 12 V outputs | GPIO 12, 13, 26, 18 = `dc1`..`dc4` | pins from OpenAstro; **which port on the case is which is not known** |
| Dimming | `dc1` (12), `dc2` (13), `dc4` (18) `can_dim: true`; `dc3` (26) on/off only | inference that 12, 13 and 18 are hardware-PWM pins on the BCM2711 and 26 is not; **unverified** |
| Buzzer | GPIO 19 | OpenAstro heard it on a live unit; left a plain GPIO, claimed by no driver |
| USB 3 | Renesas uPD72020x behind PCIe (`xhci-pci-renesas`), needs `renesas_usb_fw.mem` | OpenAstro; see below |
| Wi-Fi, Bluetooth | the CM4's own radio (CYW43455) if the module has wireless | **not known**: the module variant fitted is not documented |
| Antenna | internal or external (`dtparam=ant1` / `ant2`) | **unknown**, left as an option (below) |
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
  own backup** of the stock system (whether the stock system holds it as a
  file, or the controller has its own EEPROM, is **unconfirmed**) and puts it
  in the seed as `firmware/renesas_usb_fw.mem`. At first boot the seed installs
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

If ZWO's carrier uses the CM4's external antenna connector, `dtparam=ant2` is
needed; whether it does is **unknown**. The default is the firmware's default
(neither line written). It is an option, not a decision:

- in the seed: `"boot": {"antenna": "internal" | "external"}` writes
  `dtparam=ant1` or `dtparam=ant2` to `/boot/firmware/nightbase-user.txt`
  (applied at the **next boot**); or
- by writing that file on the boot partition from a computer; `config.txt`
  includes it.

Open: read ZWO's `config.txt` in the person's backup and set the right default.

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
3. Where does the stock system keep the Renesas firmware (or does the chip have its own)?
4. Internal or external antenna; is the CM4 a wireless variant?
5. Does the carrier use UART0 for something that conflicts with Bluetooth?
6. LEDs, button, fan: none documented.
