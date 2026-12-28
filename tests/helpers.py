# SPDX-License-Identifier: MIT
"""Shared paths for the tests. The tests need Python 3.11 or later (tomllib)."""

import importlib.util
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBDIR = os.path.join(REPO, "packages", "nightbase", "root", "usr", "lib", "nightbase")
FLAVOURS = os.path.join(REPO, "flavours")
SCHEMA = os.path.join(REPO, "schema", "box.schema.json")

if LIBDIR not in sys.path:
    sys.path.insert(0, LIBDIR)


def load_script(name, path):
    """Import a script that has no .py suffix or lives outside a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def box_dirs():
    """{box id: its folder}, over every flavour (flavours/<flavour>/boxes/<box>)."""
    found = {}
    for fl in sorted(os.listdir(FLAVOURS)):
        boxes = os.path.join(FLAVOURS, fl, "boxes")
        if not os.path.isdir(boxes):
            continue
        for b in sorted(os.listdir(boxes)):
            if os.path.isfile(os.path.join(boxes, b, "box.json")):
                found[b] = os.path.join(boxes, b)
    return found


def box_ids():
    return sorted(box_dirs())


def box_dir(box):
    return box_dirs()[box]
