"""P0.8: a render that servo-render reports as `load_failed` is run again (fake engine, no Servo build).

Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import pathlib
import sys
import unittest

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from p0.servo import LOAD_FAILED, ServoProcessError, render_until_loaded  # noqa: E402

JOB = {"id": "p1#0", "timeout_ms": 1000}


class FakeEngine:
    """Returns the given results in order; an exception in the list is raised instead."""

    def __init__(self, *results):
        self.results = list(results)
        self.jobs: list[dict] = []

    def render(self, job: dict) -> dict:
        self.jobs.append(job)
        nxt = self.results.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return dict(nxt)


def failed(n: int = 2) -> dict:
    return {"status": LOAD_FAILED, "net_error_count": n, "net_errors": [f"network error: reset x{n}"]}


class RenderUntilLoaded(unittest.TestCase):
    def setUp(self):
        self.sleeps: list[float] = []

    def run_it(self, eng: FakeEngine, retries: int = 3) -> dict:
        return render_until_loaded(eng, JOB, retries=retries, delay_s=0.1, sleep=self.sleeps.append)

    def test_ok_render_runs_once(self):
        eng = FakeEngine({"status": "ok"})
        res = self.run_it(eng)
        self.assertEqual((res["status"], res["load_retries"], res["net_errors_retried"]), ("ok", 0, 0))
        self.assertEqual((len(eng.jobs), self.sleeps), (1, []))

    def test_load_failed_render_is_run_again_until_ok(self):
        eng = FakeEngine(failed(2), failed(5), {"status": "ok"})
        res = self.run_it(eng)
        self.assertEqual((res["status"], res["load_retries"], res["net_errors_retried"]), ("ok", 2, 7))
        self.assertEqual(eng.jobs, [JOB, JOB, JOB])
        self.assertEqual(self.sleeps, [0.1, 0.2])
        self.assertEqual(res["net_error_retried_sample"], "network error: reset x2")

    def test_out_of_retries_keeps_load_failed(self):
        eng = FakeEngine(failed(), failed(), failed())
        res = self.run_it(eng, retries=2)
        self.assertEqual((res["status"], res["load_retries"]), (LOAD_FAILED, 2))
        self.assertEqual(len(eng.jobs), 3)

    def test_other_failures_are_not_retried(self):
        eng = FakeEngine({"status": "timeout"})
        self.assertEqual(self.run_it(eng)["load_retries"], 0)
        self.assertEqual(len(eng.jobs), 1)

    def test_process_death_propagates(self):
        eng = FakeEngine(failed(), ServoProcessError("signal SIGSEGV"))
        with self.assertRaises(ServoProcessError):
            self.run_it(eng)


if __name__ == "__main__":
    unittest.main()
