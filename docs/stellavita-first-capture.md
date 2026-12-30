# What to capture first from your StellaVita

For the owner of a ToupTek StellaVita (the original model, a Raspberry Pi CM4) who
wants to help finish the `touptek-stellavita-cm4` box (`docs/box-touptek-stellavita-cm4.md`).
**Everything here only looks; nothing changes the unit.** Do not accept a software
("Core") update from the app before you have the backup. Keep everything you
capture **private**: never post a serial number, a MAC address, a Wi-Fi name or
the backup itself (the backup contains ToupTek's software and your unit's
identity).

Which model do you have? The original is a CM4 with a USB-C port next to a card
slot; the StellaVita Pro (RK3588, an M.2 slot) is not covered here.

## 1. Before you power it on

Photos of the label, the ports and the packaging. Read the warranty card and the
terms: write down what they say about opening the case.

## 2. As received, with the stock software

Note the app and Core versions (the app's About or Misc settings), the buzzer pattern
at start-up and the shape of the Wi-Fi name (not the name itself). With a
multimeter, the voltage on each DC socket (a) at power-on, (b) after the app
connects, (c) after a shutdown from the app. This is what tells us what the ports
do at the stock power-on, and which socket is which `dc` number.

## 3. From a laptop on the unit's own Wi-Fi (passive)

The mDNS announcements (for example `dns-sd -B _services._dns-sd._udp`) and which
TCP ports answer (22, 5900, 445, 7624). Looking at which ports are open changes
nothing.

## 4. Open the back cover

Photograph the carrier board, the CM4's label (part number: RAM, eMMC size,
wireless), the two nRPIBOOT pads, the antenna lead and the buzzer.

## 5. Full eMMC backup with the SkyCtl Imager

The Imager's `backup` over rpiboot (`docs/guide-stellavita.md` in the Imager
repository): it only **reads** the eMMC; the gadget exposes the disk and nothing is
written. Keep the backup on an external disk, in a private folder, never in a
repository. Note the CM4's rpiboot serial **for yourself only**.

## 6. Read the backup, read-only

Loop-mount it read-only (`mount -o ro,loop`), or open it in the Imager. Read:

- the partition table;
- `config.txt` and `cmdline.txt` on the boot partition (the `dtoverlay`, `dtparam`
  and `gpio=` lines);
- the kernel version and the name of the vendor program under
  `/usr/local/`;
- where `renesas_usb_fw.mem` is, its size and its hash;
- whether any licence or serial files exist (their names only).

Then write the findings (never the files) into an issue on `skyctl-space/nightbase`:
the partition layout, the `config.txt` lines with no serial or address in them,
paths and sizes.

## 7. Logging in to the stock system (optional)

The stock system has a default SSH login that open-astro used. On **your own** unit,
looking around with it is acceptable to this project **only if it is strictly
read-only** (`ls`, `cat`, `dmesg`, `lsusb -t`, `pinctrl get`, `gpioinfo`): change no
setting, no file, no pin, install nothing, and never log in to a unit that is not
yours. Nothing here needs it: the backup holds the same files. Do not use it to
switch the ports.

## 8. Later, under Nightbase (not the stock system)

Map each socket to its GPIO with an LED or a meter and nothing connected, listen to the
buzzer, check `lsusb -t`, and look for the Renesas load in `dmesg`.
