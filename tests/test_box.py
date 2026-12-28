# SPDX-License-Identifier: MIT
import json
import os
import unittest

from helpers import SCHEMA, box_dir, box_ids

try:
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None


def load(box):
    with open(os.path.join(box_dir(box), "box.json")) as f:
        return json.load(f)


class BoxFiles(unittest.TestCase):
    def test_there_is_at_least_one_box(self):
        self.assertIn("asiair-plus-rk3568", box_ids())

    def test_boxes_validate_against_the_schema(self):
        if jsonschema is None:
            if os.environ.get("NIGHTBASE_REQUIRE_JSONSCHEMA") == "1":
                self.fail("jsonschema is required in CI (pip install jsonschema)")
            self.skipTest("jsonschema not installed")
        with open(SCHEMA) as f:
            schema = json.load(f)
        jsonschema.Draft202012Validator.check_schema(schema)
        for box in box_ids():
            with self.subTest(box=box):
                jsonschema.Draft202012Validator(schema).validate(load(box))

    def test_cross_field_rules(self):
        for box in box_ids():
            with self.subTest(box=box):
                b = load(box)
                self.assertEqual(b["id"], box, "id must equal the folder name")
                ids = [p["id"] for p in b["power_outputs"]]
                self.assertEqual(len(ids), len(set(ids)), "power output ids must be unique")
                nodes = [(p["of_node"], p["channel"]) for p in b["power_outputs"]]
                self.assertEqual(len(nodes), len(set(nodes)), "two ports on one PWM channel")
                self.assertEqual(b["seed"]["partlabel"], b["partitions"]["seed"])
                self.assertEqual(b["data"]["partlabel"], b["partitions"]["data"])
                labels = list(b["partitions"].values())
                self.assertEqual(len(labels), len(set(labels)), "one partition per role")
                targets = [t for f in b["firmware"] for t in f["install_as"]]
                self.assertEqual(len(targets), len(set(targets)))
                for t in targets:
                    self.assertNotIn("..", t.split("/"))

    def test_an_unverified_box_says_so(self):
        for box in box_ids():
            b = load(box)
            if not b["verified_on_hardware"]:
                self.assertIn("never booted", b.get("notes", "").lower(), box)


if __name__ == "__main__":
    unittest.main()
