"""p0_5.near_miss: manifest checks and the false-positive summary (no engines needed).

Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from p0_5 import near_miss  # noqa: E402

PAIR = {"id": "n99-test", "detector": "misaligned"}
VIEWPORTS = [[32, 24]]
CARD = {"type": "misaligned", "selector": "#card-2"}
NAV = {"type": "nav-wrap", "selector": "#main-nav"}


def detector(table: dict):
    """(engine, variant, run) -> findings; anything not in the table is a failed render (None)."""
    return lambda engine, _case, variant, run: table.get((engine, variant, run))


class Manifest(unittest.TestCase):
    def test_committed_manifest_is_valid(self):
        pairs, viewports = near_miss.load_manifest()
        self.assertEqual(len(pairs), 8)
        self.assertEqual(viewports, [[1280, 800], [390, 844]])

    def write(self, pairs: list[dict]) -> pathlib.Path:
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-test-")) / "m.json"
        tmp.write_text(json.dumps({"viewports": VIEWPORTS, "pairs": pairs}))
        self.addCleanup(tmp.unlink)
        return tmp

    def good(self, **over) -> dict:
        p = {"id": "n99-x", "kind": "clean", "type": "spacing", "detector": "overlap", "threshold": "t",
             "framework": "static", "server": "fixtures", "path": "/p0_5/static/n01-card-nudge.html", "target": None}
        return {**p, **over}

    def test_rejects_bug_pairs_reused_ids_and_missing_files(self):
        for bad in (self.good(kind="bug"), self.good(target="card-2"), self.good(id="c01-button-color"),
                    self.good(path="/p0_5/static/nope.html"), self.good(threshold="")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                near_miss.load_manifest(self.write([bad]))
        with self.assertRaises(ValueError):
            near_miss.load_manifest(self.write([self.good(), self.good()]))


class Summarize(unittest.TestCase):
    def rows(self, table: dict, runs: int = 2) -> dict:
        return {r["engine"]: r for r in near_miss.summarize([PAIR], VIEWPORTS, runs, detector(table))}

    def test_same_findings_before_and_after_is_clean(self):
        table = {(e, v, r): [NAV] for e in ("servo", "chromium") for v in ("before", "after") for r in (0, 1)}
        rows = self.rows(table)
        self.assertEqual((rows["servo"]["runs_ok"], rows["servo"]["false_positive"]), (2, False))

    def test_a_new_key_in_one_run_is_a_false_positive(self):
        table = {(e, v, r): [] for e in ("servo", "chromium") for v in ("before", "after") for r in (0, 1)}
        table[("chromium", "after", 1)] = [CARD]
        rows = self.rows(table)
        self.assertFalse(rows["servo"]["false_positive"])
        self.assertEqual(rows["chromium"]["runs_with_new"], 1)
        self.assertEqual(rows["chromium"]["new_keys"], "misaligned #card-2")
        self.assertIn("chromium: false positives 1/1 (n99-test@32x24)",
                      near_miss.headline(list(rows.values())))

    def test_failed_render_is_not_counted_as_clean(self):
        table = {(e, v, 0): [] for e in ("servo", "chromium") for v in ("before", "after")}
        rows = self.rows(table)  # run 1 has no renders at all
        self.assertEqual((rows["servo"]["runs_ok"], rows["servo"]["runs_with_new"]), (1, 0))
        self.assertIn("1 cases with failed runs", near_miss.headline(list(rows.values())))


if __name__ == "__main__":
    unittest.main()
