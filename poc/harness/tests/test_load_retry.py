"""P0.8: a render that servo-render reports as `load_failed` is run again (fake engine, no Servo build).

Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from p0.servo import (  # noqa: E402
    LOAD_FAILED, THIRD_PARTY_RETRIES, THIRD_PARTY_WARNINGS, ServoProcessError, render_until_loaded,
)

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


CDN = "https://cdn.example.com/inter.woff2"


def warned(n: int = 1) -> dict:
    """ok, but a third-party load failed."""
    return {"status": "ok", "net_error_count": n, "net_errors": [f"network error: dns x{n}"],
            THIRD_PARTY_WARNINGS: [CDN]}


def mixed() -> dict:
    return {**failed(2), THIRD_PARTY_WARNINGS: [CDN]}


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

    def test_ok_render_has_no_third_party_retries(self):
        res = self.run_it(FakeEngine({"status": "ok"}))
        self.assertEqual(res["third_party_retries"], 0)

    def test_third_party_only_failure_is_retried_once_then_kept_ok_with_warning(self):
        self.assertEqual(THIRD_PARTY_RETRIES, 1)
        eng = FakeEngine(warned(1), warned(3))
        res = self.run_it(eng)
        self.assertEqual((res["status"], res[THIRD_PARTY_WARNINGS]), ("ok", [CDN]))
        self.assertEqual((res["third_party_retries"], res["load_retries"]), (1, 0))
        self.assertEqual((len(eng.jobs), self.sleeps), (2, [0.1]))
        self.assertEqual(res["net_errors_retried"], 1)

    def test_third_party_failure_that_clears_on_retry_is_plain_ok(self):
        eng = FakeEngine(warned(), {"status": "ok"})
        res = self.run_it(eng)
        self.assertEqual((res["status"], res.get(THIRD_PARTY_WARNINGS)), ("ok", None))
        self.assertEqual(res["third_party_retries"], 1)

    def test_mixed_failure_follows_load_failed_retries_and_keeps_warnings(self):
        eng = FakeEngine(mixed(), mixed(), mixed())
        res = self.run_it(eng, retries=2)
        self.assertEqual((res["status"], res[THIRD_PARTY_WARNINGS]), (LOAD_FAILED, [CDN]))
        self.assertEqual((res["load_retries"], res["third_party_retries"]), (2, 0))
        self.assertEqual(len(eng.jobs), 3)

    def test_load_failed_then_third_party_only_gets_its_one_retry(self):
        eng = FakeEngine(failed(), warned(), warned())
        res = self.run_it(eng)
        self.assertEqual((res["status"], res[THIRD_PARTY_WARNINGS]), ("ok", [CDN]))
        self.assertEqual((res["load_retries"], res["third_party_retries"]), (1, 1))
        self.assertEqual(len(eng.jobs), 3)

    def test_process_death_propagates(self):
        eng = FakeEngine(failed(), ServoProcessError("signal SIGSEGV"))
        with self.assertRaises(ServoProcessError):
            self.run_it(eng)


class RestartCount(unittest.TestCase):
    """P0.6 restarts servo-render every N jobs; every render on the process counts, retries included."""

    def test_third_party_retry_counts_as_a_job_on_the_engine(self):
        from p0_6.bench import ModeBench
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        bench = ModeBench(None, tmp / "work", tmp / "out", "signal")
        eng = FakeEngine(failed(), warned(), {"status": "ok"})
        with mock.patch("p0.servo.time.sleep"):
            bench._render_retrying(eng, JOB)
        self.assertEqual(bench.jobs_on_engine, len(eng.jobs))


if __name__ == "__main__":
    unittest.main()
