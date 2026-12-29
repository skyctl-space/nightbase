# The data partition

Recordings and other bulky data belong on the data partition: ext4, file
system label `data`, mounted at **`/srv/data`** (owned by the user `astro`).
An application keeps its own folder there (SkyCtl will use
`/srv/data/skyctl/`). Find it through `box.json` (`data.mountpoint`), not by
a hard-coded path.

On the ASIAIR Plus it is the large partition the stock system keeps its
pictures on (GPT name `asiair`, 222 GB on the 256 GB unit). The root file
system stays on `rootfs` (7 GB).

## When it is formatted

**Only when the seed says `"data": {"format": true}`.** The installer sets
that only after telling the person that the pictures on the box will be
erased and getting their confirmation that they are copied off. Then, at
first boot, `nightbase-data.service` formats it, and only if all of these
hold:

- the partition is not mounted;
- it is not the root file system;
- it is on the same disk as the root file system (a USB stick with a
  partition of the same name is never touched);
- it is not already an ext4 file system labelled `data` (that one is only
  mounted, never formatted again).

A request that fails a check is dropped, so it can never fire later. Without
a request, a partition that is not already Nightbase's is left exactly as it
is and nothing is mounted.

Formatting removes the picture store of the stock ASIAIR software. Going back
to stock means writing a fresh, empty FAT32 file system there (SkyCtl
Imager's restore does it); whether the stock software accepts it is **not
verified**.

## Growing to the end of the disk (`data.grow_to_end`)

On a box with `grow_to_end`, the service first moves the backup GPT header to the last sector of the root disk when it is not there (the kernel's "Alternate GPT header not at the end of the disk"), once, before the grow reads the table; only the header moves, and a failure is logged and ignored.

A box whose image is a whole disk smaller than its storage (the `rpi` flavour:
a 6.5 GiB image written to a 32 GB eMMC or an SD card) sets `grow_to_end` in
`box.json`. At every boot `nightbase-data.service` then, if and only if the
data partition is the **last** partition of the **same disk as the root file
system**, already holds Nightbase's ext4 `data` file system and at least 64 MiB
are free behind it: moves the GPT's backup header to the end of the disk
(`sgdisk -e`), extends the partition (`sfdisk -N`), and grows the file system
(`resize2fs`, online when it is already mounted). Anything else is left
untouched with a line in the journal. It never formats: on these boxes the image
already contains the file system. The boxes without the flag (the RK3568) never
resize anything.

On a 32 GB eMMC that leaves about 24 GiB for `/srv/data` after the 6 GiB root
(`docs/box-asiair-plus-cm4.md`).

**Not verified on hardware.** Tested against fakes only; eMMC write speed and
wear are not measured.

## Sharing the data over the network (SMB)

**Not verified on hardware; Nightbase ships no Samba.** The base installs no
file server: a layer that wants one adds `samba` itself (and decides whether it
runs at all). This is what such a layer should do. Nightbase has no hook for
it; the share is the layer's own `/etc/samba/smb.conf`.

**The file system does not matter to Samba.** Samba serves ext4 as well as
anything. FAT32 or exFAT only matters for moving a disk between computers
(Windows and macOS read them without help); it is no reason to keep the data
on one. `/srv/data` stays ext4: a power cut on FAT can leave a recording
damaged, ext4 has a journal, and exFAT is not even in every Linux kernel. To
hand a recording to another computer, share it over the network or copy it to
a stick.

Settings a layer should use:

- **Ownership and permissions.** `/srv/data` is owned by `astro`. Either map
  one share user to `astro` (`force user = astro`, `force group = astro`,
  `create mask = 0664`, `directory mask = 0775`, and a Samba password set with
  `smbpasswd -a astro`, which is separate from the login password and from
  the locked login), or serve **guest, read-only** (`guest ok = yes`,
  `read only = yes`) for a box on a private network that only needs to hand
  files out. Do not give a guest write access: anything that can reach the
  box could then fill the disk. Never share the root file system.
- **Per-share path and visibility.** Share `/srv/data` (or your application's
  folder in it, `/srv/data/<app>/`), not `/srv`. Bind Samba to the interfaces
  you mean (`interfaces`, `bind interfaces only = yes`); Nightbase's hotspot
  gives no routing but its clients can still reach the box at 10.42.0.1.
- **macOS metadata.** Macs write `._*` and `.DS_Store` files and want resource
  forks and Time Machine hints. Use `vfs objects = catia fruit streams_xattr`,
  `fruit:metadata = stream`, `fruit:model = MacSamba`, `fruit:nfs_aces = no`,
  `fruit:wipe_intentionally_left_blank_rfork = yes`,
  `fruit:delete_empty_adfiles = yes`. `streams_xattr` stores them as extended
  attributes, which ext4 supports (mount options `user_xattr` is the default),
  so no `._` files appear next to the recordings.
- **Case-insensitive names.** Windows and macOS treat `IMG_1.FIT` and
  `img_1.fit` as one file; ext4 does not. Keep `case sensitive = auto` (the
  default) and do not rely on a name that differs only by case. The files an
  application writes should have lower-case, unique names; set
  `preserve case = yes`, `short preserve case = yes`.
- **Other.** `server min protocol = SMB2` (or SMB3), `mdns name resolve`
  through Avahi works already; advertise the share with an Avahi service file
  (`_smb._tcp`) if the layer wants it to show up in Finder. The share and its
  user are the layer's to document; a layer that stores secrets (the Samba
  password) must not put them in the seed's settings (the seed has no field
  for them).
