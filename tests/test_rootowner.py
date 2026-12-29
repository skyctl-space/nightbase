# SPDX-License-Identifier: MIT
"""A login user must never own "/" or "/etc" (beta images did): the build check that refuses such an
image and the boot-time repair for a box that already has it. Against fakes; not run on hardware."""

import io
import os
import shutil
import stat
import tarfile
import tempfile
import unittest
from types import SimpleNamespace

import helpers
from nightbase import rootowner

check = helpers.load_script("check_owners", os.path.join(helpers.REPO, "build", "check-owners.py"))


def tar_of(entries):
    """entries: (name, uid, gid, mode, isdir)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, uid, gid, mode, isdir in entries:
            i = tarfile.TarInfo(name)
            i.uid, i.gid, i.mode = uid, gid, mode
            i.type = tarfile.DIRTYPE if isdir else tarfile.REGTYPE
            t.addfile(i, None if isdir else io.BytesIO(b""))
    d = tempfile.mkdtemp()
    path = os.path.join(d, "r.tar")
    with open(path, "wb") as f:
        f.write(buf.getvalue())
    return path


GOOD = [
    ("./", 0, 0, 0o755, True),
    ("./etc/", 0, 0, 0o755, True),
    ("./etc/systemd/", 0, 0, 0o755, True),
    ("./etc/shadow", 0, 42, 0o640, False),
    ("./usr/", 0, 0, 0o755, True),
    ("./var/mail/", 0, 8, 0o2775, True),
    ("./var/lib/avahi/x", 105, 108, 0o644, False),
    ("./home/astro/", 1000, 1000, 0o755, True),
    ("./home/astro/.bashrc", 1000, 1000, 0o644, False),
    ("./srv/data/", 0, 0, 0o755, True),
]


class BuildCheck(unittest.TestCase):
    def test_a_healthy_tree_passes(self):
        self.assertEqual(check.check_tar(tar_of(GOOD)), [])

    def test_the_beta_2_owners_are_refused(self):
        bad = [e if e[0] not in ("./", "./etc/", "./etc/systemd/") else (e[0], 1000, 1000, e[3], True) for e in GOOD]
        found = check.check_tar(tar_of(bad))
        self.assertEqual(len(found), 3, found)
        for p in ("is owned by 1000:1000",):
            self.assertTrue(any(f.startswith("/ ") for f in found), found)
        self.assertTrue(any(f.startswith("/etc ") for f in found), found)

    def test_a_deep_file_of_a_login_user_is_refused(self):
        found = check.check_tar(tar_of(GOOD + [("./usr/lib/skyctl-os/ready-beep", 1000, 0, 0o755, False)]))
        self.assertEqual(len(found), 1)
        self.assertIn("/usr/lib/skyctl-os/ready-beep", found[0])

    def test_a_group_writable_folder_of_a_login_group_is_refused(self):
        found = check.check_tar(tar_of(GOOD + [("./opt/x/", 0, 1000, 0o2775, True)]))
        self.assertEqual(len(found), 1)

    def test_a_system_user_below_a_strict_folder_is_fine_but_a_strict_child_must_be_root(self):
        self.assertEqual(check.check_tar(tar_of(GOOD + [("./usr/lib/x", 105, 0, 0o644, False)])), [])
        self.assertEqual(len(check.check_tar(tar_of(GOOD + [("./usr/lib/", 105, 0, 0o755, True)]))), 1)
        self.assertEqual(len(check.check_tar(tar_of(GOOD + [("./etc/default/", 105, 0, 0o755, True)]))), 1)

    def test_the_exceptions_are_the_users_home_and_the_data_mount(self):
        ok = GOOD + [("./srv/data/skyctl/", 998, 1000, 0o2775, True), ("./home/astro/x/y", 1000, 1000, 0o700, False)]
        self.assertEqual(check.check_tar(tar_of(ok)), [])
        # /home itself and any other place are not exceptions
        self.assertEqual(len(check.check_tar(tar_of(GOOD + [("./home/", 1000, 1000, 0o755, True)]))), 1)
        self.assertEqual(len(check.check_tar(tar_of(GOOD + [("./srv/other/", 1000, 1000, 0o755, True)]))), 1)

    def test_a_tarball_without_its_root_entry_is_refused(self):
        self.assertTrue(check.check_tar(tar_of(GOOD[1:])))

    def test_the_directory_walk_judges_the_same_way(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "etc", "systemd"))
        os.makedirs(os.path.join(root, "home", "astro"))
        found = check.check_dir(root)
        if os.getuid() == 0:
            self.assertEqual(found, [])
        else:
            # not root: every strict folder (/, /etc, /home) is "not root's", but the user's home is no exception to complain about
            self.assertTrue(any(f.startswith("/ ") for f in found), found)
            self.assertTrue(any(f.startswith("/etc ") for f in found), found)
            self.assertFalse(any("/home/astro" in f for f in found), found)


class Judge(unittest.TestCase):
    def test_judge(self):
        self.assertIsNone(check.judge("", 0, 0, stat.S_IFDIR | 0o755))
        self.assertIsNotNone(check.judge("", 1000, 1000, stat.S_IFDIR | 0o755))
        self.assertIsNotNone(check.judge("etc/skyctl-os", 1000, 0, stat.S_IFDIR | 0o755))
        self.assertIsNone(check.judge("etc/skyctl-os", 0, 0, stat.S_IFDIR | 0o755))


class Repair(unittest.TestCase):
    """The boot-time repair, with a fake owner table."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        for d in ("etc/systemd/system", "etc/skyctl-os", "etc/sudoers.d", "usr/lib/skyctl-os", "home/astro", "srv/data", "var/lib"):
            os.makedirs(os.path.join(self.root, d))
        with open(os.path.join(self.root, "etc", "shadow"), "w") as f:
            f.write("x")
        self.owners = {}

    def own(self, rel, uid, gid):
        self.owners[os.path.normpath(os.path.join(self.root, rel))] = (uid, gid)

    def lstat(self, p):
        uid, gid = self.owners.get(os.path.normpath(p), (0, 0))
        return SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=stat.S_IFDIR | 0o755)

    def fix(self):
        calls = []
        fixed = rootowner.repair(self.root, lstat=self.lstat, lchown=lambda p, u, g: calls.append((os.path.normpath(p), u, g)))
        return fixed, calls

    def test_a_healthy_box_is_not_touched(self):
        fixed, calls = self.fix()
        self.assertEqual((fixed, calls), ([], []))

    def test_the_beta_2_state_is_repaired(self):
        for rel in (".", "etc", "etc/systemd", "etc/skyctl-os"):
            self.own(rel, 1000, 1000)
        fixed, calls = self.fix()
        want = {os.path.normpath(os.path.join(self.root, r)) for r in (".", "etc", "etc/systemd", "etc/skyctl-os")}
        self.assertEqual({os.path.normpath(p) for p in fixed}, want)
        self.assertEqual({c[1:] for c in calls}, {(0, 0)})

    def test_the_users_home_and_data_are_left_alone(self):
        self.own("home/astro", 1000, 1000)
        self.own("srv/data", 1000, 1000)
        self.own("home", 1000, 1000)
        fixed, calls = self.fix()
        self.assertEqual(calls, [])

    def test_a_system_user_keeps_what_it_owns(self):
        self.own("var/lib", 105, 108)
        self.own("etc/sudoers.d", 0, 1000)
        fixed, calls = self.fix()
        self.assertEqual(calls, [])

    def test_a_deep_file_below_etc_is_repaired_with_its_group(self):
        self.own("etc/systemd/system", 1000, 1000)
        fixed, calls = self.fix()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:], (0, 0))

    def test_a_refused_chown_is_reported_not_raised(self):
        self.own("etc", 1000, 1000)

        def refuse(p, u, g):
            raise PermissionError("no")

        self.assertEqual(rootowner.repair(self.root, lstat=self.lstat, lchown=refuse), [])


class Wiring(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(helpers.REPO, *p)) as f:
            return f.read()

    def test_the_service_runs_before_tmpfiles_and_is_enabled(self):
        unit = self.read("packages", "nightbase", "root", "usr", "lib", "systemd", "system", "nightbase-rootowner.service")
        self.assertIn("Before=systemd-tmpfiles-setup.service", unit)
        self.assertIn("nightbase-rootowner.service", self.read("packages", "nightbase", "postinst"))

    def test_the_image_builds_run_the_owner_check(self):
        for fl in ("rpi", "rockchip"):
            self.assertIn("check-owners.py", self.read("flavours", fl, "build", "in-container.sh"))
