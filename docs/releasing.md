# Releasing

A release is a pushed tag; nothing else publishes. **Tags are pushed only by the owner.**

1. `VERSION` holds the version (`0.1.0`). A tag is `v0.1.0` or `v0.1.0-beta.1`: it must match `VERSION`
   (the workflow refuses anything else). A tag with a `-` makes a **pre-release**.
2. Optional: `docs/release-notes/<tag>.md` is put at the top of the notes.
3. `git tag v0.1.0-beta.1 && git push origin v0.1.0-beta.1` runs `.github/workflows/release.yml`: both boxes of
   the `rpi` flavour are built on arm64, bundled, and the release is created.

**Dry run:** Actions, Release, "Run workflow" (`workflow_dispatch`) does the same build and keeps the exact
release assets as the workflow artifact `release-assets` (7 days). No tag, no release.

## What a release holds

| Asset | |
|---|---|
| `nightbase-rpi-<box>-<version>.tar` | one per box: `manifest.json` and the zstd disk image at the top level. SkyCtl Imager lists and downloads this (the `.tar` whose name holds the box id) |
| `<that file>.tar.sha256` | its SHA-256, for clients that do not read GitHub's `digest` |
| `manifest-<box>.json` | the same manifest, to read without downloading |
| `packages-<box>.tsv` | every Debian package with its version |
| `SHA256SUMS` | all of the above |

The shipped manifest leaves out `files` (the rootfs tarball is a build output, not an asset). GitHub's limit is
2 GiB per asset; `build/release.py` fails the build over it (the bundles are about 0.6 GB; no splitting exists).

Boxes: `asiair-plus-cm4` and `raspberry-pi`. `touptek-stellavita-cm4` is built in CI but **not released** until a unit has booted it. **`asiair-plus-rk3568` is not released:** it has no boot image and no
bundle manifest yet (`docs/roadmap.md`).
