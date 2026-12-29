# Removable drives (SD cards, USB sticks and disks)

**Not verified on hardware.** Tested against fakes (the tests answer `udevadm`, `lsblk`, `findmnt` and `systemd-mount` from a
table). `systemd-mount` and the polkit rule were tried in a Debian 13 container only as far as the unit files and the udev rule
parsing (`udevadm verify`, `systemd-analyze verify`); no card has been plugged into a box.

A card or a stick that is plugged in is mounted by the box itself, the way a desktop does it, so a program that lists drives
(SkyCtl's storage list) finds it. Nothing is asked and nobody needs to log in.

## What happens

1. A partition (or a whole disk that holds a file system and no partition table) appears. `90-nightbase-media.rules` starts
   `nightbase-media@<name>.service` for the **add** event only. (A `change` event is not used: the unmount of an ejected drive
   causes one, and the drive would come straight back.)
2. `nightbase-media add <name>` checks, in this order, and leaves the device alone at the first "no":
   - the device is not ignored (`NIGHTBASE_MEDIA_IGNORE=1` or `UDISKS_IGNORE=1` in its udev properties, which a local rule can set);
   - udev says it holds a plain file system (`ID_FS_USAGE=filesystem`: not swap, RAID, LVM, LUKS or a partition table);
   - the type is `vfat`, `exfat`, `ntfs` (mounted with the kernel's `ntfs3`), `ext2`, `ext3` or `ext4`;
   - it is **not on the disk that holds the root file system**: the eMMC with the data partition on it, or the card a Raspberry Pi
     booted from, is never offered. When the root disk cannot be told, nothing is mounted;
   - it is not already mounted somewhere;
   - the kernel names that cannot be a drive are skipped by the rule itself: loop, RAM, zram, device mapper, RAID, network block,
     optical, raw flash and the eMMC boot areas.
3. It is mounted with `systemd-mount --fsck=no` at **`/media/astro/<label>`** (the place a desktop uses for the login user; the
   label with anything odd made safe). Two drives with one label: the second is `<label>1`, then `<label>2`. No label: the file
   system UUID.
4. When the device goes away, `nightbase-media-remove@<name>.service` detaches what is left of the mount (`umount --lazy`, as
   udisks does for a pulled drive) and removes the empty folder. A folder with files in it is never removed.

## Options

| Type | Options |
|---|---|
| all | `nosuid,nodev,noatime`, read-write |
| `vfat` | `flush,iocharset=utf8,shortname=mixed`, owner `astro`, group `plugdev`, `umask=0002` |
| `exfat` | `iocharset=utf8`, owner `astro`, group `plugdev`, `umask=0002` |
| `ntfs` (`ntfs3`) | `windows_names`, owner `astro`, group `plugdev`, `umask=0002` |
| `ext2`/`ext3`/`ext4` | nothing more: the owners are on the drive |

FAT, exFAT and NTFS have no owners of their own, so the mount gives one: the user `astro` and the group `plugdev`, group-writable.
A program that runs as its own account writes there when that account is in `plugdev` (SkyCtl's is). An ext4 stick keeps the
owners it was made with: a stick formatted on another computer may be writable only by that computer's user ID; format it on the box
or use exFAT.

If a drive cannot be mounted read-write (a dirty file system: the kernel refuses, or the driver wants a check), it is mounted
**read-only** instead, so the files can be copied off. **Nothing ever formats, checks or repairs a drive**: no `fsck`, no `mkfs`.
The person decides (`sudo fsck.vfat -a /dev/sdXN` after `umount`). `nofail` is an `fstab` option; these mounts are not in `fstab`,
so a drive that does not mount never holds the boot.

## Unmounting

- **From a program** (SkyCtl's *Eject*): `systemd-umount /media/astro/<label>`. The polkit rule
  `/usr/share/polkit-1/rules.d/50-nightbase-media.rules` lets members of group `plugdev` **stop** the units named
  `media-astro-*.mount` and nothing else (not start, not another unit). The base recommends `polkitd`; the images install it.
- **By hand**: `sudo systemd-umount /media/astro/<label>` or `sudo umount ...`.
- Pull the drive after that. The box does not switch a USB port's power off (there is no `udisks2`), so a program says
  "unmounted: safe to remove".
- A drive pulled **without** unmounting: the lazy unmount and the cleanup above leave no stale mount behind. Files that were still
  being written are lost, and a FAT drive may need a check on a computer.

## Which drives, on which box

- ASIAIR Plus CM4: the SD card slot (an SD reader on the CM4's USB 2 bus that shows as `/dev/sda`) and the USB ports.
- Raspberry Pi: the USB ports; the card it booted from is on the root disk and is never offered.
- ASIAIR Plus RK3568 (not booted yet): the USB ports and the SD slot (`mmcblk1`) when the kernel lists it.
- exFAT needs the kernel's `exfat` module and NTFS the `ntfs3` one: the image build prints a warning when the vfat or exfat module
  is missing from the kernel.

## Turning it off, or for one drive

- One drive: a local udev rule that sets `ENV{NIGHTBASE_MEDIA_IGNORE}="1"` for it (by `ID_FS_UUID`).
- All of it: mask the rule:
  `sudo ln -s /dev/null /etc/udev/rules.d/90-nightbase-media.rules && sudo udevadm control --reload`.
