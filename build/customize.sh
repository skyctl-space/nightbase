#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# mmdebstrap customize hook: turns the Debian root ($1) into Nightbase for $BOX.
# Runs in the builder container (outside the chroot), with /work the source.
set -euo pipefail

R=$1
W=/work
: "${BOX:?}" "${KERNEL_DEB:?}" "${SOURCE_DATE_EPOCH:?}"
in_root() { chroot "$R" "$@"; }

echo "== kernel ($KERNEL_VERSION)"
cp "$KERNEL_DEB" "$R/tmp/kernel.deb"
in_root env DEBIAN_FRONTEND=noninteractive dpkg -i /tmp/kernel.deb
rm -f "$R/tmp/kernel.deb"

echo "== Nightbase files"
# The shared layer, then the box's own files; owned by root, never group- or world-writable.
for src in "$W/rootfs" "$W/boxes/$BOX/rootfs"; do
    [ -d "$src" ] || continue
    tar -C "$src" --owner=0 --group=0 --mode='u+rwX,go+rX,go-w' -cf - . | tar -C "$R" -xpf - --no-overwrite-dir
done
install -D -m 0644 "$W/boxes/$BOX/box.json" "$R/usr/share/nightbase/box.json"
install -D -m 0644 "$W/schema/box.schema.json" "$R/usr/share/nightbase/box.schema.json"
install -D -m 0644 "$W/LICENSE" "$R/usr/share/doc/nightbase/LICENSE"
install -D -m 0644 "$W/NOTICE.md" "$R/usr/share/doc/nightbase/NOTICE.md"
find "$R/usr/lib/nightbase" -name '__pycache__' -prune -exec rm -rf {} +

echo "== fstab, host name, apt sources"
python3 - "$R" "$W/boxes/$BOX/box.json" <<'PY'
import json, sys
root, box_file = sys.argv[1], sys.argv[2]
box = json.load(open(box_file))
part = box["partitions"]
lines = [
    "# Nightbase (%s). Partitions by GPT name, the data file system by label." % box["id"],
    "PARTLABEL=%s\t/\text4\tdefaults,noatime,x-systemd.growfs\t0\t1" % part["root"],
    "LABEL=%s\t%s\text4\tdefaults,noatime,nofail\t0\t2" % (box["data"]["fs_label"], box["data"]["mountpoint"]),
]
if box["seed"]["after_use"] == "mkswap":
    lines.append("PARTLABEL=%s\tnone\tswap\tnofail,x-systemd.device-timeout=10s\t0\t0" % box["seed"]["partlabel"])
open(root + "/etc/fstab", "w").write("\n".join(lines) + "\n")
PY
echo nightbase > "$R/etc/hostname"
printf '127.0.0.1\tlocalhost\n127.0.1.1\tnightbase\n::1\t\tlocalhost ip6-localhost ip6-loopback\n' > "$R/etc/hosts"
rm -f "$R/etc/apt/sources.list"
cat > "$R/etc/apt/sources.list.d/debian.sources" <<EOF
Types: deb
URIs: http://deb.debian.org/debian
Suites: $DEBIAN_SUITE $DEBIAN_SUITE-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: $DEBIAN_SUITE-security
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
EOF
cat > "$R/etc/nightbase/release" <<EOF
NIGHTBASE_BOX=$BOX
NIGHTBASE_COMMIT=$NIGHTBASE_COMMIT
DEBIAN_SNAPSHOT=$DEBIAN_SNAPSHOT
KERNEL_VERSION=$KERNEL_VERSION
KERNEL_DEB_SHA256=$KERNEL_DEB_SHA256
EOF

echo "== groups, the user astro (locked: no password until the seed gives one)"
in_root systemd-sysusers
GROUPS_WANTED="sudo power dialout plugdev netdev bluetooth video users"
GROUPS_FOUND=""
for g in $GROUPS_WANTED; do
    if in_root getent group "$g" >/dev/null; then GROUPS_FOUND="$GROUPS_FOUND${GROUPS_FOUND:+,}$g"; fi
done
in_root useradd --create-home --shell /bin/bash --groups "$GROUPS_FOUND" --comment "Nightbase user" astro
# power.toml: the tar above strips group write; the group exists now (sysusers).
in_root chgrp power /etc/nightbase/power /etc/nightbase/power/power.toml
in_root chmod 2775 /etc/nightbase/power
in_root chmod 0664 /etc/nightbase/power/power.toml
in_root passwd --lock astro >/dev/null
in_root passwd --lock root >/dev/null

echo "== services"
in_root systemctl enable \
    nightbase-seed.service nightbase-power.service nightbase-data.service \
    nightbase-hotspot.service nightbase-ssh-hostkeys.service \
    ssh.service NetworkManager.service avahi-daemon.service bluetooth.service systemd-timesyncd.service
mkdir -p "$R/var/log/journal"

echo "== checks inside the root"
in_root systemd-analyze verify --man=no \
    /usr/lib/systemd/system/nightbase-seed.service \
    /usr/lib/systemd/system/nightbase-power.service \
    /usr/lib/systemd/system/nightbase-data.service \
    /usr/lib/systemd/system/nightbase-hotspot.service \
    /usr/lib/systemd/system/nightbase-ssh-hostkeys.service
in_root /usr/bin/nightbase-power list
in_root /usr/sbin/nightbase-seed --help >/dev/null
in_root /usr/sbin/nightbase-data status >/dev/null
test "$(in_root stat -c '%U:%G %a' /etc/nightbase/power/power.toml)" = "root:power 664" || { echo "power.toml: wrong owner or mode" >&2; exit 1; }
test "$(in_root stat -c '%U:%G %a' /etc/nightbase/power)" = "root:power 2775" || { echo "/etc/nightbase/power: wrong owner or mode" >&2; exit 1; }
test "$(in_root stat -c '%U:%G %a' /etc/nightbase)" = "root:root 755" || { echo "/etc/nightbase is not root-only" >&2; exit 1; }
test "$(in_root getent shadow astro | cut -d: -f2 | cut -c1)" = "!" || { echo "astro is not locked" >&2; exit 1; }
test -d "$R/lib/modules/$KERNEL_VERSION" || { echo "kernel modules missing" >&2; exit 1; }

echo "== package list"
in_root dpkg-query -W -f '${Package}\t${Version}\t${Architecture}\n' | sort > /out/packages.tsv

echo "== cleaning (no host keys, no machine id, no logs, no apt lists)"
rm -f "$R"/etc/ssh/ssh_host_*
: > "$R/etc/machine-id"
rm -f "$R/var/lib/dbus/machine-id"
rm -rf "$R"/var/lib/apt/lists/* "$R"/var/cache/apt/*.bin "$R"/var/cache/apt/archives/*.deb
rm -rf "$R"/var/log/apt/* "$R"/tmp/* "$R"/var/tmp/*
find "$R/var/log" -type f -name '*.log' -delete
rm -f "$R/var/cache/ldconfig/aux-cache" "$R/etc/ssh/ssh_host_"*
find "$R/usr/lib/nightbase" -name '__pycache__' -prune -exec rm -rf {} +

python3 - "$NIGHTBASE_COMMIT" "$BOX" <<'PY' > /out/build-info.json
import json, os, sys
print(json.dumps({
    "box": sys.argv[2],
    "commit": sys.argv[1],
    "debian_suite": os.environ["DEBIAN_SUITE"],
    "debian_snapshot": os.environ["DEBIAN_SNAPSHOT"],
    "source_date_epoch": int(os.environ["SOURCE_DATE_EPOCH"]),
    "kernel_version": os.environ["KERNEL_VERSION"],
    "kernel_deb_url": os.environ["KERNEL_DEB_URL"],
    "kernel_deb_sha256": os.environ["KERNEL_DEB_SHA256"],
    "kernel_source": "https://github.com/armbian/build (Linux 6.18.43)",
    "booted_on_hardware": False,
}, indent=2))
PY

# Every file no newer than SOURCE_DATE_EPOCH, so the tarball does not depend on when it was built.
# (/proc, /sys and /dev are mounted by mmdebstrap at this point: left alone.)
find "$R" -xdev \( -path "$R/proc" -o -path "$R/sys" -o -path "$R/dev" \) -prune \
    -o -newermt "@$SOURCE_DATE_EPOCH" -print0 | xargs -0r touch -h --no-dereference -d "@$SOURCE_DATE_EPOCH"
