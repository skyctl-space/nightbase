# The first-boot seed

The published image holds no firmware and no personal settings. An installer
(SkyCtl Imager, or a person with `nightbase-seed make` on Linux) packs both
into a small **seed** and writes it **raw** to the box's seed partition
(`seed.partlabel` in `box.json`; `swap` on the ASIAIR Plus). No file system
code is needed on the computer that writes it.

At first boot, `nightbase-seed.service` (before NetworkManager, Bluetooth and
SSH) reads it once, installs what it holds, overwrites it with zeros (it held
a password hash and the hotspot key) and turns the partition back into what it
was for (`after_use`: `mkswap` on the ASIAIR Plus). The result is recorded in
`/var/lib/nightbase/seed.json` (no secrets in it); once the seed was used (or none was
there) the service does nothing at later boots; an invalid seed is read again
(section at the end).

**Not verified on hardware.** Tested against fake partitions only.

## Where the firmware comes from

The ASIAIR Plus needs three Broadcom files for Wi-Fi and Bluetooth that are
not in linux-firmware and that Nightbase may not distribute. They are in the
stock system's root file system on the user's own box, so the installer reads
them **from the user's own backup** of that box and puts them in the seed.
`box.json` lists them (`firmware`: the name in the seed, where they are
installed, whether they are required). On the ASIAIR Plus none is required:
without them the box has Ethernet but no Wi-Fi or Bluetooth.

## Other firmware: the ASIAIR Plus (CM4)

On the Raspberry Pi CM4 version the Wi-Fi and Bluetooth firmware come with
Raspberry Pi OS. What is missing is the **USB 3 controller's** firmware
(`renesas_usb_fw.mem`, `for: "usb"` in `box.json`): not in the image, not
required, and without it the USB 3 ports stay dead (`docs/box-asiair-plus-cm4.md`).
On the stock system it is a regular file, `/lib/firmware/renesas_usb_fw.mem`
(13,012 bytes), on the root partition (ext4, label `ROOTFS`, partition 2) of
the person's backup: the installer reads it there.
When it is in the seed it is installed at `/usr/lib/firmware/` by
`nightbase-seed-firmware.service`, which runs **before udev's coldplug**
(`Before=systemd-udev-trigger.service`; it finds the seed partition through
`blkid`, not udev's links), so the driver's first probe already finds the file.
If a device listed in the file's `probe` entry in `box.json` still has no driver
when `nightbase-seed.service` has applied the seed, only that device is probed
again (`drivers_probe`); other firmware kinds reload their module. After the
seed, `nightbase-seed check` logs a warning for any firmware file `box.json`
lists that is still missing.

**Every later boot.** The Renesas driver probes from the initramfs, before the root
partition's `/lib/firmware` is visible, so on a boot after the first it can fail with
`-2` even though the file is there. Two things fix it: `nightbase-usb-reprobe.service`
(after udev's coldplug and `local-fs.target`, before `sysinit.target`) runs
`nightbase-seed reprobe`, which probes again any `probe` device that has no driver while
its firmware file is installed (the same `reprobe_devices` as `apply`; nothing on a
bound device, a missing file or a box without the device); and
`nightbase-initramfs-firmware.service` runs `nightbase-seed initramfs`, which runs
`update-initramfs -u` once whenever the installed firmware changed, so the hook
`/usr/share/initramfs-tools/hooks/nightbase-firmware` carries the file into the
initramfs and the first probe succeeds. The chip may keep its firmware until power is
removed; on a cold boot it always needs the upload.

## Layout

All integers little-endian.

| Offset | Size | Field |
|---|---|---|
| 0 | 16 | magic `NIGHTBASE-SEED\0\0` |
| 16 | 4 | format version, `1` |
| 20 | 4 | flags, `0` |
| 24 | 8 | payload length in bytes (at most 16 MiB) |
| 32 | 32 | SHA-256 of the payload |
| 64 | 4032 | zeros |
| 4096 | length | payload: an uncompressed POSIX tar |

A partition without the magic has no seed: nothing is changed (the stock
swap signature, for example, is left alone). A seed whose checksum does not
match is refused and **left as it is**, so it can be written again; the state
file says `invalid`.

## Payload members

Only regular files; anything else, or any other name, refuses the whole seed.

| Member | |
|---|---|
| `settings.json` | required, below |
| `firmware/<seed_name>` | one per file in `box.json`'s `firmware` list, optional unless `required` |

## settings.json

```json
{
  "format": 1,
  "box": "asiair-plus-rk3568",
  "hostname": "nightbase",
  "timezone": "Europe/Madrid",
  "login": {
    "password_hash": "$y$...",
    "authorized_keys": ["ssh-ed25519 AAAA... me@laptop"]
  },
  "wifi": {"country": "ES", "networks": [{"ssid": "Home", "psk": "..."}]},
  "hotspot": {"ssid": "...", "psk": "...", "country": "ES", "band": "a", "channel": 36},
  "data": {"format": true}
}
```

| Field | Rule | Effect |
|---|---|---|
| `format` | `1` | |
| `box` | must equal the box's id | a seed for another box is refused |
| `hostname` | lower-case letters, digits, `-`, at most 63 | `/etc/hostname`, `/etc/hosts`; the box answers at `<hostname>.local` |
| `timezone` | a zone name | `/etc/localtime`; default UTC |
| `login.password_hash` | a crypt(3) hash (`$y$` yescrypt or `$6$` SHA-512). **A plain password is refused.** | password of the user `astro` (console, SSH, sudo) |
| `login.authorized_keys` | OpenSSH public key lines | `~astro/.ssh/authorized_keys` |
| `wifi` | `country` ISO 3166 two letters | `/etc/nightbase/network.d/country`: the regulatory country. Without one the Wi-Fi radio stays soft-blocked (`nightbase/radio.py`), so set it whenever Wi-Fi is used, hotspot or not. Wins over `hotspot.country`. `networks`: see below |
| `hotspot` | `ssid` 1 to 32 bytes, `psk` 8 to 63 printable ASCII, `country` ISO 3166 two letters (needed only when there is no `wifi.country`; older seeds carry it here), `band` `a` or `bg`, `channel` | the hotspot profile (`docs/network.md`) |
| `boot` | only on boxes whose `box.json` has `boot_config`; the ASIAIR Plus (CM4): `{"antenna": "internal"\|"external"}` | written as `dtparam=ant1` or `ant2` to `/boot/firmware/nightbase-user.txt`; **takes effect at the next boot**; the file is rewritten whole, so it holds one antenna line; without a `boot` setting it holds the box's default (the CM4 box: `dtparam=ant2`, external, as stock) |
| `data.format` | boolean | ask the first boot to format the data partition (`docs/data-partition.md`). The installer sets it only after the person confirmed their pictures are copied off. |

`wifi.networks` (a list of **exactly one** entry; owner's decision 2027-01-02: a box knows one home network plus its hotspot, never a list, because a box with several known networks is unpredictable about where it attaches; the key stays a list so older seeds still parse, and **a seed with more than one entry is refused** with an error in the first-boot log, never silently cut to one): the person's **home Wi-Fi**, so a new box joins it at
first boot with no Ethernet. Each entry is `{"ssid": ..., "psk": ...}`: `ssid` 1 to 32 bytes (no control
characters, backslash, or leading or trailing spaces; not digits and `;` only, which NetworkManager reads as
a byte list), `psk` 8 to 63 printable ASCII characters (no backslash) or 64 hex digits. WPA2/WPA3 personal
only: no open networks, no hidden networks, no enterprise. It needs `wifi.country` (without it the radio stays
blocked). It becomes a NetworkManager profile
`/etc/NetworkManager/system-connections/nightbase-wifi-1.nmconnection` (root, mode 0600, `autoconnect=true`,
DHCP). The key is never logged and never goes into
`seed.json`; the partition is zeroed after the first boot like the rest of the seed. The profiles are ordinary
NetworkManager connections: `nmcli connection delete nightbase-wifi-1` forgets it.
**The seed is applied once, at first boot, and is then retired**: nothing in Nightbase writes `wifi.*` again on a later boot (`nightbase-seed` stops once a seed was applied; the hotspot and radio services only read the profiles), so the layer on top (SkyCtl) may change or replace the home network, the hotspot and everything else afterwards.
**With a hotspot too**, the home network is preferred: `nightbase-hotspot.service` waits up to 45 s for the
radio to join one and starts the hotspot only when none connected (`docs/network.md`).

Without `login`, the user `astro` stays locked: there is no default password.
Without `hotspot`, there is no hotspot.

## Making one

```sh
mkpasswd -m yescrypt          # prints the hash for login.password_hash
nightbase-seed make --box flavours/rockchip/boxes/asiair-plus-rk3568/box.json \
    --settings settings.json --firmware-dir ./from-my-backup -o seed.bin
nightbase-seed show seed.bin  # names and sizes, never the content
```

`seed.bin` holds secrets: keep it private and delete it after writing it.
`nightbase-seed make` is the reference implementation (`packages/nightbase/root/usr/lib/nightbase/nightbase/seed.py`);
its output is deterministic for the same inputs.

## When the seed is missing or invalid

A seed problem never stops the boot or the network. With no seed (or none
that is valid) the box comes up on Ethernet by DHCP, answers at
`<hostname>.local` and has SSH on, but **login stays locked** (no password,
no key) and there is no hotspot. `nightbase-seed` records the reason in
`/var/lib/nightbase/seed.json` (`status`: `none`, `no-partition`, `invalid`
with `error`, `applied`, or `applied-with-errors` with `failed`).

- **An invalid seed is left on its partition and read again at every boot**
  (also `no-partition`, the partition not being there yet), so writing a good
  seed to it with the installer is enough, no re-flash. Only a seed that was
  used (`applied`, `applied-with-errors`) or a result of `none` (no seed
  present) stops it from reading the partition again.
- A setting that fails to apply (a refused password hash, an unknown time zone)
  is skipped on its own; the others are still applied.
- **Recovery without flashing: an SSH key on the boot partition.** Put a text
  file named `ssh_authorized_keys` on the FAT boot partition (it is
  `/boot/firmware/ssh_authorized_keys`; any computer can write it) with one
  OpenSSH public key per line. `nightbase-ssh-recovery.service` appends the
  valid lines to `~astro/.ssh/authorized_keys` (modes 0700/0600, owned by
  `astro`), logs and skips the others, and deletes the file. It runs at
  **every boot while the file is there**. It unlocks `astro` for key login only
  (the password field becomes `*`, no password is ever set). See
  `docs/network.md` (Login).

## What the manifest says the seed reader understands

`manifest.json` has `seed.features`, a list of strings. `wifi_country`: the image reads the top-level `wifi.country`. `wifi_networks`: the image reads `wifi.networks`, one entry at most (a seed with it is refused by an image without it, so SkyCtl Imager sends networks only to images that list it). An image whose manifest has no such
list (Nightbase beta.5 and older) refuses a seed with a `wifi` key, so SkyCtl Imager then sends the country in `hotspot.country` only (when there is a hotspot).
