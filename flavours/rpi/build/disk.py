#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Assemble the Raspberry Pi flavour's whole-disk image from its parts.

  disk.py guids --box BOX.json
      prints ROOT_PARTUUID=... BOOT_PARTUUID=... (shell syntax) so that fstab and
      cmdline.txt can name the partitions before the disk exists. The GUIDs are
      derived from the box and SOURCE_DATE_EPOCH, so the same inputs give the same ones.

  disk.py assemble --box BOX.json --boot-image BOOT.img (--root-dir DIR | --root-tar TAR)
                   -o DISK.img --layout-out LAYOUT.json
      builds the root ext4 and the empty data ext4, a zeroed seed partition, a GPT
      (names boot, rootfs, seed, data as in box.json), writes everything into one
      sparse file and checks the result.

The layout is the box's `image.partitions` (box.json): sizes in MiB, in order,
the first one starting 4 MiB in. The last partition (data) is small in the image and
grows to the end of the real disk at boot (docs/data-partition.md).
"""

import argparse
import json
import os
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
MIB = 1024 * 1024
SECTOR = 512
FIRST_SECTOR = 8192          # 4 MiB, a gap before the first partition
GPT_TAIL_SECTORS = 33
TYPE_CODE = {"boot": "0700", "root": "8300", "seed": "8300", "data": "8300"}
ROLE_NAME = {"boot": "boot", "root": "rootfs", "seed": "seed", "data": "data"}
COPY_CHUNK = 4 * MIB


def guid_for(box_id, what):
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "0")
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "nightbase:rpi:%s:%s:%s" % (box_id, epoch, what)))


def load_box(path):
    with open(path) as f:
        return json.load(f)


def cmd_guids(args):
    box = load_box(args.box)
    for role in ("root", "boot", "seed", "data"):
        print("%s_PARTUUID=%s" % (role.upper(), guid_for(box["id"], role)))
    print("DISK_GUID=%s" % guid_for(box["id"], "disk"))
    return 0


def plan(box):
    parts = box["image"]["partitions"]
    out = []
    start = FIRST_SECTOR
    for p in parts:
        size_sectors = p["size_mib"] * MIB // SECTOR
        out.append({
            "role": p["role"],
            "name": box["partitions"][p["role"]],
            "filesystem": p["filesystem"],
            "start_sector": start,
            "size_sectors": size_sectors,
            "partuuid": guid_for(box["id"], p["role"]),
            "grows_to_end_of_disk": bool(p.get("grows_to_end_of_disk")),
        })
        start += size_sectors
    total_sectors = (start + GPT_TAIL_SECTORS + 2047) // 2048 * 2048
    return out, total_sectors


def run(argv, **kw):
    print("+ " + " ".join(argv), flush=True)
    return subprocess.run(argv, check=True, **kw)


def copy_sparse(src, dst_fd, dst_offset, size):
    """Copy size bytes of file src to dst_fd at dst_offset, leaving all-zero chunks as holes."""
    zero = bytes(COPY_CHUNK)
    with open(src, "rb") as f:
        done = 0
        while done < size:
            chunk = f.read(min(COPY_CHUNK, size - done))
            if not chunk:
                break
            if chunk != zero[: len(chunk)]:
                os.pwrite(dst_fd, chunk, dst_offset + done)
            done += len(chunk)


def cmd_assemble(args):
    box = load_box(args.box)
    if box.get("image", {}).get("partition_table") != "gpt":
        raise SystemExit("this box has no image layout")
    parts, total_sectors = plan(box)
    epoch = os.environ["SOURCE_DATE_EPOCH"]
    os.environ["BOX"] = box["id"]
    tmp = os.path.dirname(os.path.abspath(args.output))
    images = {}

    for p in parts:
        size_bytes = p["size_sectors"] * SECTOR
        role = p["role"]
        if role == "boot":
            if os.path.getsize(args.boot_image) != size_bytes:
                raise SystemExit("the boot image is %d bytes, the box wants %d" % (os.path.getsize(args.boot_image), size_bytes))
            images[role] = args.boot_image
        elif role == "root":
            img = os.path.join(tmp, "root.ext4")
            src = args.root_dir or args.root_tar
            run([sys.executable, os.path.join(REPO, "build", "make-ext4.py"), src, img,
                 "--size-mib", str(size_bytes // MIB), "--label", "rootfs"])
            images[role] = img
        elif role == "data":
            img = os.path.join(tmp, "data.ext4")
            fs_uuid = guid_for(box["id"], "data-fs")
            if os.path.exists(img):
                os.unlink(img)
            run(["mke2fs", "-q", "-F", "-t", "ext4", "-L", box["data"]["fs_label"], "-m", "0", "-U", fs_uuid,
                 "-E", "hash_seed=%s,root_owner=0:0,lazy_itable_init=0,nodiscard" % fs_uuid,
                 img, "%dM" % (size_bytes // MIB)],
                env=dict(os.environ, E2FSPROGS_FAKE_TIME=epoch))
            images[role] = img
        elif role == "seed":
            images[role] = None  # zeros: the Imager writes the seed here, raw
        else:
            raise SystemExit("unknown role %s" % role)

    disk = args.output
    if os.path.exists(disk):
        os.unlink(disk)
    with open(disk, "wb") as f:
        f.truncate(total_sectors * SECTOR)
    cmd = ["sgdisk", "-o", "-U", guid_for(box["id"], "disk")]
    for i, p in enumerate(parts, 1):
        end = p["start_sector"] + p["size_sectors"] - 1
        cmd += ["-n", "%d:%d:%d" % (i, p["start_sector"], end),
                "-t", "%d:%s" % (i, TYPE_CODE[p["role"]]),
                "-c", "%d:%s" % (i, p["name"]),
                "-u", "%d:%s" % (i, p["partuuid"])]
    run(cmd + [disk])
    fd = os.open(disk, os.O_WRONLY)
    try:
        for p in parts:
            img = images[p["role"]]
            if img:
                copy_sparse(img, fd, p["start_sector"] * SECTOR, p["size_sectors"] * SECTOR)
        os.fsync(fd)
    finally:
        os.close(fd)
    for img in images.values():
        if img and img != args.boot_image and os.path.exists(img):
            os.unlink(img)

    run(["sgdisk", "-v", disk])
    run(["sgdisk", "-p", disk])
    layout = {
        "partition_table": "gpt",
        "disk_guid": guid_for(box["id"], "disk"),
        "disk_size_bytes": total_sectors * SECTOR,
        "sector_size": SECTOR,
        "partitions": [
            {"role": p["role"], "name": p["name"], "partuuid": p["partuuid"], "filesystem": p["filesystem"],
             "offset_bytes": p["start_sector"] * SECTOR, "size_bytes": p["size_sectors"] * SECTOR,
             "grows_to_end_of_disk": p["grows_to_end_of_disk"]}
            for p in parts
        ],
    }
    with open(args.layout_out, "w") as f:
        json.dump(layout, f, indent=2)
        f.write("\n")
    verify(disk, layout)
    return 0


def verify(disk, layout):
    """Read the finished disk back: the partition table, and each file system by offset."""
    out = subprocess.run(["sfdisk", "-J", disk], check=True, capture_output=True, text=True).stdout
    table = json.loads(out)["partitiontable"]
    assert table["label"] == "gpt"
    got = {p["name"]: (p["start"], p["size"], p["uuid"].lower()) for p in table["partitions"]}
    for p in layout["partitions"]:
        want = (p["offset_bytes"] // SECTOR, p["size_bytes"] // SECTOR, p["partuuid"].lower())
        if got.get(p["name"]) != want:
            raise SystemExit("partition %s is %s on the disk, expected %s" % (p["name"], got.get(p["name"]), want))
    for p in layout["partitions"]:
        if p["filesystem"] == "raw":
            continue
        part_file = disk + ".part"
        run(["dd", "if=" + disk, "of=" + part_file, "bs=%d" % MIB, "iflag=skip_bytes,count_bytes",
             "skip=%d" % p["offset_bytes"], "count=%d" % p["size_bytes"], "status=none"])
        if p["filesystem"] == "ext4":
            run(["e2fsck", "-fn", part_file], stdout=subprocess.DEVNULL)
        else:
            run(["fsck.fat", "-n", part_file], stdout=subprocess.DEVNULL)
        os.unlink(part_file)
    print("disk verified: %d partitions" % len(layout["partitions"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("guids")
    g.add_argument("--box", required=True)
    a = sub.add_parser("assemble")
    a.add_argument("--box", required=True)
    a.add_argument("--boot-image", required=True)
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--root-dir")
    src.add_argument("--root-tar")
    a.add_argument("-o", "--output", required=True)
    a.add_argument("--layout-out", required=True)
    args = ap.parse_args(argv)
    return {"guids": cmd_guids, "assemble": cmd_assemble}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
