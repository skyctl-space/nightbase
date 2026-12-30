#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Runs inside the builder container (build-image.sh starts it).
# /work holds the source, /cache the downloads, /out receives the results.
#
# Turns the pinned Raspberry Pi OS Lite image into a Nightbase whole-disk image:
#   1. the base image is downloaded (cached), its SHA-256 checked, its two partitions taken apart;
#   2. the root file system is unpacked, the boot file system mounted into it, and
#      Nightbase's packages are installed in a chroot (native arm64, no emulation);
#   3. the box's config.txt lines and overlay go to the boot partition;
#   4. a new GPT disk is assembled (boot, rootfs, seed, data) from the parts.
set -euo pipefail

: "${BOX:?}"
W=/work
OUT=/out
FLAVOUR=${FLAVOUR:-flavours/rpi}
FB="$W/$FLAVOUR/build"
BOXDIR="$W/$FLAVOUR/boxes/$BOX"
# shellcheck source=/dev/null
. "$W/$FLAVOUR/pins.env"
export SOURCE_DATE_EPOCH BOX NIGHTBASE_COMMIT BASE_IMAGE_NAME BASE_IMAGE_URL BASE_IMAGE_SHA256
export LC_ALL=C.UTF-8 TZ=UTC
VERSION=$(cat "$W/VERSION")
S=/scratch
R=/scratch/root

mkdir -p /cache/base "$OUT" "$S"
rm -rf "${OUT:?}"/*

# -- 1. the base image, checked by SHA-256 -------------------------------------------
XZ="/cache/base/$BASE_IMAGE_NAME.img.xz"
if [ ! -f "$XZ" ] || ! echo "$BASE_IMAGE_SHA256  $XZ" | sha256sum -c --quiet - 2>/dev/null; then
    echo "== downloading the base image"
    curl -fsSL --retry 5 -o "$XZ.part" "$BASE_IMAGE_URL"
    mv "$XZ.part" "$XZ"
fi
echo "$BASE_IMAGE_SHA256  $XZ" | sha256sum -c --quiet - || { echo "base image checksum mismatch" >&2; exit 1; }
echo "== unpacking the base image"
xz -dc "$XZ" > "$S/base.img"
eval "$(python3 - "$S/base.img" <<'PY'
import json, subprocess, sys
t = json.loads(subprocess.check_output(["sfdisk", "-J", sys.argv[1]]))["partitiontable"]
p = t["partitions"]
assert t["label"] == "dos" and len(p) == 2, "the base image no longer has the two-partition layout this build expects"
print("BOOT_START=%d BOOT_SIZE=%d ROOT_START=%d ROOT_SIZE=%d" % (p[0]["start"], p[0]["size"], p[1]["start"], p[1]["size"]))
PY
)"
dd if="$S/base.img" of="$S/boot.img" bs=512 skip="$BOOT_START" count="$BOOT_SIZE" status=none
dd if="$S/base.img" of="$S/base-root.img" bs=512 skip="$ROOT_START" count="$ROOT_SIZE" status=none
rm -f "$S/base.img"

# -- 2. the root file system, with the boot file system mounted in it -----------------
mkdir -p "$S/baseroot" "$R"
mount -o loop,ro "$S/base-root.img" "$S/baseroot"
tar -C "$S/baseroot" --numeric-owner --xattrs --acls -cf - . | tar -C "$R" --numeric-owner --xattrs --acls -xpf -
umount "$S/baseroot"
rm -f "$S/base-root.img"
mount -o loop "$S/boot.img" "$R/boot/firmware"
mount -t proc proc "$R/proc"
mount -t sysfs sys "$R/sys"
mount --bind /dev "$R/dev"
mount -t devpts devpts "$R/dev/pts"
unmount_all() {
    set +e
    umount -l "$R/dev/pts" "$R/dev" "$R/sys" "$R/proc" 2>/dev/null
    mountpoint -q "$R/boot/firmware" && umount "$R/boot/firmware"
    set -e
}
trap unmount_all EXIT
in_root() { chroot "$R" "$@"; }

for k in $BASE_KERNEL_FLAVOURS; do
    test -d "$R/lib/modules/$k" || { echo "the base image no longer has kernel $k" >&2; exit 1; }
done

echo "== what Raspberry Pi OS does at first boot and that Nightbase does itself"
# cloud-init and the user wizard create users and set host names on first boot: the
# seed does that here. Check what removing them would take with it before doing it.
WANT_REMOVED="cloud-init rpi-cloud-init-mods userconf-pi"
# shellcheck disable=SC2086
removed=$(in_root apt-get -s purge $WANT_REMOVED 2>/dev/null | awk '/^(Remv|Purg) /{print $2}' | sort -u | paste -sd' ' -)
expected=$(echo "$WANT_REMOVED" | tr ' ' '\n' | sort -u | paste -sd' ' -)
if [ "$removed" != "$expected" ]; then
    echo "removing $WANT_REMOVED would remove: $removed (expected $expected); look before going on" >&2
    exit 1
fi
# shellcheck disable=SC2086
in_root env DEBIAN_FRONTEND=noninteractive apt-get purge -y $WANT_REMOVED
rm -f "$R/boot/firmware/user-data" "$R/boot/firmware/meta-data" "$R/boot/firmware/network-config"

echo "== Nightbase packages (shared with every flavour) and this flavour's files"
python3 "$W/build/make-nightbase-debs.py" "$BOXDIR" /debs
mkdir -p "$R/tmp/nb"
cp /debs/*.deb "$R/tmp/nb/"
in_root env DEBIAN_FRONTEND=noninteractive sh -c "dpkg -i /tmp/nb/*.deb"
rm -rf "${R:?}/tmp/nb"
test -f "$R/usr/share/nightbase/box.json"
tar -C "$W/$FLAVOUR/files" --owner=0 --group=0 --mode='u+rwX,go+rX,go-w' -cf - . | tar -C "$R" -xpf - --no-overwrite-dir

echo "== services"
# EEPROM updates: rpi-eeprom-update would rewrite the CM4's bootloader on its own; a bad
# write needs the case opened to recover. Never automatic; a person may run it by hand.
# rpi-resize and the SSH key regeneration are Raspberry Pi OS's first-boot jobs; Nightbase's
# own (the data partition growth, nightbase-ssh-hostkeys) replace them.
in_root systemctl mask rpi-eeprom-update.service rpi-resize.service regenerate_ssh_host_keys.service userconfig.service
# Ethernet first (docs/network.md): the first boot must be reachable over Ethernet with DHCP,
# SSH and <host>.local whatever the seed holds, and without the hotspot or Wi-Fi.
# Bluetooth (BlueZ), and mDNS lookups so the box resolves other .local names (a layer finds
# mounts and cameras that way). Raspberry Pi OS Lite has them; install what is missing.
if ! in_root dpkg -s bluez libnss-mdns avahi-daemon rfkill python3-libgpiod polkitd >/dev/null 2>&1; then
    in_root env DEBIAN_FRONTEND=noninteractive apt-get update
    in_root env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends bluez libnss-mdns avahi-daemon rfkill python3-libgpiod polkitd
fi
grep -Eq '^hosts:.*mdns4_minimal' "$R/etc/nsswitch.conf" || { echo "nsswitch.conf has no mdns4_minimal" >&2; exit 1; }
in_root systemctl enable ssh.service NetworkManager.service avahi-daemon.service bluetooth.service
# systemd-rfkill restores the radios' saved soft-block state at every boot. A blocked wlan state
# left in the image by the build would keep Wi-Fi off; nightbase-radio unblocks it again once a
# country is set, and saves the new state itself. Ship none.
rm -f "$R"/var/lib/systemd/rfkill/*wlan* "$R"/var/lib/systemd/rfkill/*:wlan
# NetworkManager's own Wi-Fi switch (WirelessEnabled in its state file) drives rfkill when it
# starts: a false baked into the image would block Wi-Fi again after nightbase-radio unblocked it.
# Ship no state file at all (NetworkManager's default is on).
rm -f "$R"/var/lib/NetworkManager/NetworkManager.state
# Any wired interface, DHCP, retried for ever. Mode 0600 or NetworkManager ignores the file.
install -d -m 0755 "$R/etc/NetworkManager/system-connections"
cat > "$R/etc/NetworkManager/system-connections/nightbase-ethernet.nmconnection" <<'NMC'
# Nightbase: wired Ethernet by DHCP on any wired interface, no matter the seed.
[connection]
id=nightbase-ethernet
uuid=3f5b2d52-6a0e-4c5e-9a7f-5d1e0f3a6c11
type=ethernet
autoconnect=true
autoconnect-retries=0

[ethernet]

[ipv4]
method=auto

[ipv6]
method=auto
addr-gen-mode=default
may-fail=true
NMC
chmod 0600 "$R/etc/NetworkManager/system-connections/nightbase-ethernet.nmconnection"

echo "== host name, release, fstab, kernel command line"
echo nightbase > "$R/etc/hostname"
printf '127.0.0.1\tlocalhost\n127.0.1.1\tnightbase\n::1\t\tlocalhost ip6-localhost ip6-loopback\n' > "$R/etc/hosts"
cat > "$R/etc/nightbase/release" <<REL
NIGHTBASE_FLAVOUR=rpi
NIGHTBASE_BOX=$BOX
NIGHTBASE_VERSION=$VERSION
NIGHTBASE_COMMIT=$NIGHTBASE_COMMIT
BASE_IMAGE=$BASE_IMAGE_NAME
BASE_IMAGE_SHA256=$BASE_IMAGE_SHA256
REL
python3 "$FB/disk.py" guids --box "$R/usr/share/nightbase/box.json" > "$S/guids.env"
# shellcheck source=/dev/null
. "$S/guids.env"
python3 - "$R" "$R/usr/share/nightbase/box.json" "$ROOT_PARTUUID" "$BOOT_PARTUUID" <<'PY'
import json, sys
root, box_file, root_guid, boot_guid = sys.argv[1:5]
box = json.load(open(box_file))
lines = [
    "# Nightbase (%s). The root and boot partitions by PARTUUID, the data file system by label." % box["id"],
    "PARTUUID=%s\t/\text4\tdefaults,noatime\t0\t1" % root_guid,
    "PARTUUID=%s\t/boot/firmware\tvfat\tdefaults,noatime\t0\t2" % boot_guid,
    "LABEL=%s\t%s\text4\tdefaults,noatime,nofail\t0\t2" % (box["data"]["fs_label"], box["data"]["mountpoint"]),
]
open(root + "/etc/fstab", "w").write("\n".join(lines) + "\n")
PY
echo "console=serial0,115200 console=tty1 root=PARTUUID=$ROOT_PARTUUID rootfstype=ext4 fsck.repair=yes rootwait" > "$R/boot/firmware/cmdline.txt"

echo "== config.txt: this box's lines, and its overlay"
{
    printf '\n# --- Nightbase begin (box %s) ---\n' "$BOX"
    cat "$BOXDIR/config.txt.fragment"
    printf '# --- Nightbase end ---\n'
} >> "$R/boot/firmware/config.txt"
# nightbase-user.txt: the box's default for each boot option (box.json boot_config.defaults;
# the CM4 box: one antenna line, external). The seed rewrites the whole file, never adding a second line.
python3 - "$BOXDIR/box.json" > "$R/boot/firmware/nightbase-user.txt" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1])).get("boot_config", {})
print("# Nightbase: options chosen in the seed or written here. Read by config.txt (include).")
print("# One line per option; the seed's boot settings replace this whole file.")
for key, value in sorted(cfg.get("defaults", {}).items()):
    for line in cfg["options"][key][value]:
        print(line)
PY
for dts in "$BOXDIR"/dts/*.dts; do
    [ -f "$dts" ] || continue
    dtc -@ -q -I dts -O dtb -o "$R/boot/firmware/overlays/$(basename "${dts%.dts}").dtbo" "$dts"
done

echo "== package list, and the firmware files Raspberry Pi OS's own packages own"
in_root dpkg-query -W -f '${Package}\t${Version}\t${Architecture}\n' | sort > "$OUT/packages.tsv"
# Raspberry Pi OS ships Broadcom/Cypress Wi-Fi and Bluetooth firmware through Debian's
# packages (firmware-brcm80211, bluez-firmware, firmware-misc-nonfree), which Raspberry Pi and Debian redistribute.
# Those exact paths, owned by a package, are the only Broadcom files the forbidden-files
# check lets through; a file nobody owns is refused.
{
    cat "$R"/var/lib/dpkg/info/*.list | grep -E '^(/usr)?/lib/firmware/' || true
    # Firmware chosen through update-alternatives (cyfmac43455-sdio.bin): the link, its
    # /etc/alternatives link and dpkg's record of it are the package's too.
    for f in "$R"/var/lib/dpkg/alternatives/*; do
        [ -f "$f" ] || continue
        link=$(sed -n 2p "$f")
        case "$link" in
            /lib/firmware/*|/usr/lib/firmware/*)
                echo "$link"
                echo "/etc/alternatives/$(basename "$f")"
                echo "/var/lib/dpkg/alternatives/$(basename "$f")" ;;
        esac
    done
} | sed -e 's#^/usr/lib/#/lib/#' | sort -u | awk '{print $0; sub("^/lib/", "/usr/lib/"); print $0}' > "$S/distro-firmware.list"
echo "$(wc -l < "$S/distro-firmware.list") distribution-owned firmware paths"

echo "== cleaning (no host keys, no machine id, no logs, no apt lists)"
rm -f "${R:?}"/etc/ssh/ssh_host_*
: > "$R/etc/machine-id"
rm -f "${R:?}/var/lib/dbus/machine-id"
rm -rf "${R:?}"/var/lib/apt/lists/* "${R:?}"/var/cache/apt/archives/*.deb "${R:?}"/var/cache/apt/*.bin
rm -rf "${R:?}"/var/log/apt/* "${R:?}"/var/tmp/*
rm -rf "${R:?}"/tmp/*
find "$R/var/log" -type f -delete
mkdir -p "$R/var/log/journal"
rm -f "${R:?}/var/cache/ldconfig/aux-cache"
find "$R/usr/lib/nightbase" -name '__pycache__' -prune -exec rm -rf {} +

echo "== checks inside the root"
in_root systemd-analyze verify --man=no \
    /usr/lib/systemd/system/nightbase-seed-firmware.service \
    /usr/lib/systemd/system/nightbase-usb-reprobe.service \
    /usr/lib/systemd/system/nightbase-initramfs-firmware.service \
    /usr/lib/systemd/system/nightbase-seed.service \
    /usr/lib/systemd/system/nightbase-power.service \
    /usr/lib/systemd/system/nightbase-data.service \
    /usr/lib/systemd/system/nightbase-hotspot.service \
    /usr/lib/systemd/system/nightbase-ssh-hostkeys.service \
    /usr/lib/systemd/system/nightbase-ssh-recovery.service \
    /usr/lib/systemd/system/nightbase-radio.service \
    /usr/lib/systemd/system/nightbase-radio-late.service \
    /usr/lib/systemd/system/nightbase-beep-ready.service \
    /usr/lib/systemd/system/nightbase-box-boot.service \
    /usr/lib/systemd/system/nightbase-box@.service
in_root /usr/bin/nightbase-power list
in_root /usr/sbin/nightbase-seed --help >/dev/null
in_root /usr/sbin/nightbase-data status >/dev/null
in_root /usr/sbin/nightbase-media status >/dev/null
# Removable drives (docs/removable-drives.md): the udev rule parses, the two units and the polkit rule are in the image, polkit is installed.
in_root udevadm verify /usr/lib/udev/rules.d/90-nightbase-media.rules
for f in /usr/lib/systemd/system/nightbase-media@.service /usr/lib/systemd/system/nightbase-media-remove@.service \
         /usr/share/polkit-1/rules.d/50-nightbase-media.rules /usr/lib/tmpfiles.d/nightbase.conf; do
    test -f "$R$f" || { echo "removable drives: $f is missing" >&2; exit 1; }
done
grep -q '^d /media/astro ' "$R/usr/lib/tmpfiles.d/nightbase.conf" || { echo "removable drives: no /media/astro in tmpfiles" >&2; exit 1; }
test -x "$R/usr/lib/polkit-1/polkitd" || test -x "$R/usr/libexec/polkitd" || { echo "removable drives: polkitd is not installed (systemd-umount needs it)" >&2; exit 1; }
in_root sh -c 'ls /lib/modules/*/kernel/fs/exfat/exfat.ko* /lib/modules/*/kernel/fs/fat/vfat.ko* >/dev/null 2>&1' || echo "warning: the kernel has no exfat or vfat module: those cards will not mount" >&2
test "$(in_root stat -c '%U:%G %a' /etc/nightbase/power/power.toml)" = "root:power 664" || { echo "power.toml: wrong owner or mode" >&2; exit 1; }
test "$(in_root stat -c '%U:%G %a' /etc/nightbase/power)" = "root:power 2775" || { echo "/etc/nightbase/power: wrong owner or mode" >&2; exit 1; }
test "$(in_root stat -c '%U:%G %a' /etc/nightbase)" = "root:root 755" || { echo "/etc/nightbase is not root-only" >&2; exit 1; }
# Ethernet first-boot checks: no hotspot or Wi-Fi profile needed, wired DHCP profile present and readable by NM.
test "$(in_root stat -c '%U:%G %a' /etc/NetworkManager/system-connections/nightbase-ethernet.nmconnection)" = "root:root 600" || { echo "nightbase-ethernet profile: wrong owner or mode" >&2; exit 1; }
! grep -rqsi '^[[:space:]]*WirelessEnabled[[:space:]]*=[[:space:]]*false' "$R/var/lib/NetworkManager" "$R/etc/NetworkManager" || { echo "the image has WirelessEnabled=false baked in" >&2; exit 1; }
! find "$R/var/lib/systemd/rfkill" -name '*wlan*' -type f 2>/dev/null | grep -q . || { echo "the image has a saved wlan rfkill state" >&2; exit 1; }
for u in ssh NetworkManager avahi-daemon; do
    in_root systemctl is-enabled "$u.service" >/dev/null || { echo "$u.service is not enabled" >&2; exit 1; }
done
in_root systemctl is-enabled bluetooth.service >/dev/null || { echo "bluetooth.service is not enabled" >&2; exit 1; }
# The ready beep (docs/buzzer.md): the unit is enabled on every box (a no-op without a buzzer), the
# library it drives the line with is there. (The image build never drives the line.)
in_root systemctl is-enabled nightbase-beep-ready.service >/dev/null || { echo "nightbase-beep-ready.service is not enabled" >&2; exit 1; }
in_root systemctl is-enabled nightbase-box-boot.service >/dev/null || { echo "nightbase-box-boot.service is not enabled" >&2; exit 1; }
in_root /usr/sbin/nightbase-box status >/dev/null
in_root python3 -c 'import gpiod' || { echo "python3-libgpiod is missing (nightbase-beep)" >&2; exit 1; }
in_root systemctl is-enabled nightbase-seed-firmware.service >/dev/null || { echo "nightbase-seed-firmware.service is not enabled" >&2; exit 1; }
for u in nightbase-usb-reprobe nightbase-initramfs-firmware; do
    in_root systemctl is-enabled "$u.service" >/dev/null || { echo "$u.service is not enabled" >&2; exit 1; }
done
# The USB 3 driver probes from the initramfs: the hook that carries the firmware into it must be installed.
test -x "$R/usr/share/initramfs-tools/hooks/nightbase-firmware" || { echo "the initramfs firmware hook is missing" >&2; exit 1; }
! grep -Eq '^[[:space:]]*(dtoverlay=(pi3-)?disable-bt|dtoverlay=pi3-disable-bt)' "$R/boot/firmware/config.txt" || { echo "config.txt disables Bluetooth" >&2; exit 1; }
test ! -e "$R/etc/NetworkManager/system-connections/nightbase-hotspot.nmconnection" || { echo "a hotspot profile is in the image" >&2; exit 1; }
test "$(in_root getent shadow astro | cut -d: -f2 | cut -c1)" = "!" || { echo "astro is not locked" >&2; exit 1; }
# Raspberry Pi OS carries a placeholder user (pi, uid 1000) with no shell; it must stay unusable.
for u in $(in_root getent passwd | awk -F: '$3>=1000 && $3<60000 && $1!="astro" {print $1}'); do
    shell=$(in_root getent passwd "$u" | cut -d: -f7)
    pw=$(in_root getent shadow "$u" | cut -d: -f2)
    echo "other user: $u shell=$shell password field starts with '$(echo "$pw" | cut -c1)'"
    case "$shell" in */nologin|*/false) ;; *) echo "user $u has a login shell" >&2; exit 1 ;; esac
    case "$pw" in '!'*|'*'*) ;; *) echo "user $u has a password" >&2; exit 1 ;; esac
done
for k in $BASE_KERNEL_FLAVOURS; do test -d "$R/lib/modules/$k" || { echo "kernel $k lost" >&2; exit 1; }; done
test -f "$R/boot/firmware/kernel8.img" && test -f "$R/boot/firmware/initramfs8" || { echo "boot files missing" >&2; exit 1; }
# The Pi 5 (BCM2712) boots kernel_2712.img with initramfs_2712 and its own device tree, from the same boot
# partition; the plain Raspberry Pi box promises the Pi 5, so a base image that lost them is refused.
for f in kernel_2712.img initramfs_2712 bcm2712-rpi-5-b.dtb; do
    test -f "$R/boot/firmware/$f" || { echo "Pi 5 boot file $f is missing" >&2; exit 1; }
done
grep -q '^auto_initramfs=1' "$R/boot/firmware/config.txt" || { echo "config.txt lost auto_initramfs=1 (the Pi 5 initramfs would not load)" >&2; exit 1; }
grep -q 'PARTUUID' "$R/boot/firmware/cmdline.txt"
# The Renesas firmware is never in the image: it comes from the seed (the person's own backup).
test ! -e "$R/usr/lib/firmware/renesas_usb_fw.mem" || { echo "renesas_usb_fw.mem is in the image" >&2; exit 1; }
for m in pwm-gpio xhci-pci-renesas; do
    [ -n "$(find "$R/lib/modules" -name "$m.ko*" -print -quit)" ] || { echo "kernel module $m is missing" >&2; exit 1; }
done

echo "== forbidden-files check on the whole image content (root and boot)"
python3 "$W/build/check-forbidden.py" --dir "$R" --allow-list "$S/distro-firmware.list"

echo "== owner check: nothing outside /home and /srv/data is owned by a login user, / and /etc are root's"
python3 "$W/build/check-owners.py" --dir "$R"

echo "== every file no newer than SOURCE_DATE_EPOCH"
find "$R" -xdev -newermt "@$SOURCE_DATE_EPOCH" -print0 | xargs -0r touch -h --no-dereference -d "@$SOURCE_DATE_EPOCH"
find "$R/boot/firmware" -newermt "@$SOURCE_DATE_EPOCH" -print0 | xargs -0r touch -h -d "@$SOURCE_DATE_EPOCH"
sync
echo "== root tarball (the root partition only, for layers to build on)"
tar -C "$R" --one-file-system --sort=name --numeric-owner --xattrs --acls --mtime="@$SOURCE_DATE_EPOCH" --clamp-mtime -cf "$S/rootfs.tar" .
python3 "$W/build/check-forbidden.py" --tar "$S/rootfs.tar" --allow-list "$S/distro-firmware.list"
python3 "$W/build/check-owners.py" --tar "$S/rootfs.tar"
unmount_all
trap - EXIT

echo "== assembling the disk (GPT: boot, rootfs, seed, data)"
IMG="nightbase-rpi-$BOX-$VERSION.img"
python3 "$FB/disk.py" assemble --box "$BOXDIR/box.json" --boot-image "$S/boot.img" --root-dir "$R" -o "$S/$IMG" --layout-out "$S/layout.json"

echo "== compressing"
zstd -q -T0 -10 "$S/$IMG" -o "$OUT/$IMG.zst"
zstd -q -T0 -15 "$S/rootfs.tar" -o "$OUT/rootfs.tar.zst"
(cd "$S" && sha256sum "$IMG" rootfs.tar > "$OUT/SHA256SUMS.uncompressed")
python3 - "$NIGHTBASE_COMMIT" "$BOX" <<'PY' > "$OUT/build-info.json"
import json, os, sys
print(json.dumps({
    "flavour": "rpi",
    "box": sys.argv[2],
    "commit": sys.argv[1],
    "base_image": os.environ["BASE_IMAGE_NAME"],
    "base_image_url": os.environ["BASE_IMAGE_URL"],
    "base_image_sha256": os.environ["BASE_IMAGE_SHA256"],
    "source_date_epoch": int(os.environ["SOURCE_DATE_EPOCH"]),
    "booted_on_hardware": False,
}, indent=2))
PY
python3 "$W/build/make-manifest.py" --box "$BOXDIR/box.json" --version "$VERSION" --commit "$NIGHTBASE_COMMIT" \
    --flavour rpi --dir "$OUT" --disk-image "$IMG" --layout "$S/layout.json" --pins "$W/$FLAVOUR/pins.env" \
    --uncompressed-sums "$OUT/SHA256SUMS.uncompressed" > "$OUT/manifest.json"
(cd "$OUT" && sha256sum "$IMG.zst" rootfs.tar.zst packages.tsv build-info.json manifest.json > SHA256SUMS && cat SHA256SUMS.uncompressed >> SHA256SUMS && rm SHA256SUMS.uncompressed)
