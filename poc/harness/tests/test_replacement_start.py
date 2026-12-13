"""P0.8: a servo-render that crashes mid-run is replaced; a replacement that fails to start must not pass silently.

Fake engine, no Servo build. Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import csv
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from p0.bench import Csv  # noqa: E402
from p0.servo import ServoProcessError  # noqa: E402
from p0_5 import FULL_STABILIZE  # noqa: E402
from p0_6.bench import ModeBench  # noqa: E402
from p0_8 import run as p08_run  # noqa: E402


def item(case: str) -> tuple:
    return ("pairs", "full", f"{case}@32x24/before", {"id": case}, "before", "http://stub.invalid/", 32, 24, 0,
            FULL_STABILIZE, "")


def fake_engine(starts: list, fail_start_at: int | None):
    """Every real job crashes the process; start number `fail_start_at` (1-based) fails too."""

    class FakeEngine:
        def __init__(self, *_a):
            starts.append(1)
            if len(starts) == fail_start_at:
                raise ServoProcessError("startup SIGSEGV on replacement")

        def render(self, job):
            if job["id"].startswith("warmup"):
                return {"status": "ok"}
            raise ServoProcessError("mid-job SIGSEGV")

        def kill(self):
            pass

        def close(self):
            pass

    return FakeEngine


class ReplacementStart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = pathlib.Path(self.tmp.name)
        self.bench = ModeBench(None, tmp / "work", tmp / "out", "default")
        self.csv_path = tmp / "renders.csv"
        self.rows = Csv(self.csv_path, p08_run.RENDER_FIELDS)
        self.items = [item("p1"), item("p2")]
        self.ref = {it[2]: {frozenset()} for it in self.items}
        self.starts: list = []

    def tearDown(self):
        self.tmp.cleanup()

    def level(self) -> p08_run.Level:
        return p08_run.Level(self.bench, "t", 0, 1, self.ref, self.rows, load_retry=False)

    def rendered(self) -> list[dict]:
        if not self.csv_path.exists():
            return []
        with self.csv_path.open(newline="") as f:
            return list(csv.DictReader(f))

    def test_failed_replacement_aborts_the_level_after_recording_the_crash(self):
        lv = self.level()
        with mock.patch.object(p08_run, "ServoEngine", fake_engine(self.starts, fail_start_at=2)):
            with self.assertRaisesRegex(Exception, "1/2 renders.*startup SIGSEGV on replacement"):
                lv.run(self.items)
        rows = self.rendered()
        self.assertEqual([(r["case"], r["status"]) for r in rows], [("p1@32x24/before", "crash")])
        self.assertEqual((lv.stats["renders"], lv.stats["not_ok"]), (1, 1))

    def test_no_replacement_after_the_last_item(self):
        lv = self.level()
        with mock.patch.object(p08_run, "ServoEngine", fake_engine(self.starts, fail_start_at=None)):
            s = lv.run(self.items)
        self.assertEqual([r["status"] for r in self.rendered()], ["crash", "crash"])
        self.assertEqual((s["renders"], s["not_ok"]), (2, 2))
        # 1 initial engine + 1 replacement after p1's crash; none after p2, the last item.
        self.assertEqual(len(self.starts), 2)


if __name__ == "__main__":
    unittest.main()
