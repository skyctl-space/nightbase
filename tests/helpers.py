# SPDX-License-Identifier: MIT
"""Shared paths for the tests. The tests need Python 3.11 or later (tomllib)."""

import importlib.util
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBDIR = os.path.join(REPO, "rootfs", "usr", "lib", "nightbase")
BOXES = os.path.join(REPO, "boxes")
SCHEMA = os.path.join(REPO, "schema", "box.schema.json")

if LIBDIR not in sys.path:
    sys.path.insert(0, LIBDIR)


def load_script(name, path):
    """Import a script that has no .py suffix or lives outside a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def box_ids():
    return sorted(d for d in os.listdir(BOXES) if os.path.isfile(os.path.join(BOXES, d, "box.json")))
