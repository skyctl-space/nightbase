# Building (rockchip flavour: the root file system; the `rpi` flavour: `docs/flavour-rpi.md`)

```sh
flavours/rockchip/build/build-rootfs.sh asiair-plus-rk3568 out/
```

Needs an **arm64** machine with Docker: GitHub's `ubuntu-24.04-arm` runners
(CI builds every pull request this way), or a Mac with Apple silicon through
Colima. There is no emulation: an x86-64 engine is refused.

## What happens

1. A builder container is made from `BUILDER_IMAGE` (pinned by digest), with
   its own tools from the same Debian snapshot (`flavours/rockchip/build/Dockerfile`).
2. The source goes in with `docker cp` (no bind mount, so it works where the
   folder is not shared with the Docker machine).
3. `flavours/rockchip/build/in-container.sh` downloads Armbian's kernel package and **checks its
   SHA-256** against `pins.env`, then runs `mmdebstrap` for Debian 13 from
   `snapshot.debian.org` at `DEBIAN_SNAPSHOT` (main, updates and security, all
   at that moment), with the packages in `flavours/rockchip/build/packages-base.txt` and the
   box's `packages.txt`.
4. `build/make-nightbase-debs.py` builds Nightbase's two packages (`nightbase`,
   shared by every flavour, and `nightbase-box-<box>` with the box's
   `box.json` and `power.toml`). `flavours/rockchip/build/customize.sh`
   installs the kernel and those packages (their postinst makes the locked
   user `astro`, the group `power` and enables the base's services), writes
   `fstab` from `box.json`, enables the system services, runs
   `systemd-analyze verify` on Nightbase's units and smoke-runs its tools
   inside the root, writes the package list, and cleans: no SSH host keys, an
   empty `machine-id`, no logs, no apt lists. Every timestamp is clamped to
   `SOURCE_DATE_EPOCH`.
5. `build/check-forbidden.py --tar` fails the build on any ZWO or Broadcom
   file.
   `build/check-owners.py` (`--dir` on the finished root, `--tar` on the root
   tarball) fails the build when `/` or anything directly in `/etc`, `/usr`,
   `/var`, `/opt` or `/boot` is not root's, or when anything else is owned by a
   login user (uid 1000 to 59999). The only exceptions are `/home` below its top
   (the user's home) and `/srv/data` (the data partition's file system, which
   belongs to `astro` on purpose; its mount point in the image is root's).
   Layers built on the image (SkyCtl OS) run the same check on their result.
   The beta images (0.1.0-beta.2 of Nightbase and of SkyCtl OS) shipped `/`,
   `/etc` and some folders below it owned by uid 1000 because the SkyCtl OS
   layer copied its overlay with `cp -a`, which keeps the owner of the source
   files. At every boot `nightbase-rootowner.service` (before
   `systemd-tmpfiles-setup`) gives such an entry back to root and logs each path
   it changed; on a healthy box it only reads. Nightbase is part of the image
   and is not updated by a package source, so a box flashed with a beta image
   gets the repair only from a newer image (or by running
   `sudo nightbase-rootowner repair` once the package is on it).
6. `build/make-ext4.py` makes the ext4 image for the root partition (fixed
   UUID, hash seed and clock).

## Output

| File | |
|---|---|
| `rootfs.tar.zst` | the root file system as a tarball (for layers to build on) |
| `rootfs.ext4.zst` | the same as an ext4 image for the `rootfs` partition; grown to the partition at first boot |
| `packages.tsv` | every Debian package with its version |
| `build-info.json` | box, commit, snapshot, kernel package URL and SHA-256 |
| `SHA256SUMS` | the compressed files, and `rootfs.tar` / `rootfs.ext4` uncompressed (compare these between two builds) |

There is **no boot image** for the `boot` partition yet (it needs the device
tree, `docs/roadmap.md`), so nothing built here can boot a box. CI keeps the
package list and checksums of each build; it publishes no image.

## Reproducibility

The inputs are pinned: the builder image by digest, Debian by snapshot date,
the kernel by SHA-256, and `SOURCE_DATE_EPOCH` is the snapshot's moment. Two
builds of the same commit are expected to give the same `rootfs.tar` and
`rootfs.ext4`; a weekly CI run builds twice and compares them. The compressed
files are not compared.

## Caches

Downloads (Debian packages, the kernel package) are kept in the Docker volume
`nightbase-cache`, or in the folder `NIGHTBASE_CACHE_DIR` if set (CI uses
that, with `actions/cache`). A cached package is still verified: apt checks
Debian's signatures, the build checks the kernel's SHA-256.
