# SPDX-License-Identifier: MIT
import io
import os
import tarfile
import tempfile
import unittest

from helpers import REPO, load_script

check = load_script("check_forbidden", os.path.join(REPO, "build", "check-forbidden.py"))


class ForbiddenPaths(unittest.TestCase):
    def test_broadcom_and_zwo_names_are_refused(self):
        for p in [
            "lib/firmware/brcm/brcmfmac43456-sdio.bin",
            "usr/lib/firmware/brcm/BCM4345C5.hcd",
            "home/astro/fw_bcm43456c5_ag.bin",
            "tmp/NVRAM_AP6256.TXT",
            "anything/BCM4345C5.hcd",
            "lib/modules/4.19.219/extra/bcmdhd.ko",
            "lib/modules/6.18.43/extra/pwm_gpio_compat.ko",
            "lib/modules/4.19.219/pwm_gpio.ko",
            "usr/lib/firmware/cypress/cyfmac43455-sdio.bin",
            "vendor/etc/whatever",
            "opt/zwo/imager",
            "usr/lib/libASICamera2.so.1.36",
            "home/pi/ASIAIR/config",
            "blobs/rk356x_spl_loader_v1.23.114.bin",
            "./lib/firmware/brcm/x",
        ]:
            self.assertIsNotNone(check.why_forbidden(p), p)

    def test_ordinary_paths_pass(self):
        for p in [
            "usr/share/nightbase/box.json",
            "flavours/rockchip/boxes/asiair-plus-rk3568/box.json",
            "flavours/rockchip/boxes/asiair-plus-rk3568/dts/README.md",
            "lib/firmware/regulatory.db",
            "lib/modules/6.18.43-current-rockchip64/kernel/drivers/net/wireless/broadcom/brcm80211/brcmfmac/brcmfmac.ko",
            "usr/lib/aarch64-linux-gnu/libasound.so.2",
            "lib/firmware",
            "lib/firmware/brcm",
        ]:
            self.assertIsNone(check.why_forbidden(p), p)

    def test_asiair_name_outside_our_box_folder_is_refused(self):
        self.assertIsNotNone(check.why_forbidden("docs/asiair-backup.img"))

    def test_renesas_firmware_is_refused_by_name(self):
        for p in ["lib/firmware/renesas_usb_fw.mem", "usr/lib/firmware/renesas_usb_fw.mem.zst", "x/UPD720201.mem"]:
            self.assertIsNotNone(check.why_forbidden(p), p)

    def test_our_asiair_named_files_pass(self):
        for p in [
            "flavours/rpi/boxes/asiair-plus-cm4/box.json",
            "var/lib/dpkg/info/nightbase-box-asiair-plus-cm4.list",
            "boot/firmware/overlays/nightbase-asiair-plus.dtbo",
        ]:
            self.assertIsNone(check.why_forbidden(p), p)

    def test_the_allow_list_lifts_broadcom_rules_for_exact_paths_only(self):
        with tempfile.TemporaryDirectory() as d:
            lst = os.path.join(d, "allow.txt")
            with open(lst, "w") as f:
                f.write("/usr/lib/firmware/cypress/cyfmac43455-sdio.bin\n/usr/lib/firmware/brcm/BCM4345C0.hcd\n")
            saved = set(check.ALLOWED_EXACT)
            try:
                check.load_allow_list(lst)
                self.assertIsNone(check.why_forbidden("usr/lib/firmware/cypress/cyfmac43455-sdio.bin"))
                self.assertIsNone(check.why_forbidden("./usr/lib/firmware/brcm/BCM4345C0.hcd"))
                # another file in the same folder is still refused
                self.assertIsNotNone(check.why_forbidden("usr/lib/firmware/brcm/fw_bcm43456c5_ag.bin"))
                self.assertIsNotNone(check.why_forbidden("usr/lib/firmware/brcm/BCM4345C5.hcd"))
                # ZWO's names and the Renesas file are refused even if listed
                with open(lst, "a") as f:
                    f.write("/opt/zwo/imager\n/usr/lib/libASICamera2.so.1\n")
                check.load_allow_list(lst)
                self.assertIsNotNone(check.why_forbidden("opt/zwo/imager"))
                self.assertIsNotNone(check.why_forbidden("usr/lib/libASICamera2.so.1"))
            finally:
                check.ALLOWED_EXACT.clear()
                check.ALLOWED_EXACT.update(saved)

    def test_tree_mode_finds_a_planted_file_and_skips_git(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".git", "objects"))
            open(os.path.join(d, ".git", "objects", "fw_bcm43456c5_ag.bin"), "w").close()
            os.makedirs(os.path.join(d, "docs"))
            open(os.path.join(d, "docs", "ok.md"), "w").close()
            self.assertEqual(check.main(["--tree", d]), 0)
            open(os.path.join(d, "docs", "BCM4345C5.hcd"), "w").close()
            self.assertEqual(check.main(["--tree", d]), 1)

    def test_tar_mode(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rootfs.tar")
            with tarfile.open(path, "w") as tf:
                for name in ["./etc/hostname", "./lib/firmware/brcm/brcmfmac43456-sdio.txt"]:
                    info = tarfile.TarInfo(name)
                    info.size = 1
                    tf.addfile(info, io.BytesIO(b"x"))
            self.assertEqual(check.main(["--tar", path]), 1)

    def test_this_repository_is_clean(self):
        self.assertEqual(check.main(["--tree", REPO]), 0)


if __name__ == "__main__":
    unittest.main()
