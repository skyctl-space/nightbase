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

**Not verified on hardware.** Tested against fakes only; eMMC write speed and
wear are not measured.
