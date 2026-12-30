# ToupTek StellaVita, original model (Raspberry Pi CM4) (`touptek-stellavita-cm4`)

Flavour `rpi` (`docs/flavour-rpi.md`). **Not verified on hardware: never booted; no
part of this has run on a real unit.** `verified_on_hardware` is `false` in
`box.json` until somebody has booted Nightbase on a real StellaVita and checked
every field below (`docs/stellavita-first-capture.md` says what to capture first).

**Only the original StellaVita** (a Raspberry Pi Compute Module 4) is covered. The
StellaVita Pro (Rockchip RK3588) is a different board with nothing public to build
on; it is not supported and not planned. Nightbase does not talk to ToupTek's own
software or protocol in any way: it replaces the system, after a full backup.

Hardware facts come from the notes of the open-astro project
(`araos-touptek-stellavita-cm4`, GPL-2.0, credited in `NOTICE.md`; nothing is copied
from it) and from Raspberry Pi's documentation of the CM4. "ToupTek" and
"StellaVita" are ToupTek's names, used here only to say which hardware this is for;
Nightbase is not affiliated with or endorsed by ToupTek.

## Hardware, as encoded in `box.json`

| | | Status |
|---|---|---|
| Module | Raspberry Pi CM4 (the unit open-astro inspected: 4 GB RAM, 32 GB eMMC) | open-astro's notes; other units may differ |
| 12 V outputs | GPIO 18, 10, 17, 4 = `dc1`..`dc4` | pins from open-astro, **unverified**; which port on the case is which is not known |
| Dimming | all four `can_dim: true`, in software (`pwm-gpio`, 100 Hz) | the stock app dims in software too; whether a heater tolerates it is up to the heater |
| USB hub power | GPIO 9 and 11, **held high** | open-astro's notes: they power the internal USB hub; **unverified**. Never a port, never shown by `nightbase-power` |
| Buzzer | GPIO 12, assumed **passive** | open-astro: a piezo bit-banged on GPIO 12 (no ALSA). Passive and the tone are **assumptions**, copied from the ASIAIR box |
| USB 3 | Renesas uPD720201 behind PCIe, needs `renesas_usb_fw.mem` | open-astro; the firmware comes from the unit's own backup, see below |
| USB 2 and card reader | two USB 2.0 ports and a microSD reader (a USB reader, **not** a boot card) on an internal hub on the CM4's `dwc2` controller | needs `dtoverlay=dwc2,dr_mode=host` and GPIO 9 and 11 high |
| Wi-Fi, Bluetooth | the CM4's own radio (CYW43455) | module variant by part number unconfirmed; Bluetooth not checked on this board |
| Antenna | **external** (`dtparam=ant2`) | open-astro; the default, switchable like the ASIAIR box (`boot_config`). There is no reliable way to detect a missing antenna |
| LEDs, button, fan | none known | |

## 12 V ports: all off at power-on

Open-astro's image drives the four lines **high** at power-on. Nightbase does the
opposite, as on the ASIAIR box (`docs/box-asiair-plus-cm4.md`): `gpio=18,10,17,4=op,dl,pd`
drives them low as soon as the firmware reads `config.txt`, the overlay
`nightbase-touptek-stellavita` (`dts/`, GPL-2.0) gives each a software-PWM chip
named `/pwm-dc1` .. `/pwm-dc4` starting low, and the shared power layer
(`docs/power.md`) does the rest: `/run/nightbase/power/dc1..dc4`, boot states in
`/etc/nightbase/power/power.toml` (all `off`). The state of the ports at the *stock*
power-on, and during a stock shutdown, is not known (open-astro's notes and the
stock `config.txt` disagree); measure it with a meter before connecting a heater.

## The USB hub lines (GPIO 9 and 11)

They are held high by one `config.txt` line, `gpio=9,11=op,dh`, from the moment the
firmware reads it. They are not in `power_outputs`, the overlay does not mention
them (the SPI pins these GPIOs default to are unused), and nothing in Nightbase
drives them afterwards. They are listed in `box.json` under `usb_power` only so
that people and programs know what they are. A wrong image is the way to lose
them: an ASIAIR image on a StellaVita leaves them alone (no hub, no USB 2 ports,
no card reader), and this one on an ASIAIR Plus CM4 would drive two unmapped
lines high. That is why the SkyCtl Imager identifies the box from its backup
before it writes.

## Buzzer

The same `nightbase-beep` as the ASIAIR box (`docs/buzzer.md`): a plain GPIO output
through libgpiod, never a PWM function (GPIO 12 is a hardware-PWM pin on the BCM2711
and shares a channel with GPIO 18, `dc1`; `dc1` uses software PWM, so the two never
collide). Same ready and error patterns, 1900 Hz and 1200 Hz. **Not heard on a
unit**: whether the part is passive, and whether the tones sound right, are open.

## USB 3 and `renesas_usb_fw.mem`

Exactly as on the ASIAIR box: **never in an image, never in this repository**. The
SkyCtl Imager reads it from the unit's own backup into the seed
(`firmware/renesas_usb_fw.mem`), and first boot installs it. The stock system loads
it through a service of its own, so the file should be on the stock root partition
(**unverified**; the first capture settles it). Without it the two USB 3 ports are
dead; the box still boots, and Ethernet, Wi-Fi, SSH, the 12 V ports and the USB 2
ports work.

## Installing

Not Nightbase's job: the SkyCtl Imager. The back cover is opened once to short the
two nRPIBOOT pads next to the SD slot; a **full backup of the eMMC via rpiboot is
required before the first write**; the Imager reads that backup, checks that it is
a StellaVita, and only then writes the image. There is no jailbreak and no
exploit: this is Raspberry Pi's documented USB boot. The backup is the only way
back to the stock system; ToupTek's is not downloadable. Opening the case may
affect the warranty (unknown).

## Credits

Joey Troy and open-astro (JT Astro) published the hardware facts; see `NOTICE.md`.
Nightbase is independent; open-astro does not endorse it. If you want a working
system on your StellaVita today, use theirs.

## Open questions

1. Which socket is `dc1` .. `dc4`; do they switch with the lines low; what do they do at the stock power-on?
2. Are GPIO 9 and 11 really the hub's power, and does the hub come up in time with them high from `config.txt`?
3. Is the buzzer passive; which tone sounds right?
4. Where is `renesas_usb_fw.mem` on the stock root partition, and does it work with Raspberry Pi's current driver?
5. Does the unit's bootloader EEPROM boot the GPT layout? Is secure boot off?
6. Does rpiboot still work with `dwc2` in host mode? (It did for open-astro.)
7. Is the antenna external only? Which CM4 variant (RAM, eMMC, wireless) do other units carry?
