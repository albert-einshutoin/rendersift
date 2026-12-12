"""rs-detect.js overlap check: how far text ink past a box (scroll size > client size) grows the box.

Runs the real detector in node against a fake two-element DOM (tests/fake_dom.js).
Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from p0_5 import detect_js  # noqa: E402

FAKE_DOM = pathlib.Path(__file__).with_name("fake_dom.js")
NODE = shutil.which("node")


def detect(elements: list[dict]) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="rendersift-test-") as tmp:
        script, spec = pathlib.Path(tmp) / "detect.js", pathlib.Path(tmp) / "spec.json"
        script.write_text(detect_js([]))
        spec.write_text(json.dumps({"viewport": [800, 600], "elements": elements}))
        out = subprocess.run([NODE, str(FAKE_DOM), str(script), str(spec)], check=True, capture_output=True, text=True)
    return json.loads(out.stdout)["findings"]


def overlaps(findings: list[dict]) -> list[str]:
    return [f"{f['selector']} with {f['detail']['with']}" for f in findings if f["type"] == "overlap"]


def stacked(overhang: int) -> list[dict]:
    """A 26 px title whose box overlaps the text below by 1 px; its ink runs `overhang` px past its box."""
    return [{"tag": "h2", "id": "title", "text": "Invoice", "rect": [10, 100, 300, 26], "scroll": [300, 26 + overhang]},
            {"tag": "p", "id": "body", "text": "Due 1 Jan", "rect": [10, 125, 300, 24]}]


def side_by_side(overhang: int) -> list[dict]:
    """The same 1 px overlap across, with the ink running `overhang` px past the left box's right edge."""
    return [{"tag": "span", "id": "label", "text": "Total", "rect": [10, 100, 100, 24], "scroll": [100 + overhang, 24]},
            {"tag": "span", "id": "amount", "text": "$12", "rect": [109, 100, 60, 24]}]


@unittest.skipUnless(NODE, "node is not installed")
class InkTolerance(unittest.TestCase):
    def test_ink_up_to_2px_does_not_grow_the_box(self):
        for build in (stacked, side_by_side):
            for overhang in (0, 1, 2):
                with self.subTest(layout=build.__name__, overhang=overhang):
                    self.assertEqual(overlaps(detect(build(overhang))), [])

    def test_ink_over_2px_grows_the_box_into_an_overlap(self):
        self.assertEqual(overlaps(detect(stacked(3))), ["#title with #body"])
        self.assertEqual(overlaps(detect(side_by_side(3))), ["#label with #amount"])

    def test_box_overlap_of_2px_is_still_reported_without_ink(self):
        layout = stacked(0)
        layout[1]["rect"] = [10, 124, 300, 24]  # boxes overlap by 2 px (MIN_OVERLAP)
        self.assertEqual(overlaps(detect(layout)), ["#title with #body"])


if __name__ == "__main__":
    unittest.main()
