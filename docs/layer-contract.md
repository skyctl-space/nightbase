# What a layer may rely on

Nightbase never knows which application runs on it. A layer (SkyCtl, or your
own software) uses only what is listed here. Changing any of it in an
incompatible way needs a new major version of Nightbase and a note in the
release.

| Promise | Where | Details |
|---|---|---|
| The box's hardware, described | `/usr/share/nightbase/box.json`, schema `/usr/share/nightbase/box.schema.json` | `schema/box.schema.json`; `schema_version` changes on an incompatible change |
| Which build this is | `/etc/nightbase/release` | box, commit, Debian snapshot, kernel |
| 12 V ports | `/run/nightbase/power/<id>`, group `power`, `nightbase-power`, `/etc/nightbase/power/power.toml` (root:power, 0664) | `docs/power.md` |
| Data partition | `/srv/data` (from `box.json`, `data.mountpoint`), ext4, label `data` | `docs/data-partition.md`; keep your files in your own folder there |
| Removable drives | mounted at `/media/astro/<label>` (owner `astro`, group `plugdev`, group-writable on FAT/exFAT/NTFS); members of `plugdev` may unmount them with `systemd-umount` | `docs/removable-drives.md` |
| Hotspot switch | `/etc/nightbase/network.d/hotspot.enabled` (`false` turns the base hotspot off), or mask `nightbase-hotspot.service` | `docs/network.md` |
| Hotspot settings from the installer | `/etc/NetworkManager/system-connections/nightbase-hotspot.nmconnection` (root only), `/etc/nightbase/network.d/country` | `docs/network.md` |
| Handing the hotspot over | a layer that writes `false` to the switch **must also take over the installer's request**: the profile `nightbase-hotspot` (ssid, psk, band, channel) is the only place it is kept. Adopt it once at first start (write your own profile from it, turn your hotspot on, delete `nightbase-hotspot` so there are never two), or the person's choice in the installer is lost. **If the seed also gave a home network** (the one `nightbase-wifi-1` profile; a box knows one home network plus its hotspot, never a list), adopt it too and let the adopted hotspot yield to them: join the home network first and start the hotspot only when it is not connected after a short wait, never unconditionally at boot, or it takes the radio off the home network. SkyCtl does this in its Wi-Fi helper (its rule *when no known Wi-Fi is found*) | `docs/network.md` |
| The seed is a starting value | everything the installer sends is applied **once, at first boot**; Nightbase never re-applies `wifi.*` (or any seed setting) on a later boot, so the layer on top (SkyCtl) may change or take over any of it | `docs/seed-format.md` |
| Login | user `astro`; SSH on | `docs/network.md` |
| Locked out? | a file `ssh_authorized_keys` on the boot partition (`/boot/firmware/`) adds public keys for `astro` at the next boot, key login only | `docs/network.md` |
| Names | `<hostname>.local` answers (Avahi) and other `.local` names resolve (`libnss-mdns`) | `docs/network.md` |
| Bluetooth | BlueZ installed, `bluetooth.service` enabled, rfkill block cleared at boot on boxes with a Bluetooth chip | `docs/network.md` |
| Firmware from the seed, installed before udev coldplug | `/usr/lib/firmware/`, `nightbase-seed-firmware.service`; a `probe` entry in `box.json`'s `firmware` names the device to probe again | `docs/seed-format.md` |
| First-boot result | `/var/lib/nightbase/seed.json` (no secrets) | `docs/seed-format.md` |
| Packages | Debian 13 `main` from `deb.debian.org`; add your own apt source | |

Ways to build on it (section 15.3 of the design): install your packages on a
running box with apt, or (later) build an image of your own with the layer
tool from a pinned base release. The layer tool does not exist yet.

All of this is installed by Nightbase's own packages (`nightbase` and
`nightbase-box-<box>`), the same on every flavour (`docs/flavours.md`).
