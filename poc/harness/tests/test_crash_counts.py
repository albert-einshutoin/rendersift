"""p0_6.crashes counts a job as ok only when servo-render said so, warmup included (fake engine, no Servo build).

Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from p0.servo import LOAD_FAILED, ServoProcessError  # noqa: E402
from p0_5 import FULL_STABILIZE  # noqa: E402
from p0_6 import crashes  # noqa: E402
from p0_6.bench import ModeBench  # noqa: E402

ITEMS = [("pairs", "full", f"p1@32x24/{v}", {"id": "p1"}, v, "http://stub.invalid/", 32, 24, 0, FULL_STABILIZE, "")
         for v in ("before", "after")]


def fake_engine(*results):
    """A ServoEngine stand-in whose renders return `results` in order (an exception is raised instead)."""
    queue = list(results)

    class FakeEngine:
        def __init__(self, *_args):
            self.proc = mock.Mock(returncode=None)

        def render(self, _job: dict) -> dict:
            nxt = queue.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return dict(nxt)

        def close(self) -> None:
            self.proc.returncode = 0

        def kill(self) -> None:
            self.proc.returncode = -11

    return FakeEngine


class OneStart(unittest.TestCase):
    def setUp(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-test-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.bench = ModeBench(None, tmp / "work", tmp / "out", "signal")

    def start(self, *results) -> dict:
        with mock.patch.object(crashes, "ServoEngine", fake_engine(*results)):
            return crashes.one_start(self.bench, "signal", ITEMS, 0, 3)

    def test_all_ok(self):
        row = self.start({"status": "ok"}, {"status": "ok"}, {"status": "ok"})
        self.assertEqual((row["status"], row["jobs_ok"], row["job_statuses"]), ("ok", 3, "ok ok ok"))

    def test_failed_warmup_is_not_counted_ok(self):
        row = self.start({"status": LOAD_FAILED}, {"status": "ok"}, {"status": "ok"})
        self.assertEqual(row["jobs_ok"], 2)
        self.assertEqual(row["job_statuses"], "load_failed ok ok")
        self.assertEqual(row["status"], "ok")  # the process itself started, ran every job and exited 0

    def test_failed_later_job_keeps_running_and_is_recorded(self):
        row = self.start({"status": "ok"}, {"status": "timeout"}, {"status": "ok"})
        self.assertEqual((row["status"], row["jobs_ok"], row["job_statuses"]), ("ok", 2, "ok timeout ok"))

    def test_crash_is_its_own_metric(self):
        row = self.start({"status": "ok"}, ServoProcessError("servo-render died"))
        self.assertEqual((row["status"], row["jobs_ok"], row["job_statuses"]), ("crash", 1, "ok"))
        self.assertEqual(row["exit_code"], -11)


if __name__ == "__main__":
    unittest.main()
