"""P0.7: a servo-render crash mid-job is retried on a fresh process (stub engine, no Servo build).

Run from poc/harness:  uv run python -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import csv
import errno
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

import p0  # noqa: E402
import p0.servo  # noqa: E402
from p0_5 import FULL_STABILIZE  # noqa: E402
from p0_6.bench import ModeBench  # noqa: E402

STUB = HARNESS / "tests" / "stub_servo_render.py"
PAIR = {"id": "p1", "target": None}
W, H = 32, 24


def items(runs: int = 2) -> list[tuple]:
    """Two before/after pairs: 4 jobs, the P0.5 item shape."""
    case = f"{PAIR['id']}@{W}x{H}"
    return [("pairs", "full", f"{case}/{variant}", PAIR, variant, "http://stub.invalid/", W, H, run,
             FULL_STABILIZE, "") for run in range(runs) for variant in ("before", "after")]


def read(path: pathlib.Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


class CrashRetryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.servo_tmp = self.tmp / "servo-tmp"
        (self.tmp / "state").mkdir()
        for patch in (mock.patch.object(p0.servo, "SERVO_BIN", STUB),
                      mock.patch.object(p0.servo, "SERVO_TMP_ROOT", self.servo_tmp)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_label(self, crash_job: str, times: int, max_retries: int = 1) -> tuple[ModeBench, str]:
        env = {"RENDERSIFT_STUB_CRASH": f"{crash_job}:{times}", "RENDERSIFT_STUB_STATE": str(self.tmp / "state")}
        bench = ModeBench(None, self.tmp / "work", self.tmp / "out", "signal", max_retries=max_retries)
        logs = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(logs):
            bench.run_servo(items())
        return bench, logs.getvalue()

    def assert_no_leftover_tmp(self):
        self.assertEqual(list(self.servo_tmp.iterdir()), [], "servo-render TMPDIRs left behind")

    def test_crash_then_retry_succeeds(self):
        bench, logs = self.run_label("p1@32x24/after#0", times=1)

        jobs = read(self.tmp / "out" / "jobs.csv")
        self.assertEqual([j["status"] for j in jobs], ["ok"] * 4)
        crashed = jobs[1]
        self.assertEqual((crashed["case"], crashed["retries"]), ("p1@32x24/after", "1"))
        self.assertIn("signal SIGSEGV", crashed["crash_reason"])
        self.assertIn("stub: forced crash on p1@32x24/after#0", crashed["crash_reason"])
        self.assertEqual([j["retries"] for j in jobs[2:]], ["0", "0"])
        self.assertEqual(bench.engine_starts, 2)  # the first process plus the one that ran the retry
        self.assertEqual(bench.crash_retries, 1)
        self.assertIn("retry 1/1 on a fresh process", logs)
        self.assertEqual([r["status"] for r in read(self.tmp / "out" / "renders.csv")], ["ok"] * 4)
        self.assertEqual([c["status"] for c in read(self.tmp / "out" / "checks.csv")], ["ok", "ok"])
        self.assert_no_leftover_tmp()

    def test_crash_then_retry_crashes_records_failure_and_run_finishes(self):
        bench, logs = self.run_label("p1@32x24/after#0", times=2)

        jobs = read(self.tmp / "out" / "jobs.csv")
        self.assertEqual(len(jobs), 4, "the run went on after the failed job")
        failed = jobs[1]
        self.assertEqual((failed["status"], failed["retries"]), ("crash", "1"))
        self.assertEqual(failed["crash_reason"].count("signal SIGSEGV"), 2)  # first attempt and the retry
        self.assertIn("stub: forced crash", failed["crash_reason"])
        self.assertEqual([j["status"] for j in (jobs[0], *jobs[2:])], ["ok"] * 3)
        renders = read(self.tmp / "out" / "renders.csv")
        self.assertEqual(renders[1]["status"], "crash")
        self.assertIn("signal SIGSEGV", renders[1]["error"])
        self.assertEqual([c["status"] for c in read(self.tmp / "out" / "checks.csv")], ["ok/crash", "ok"])
        self.assertEqual(bench.engine_starts, 3)  # first, retry, and a fresh one for the jobs after
        self.assertIn("out of retries (1), recorded as failed", logs)
        self.assert_no_leftover_tmp()

    def test_zero_retries_keeps_the_old_behavior(self):
        _, _ = self.run_label("p1@32x24/after#0", times=1, max_retries=0)

        jobs = read(self.tmp / "out" / "jobs.csv")
        self.assertEqual((jobs[1]["status"], jobs[1]["retries"]), ("crash", "0"))
        self.assertEqual([j["status"] for j in jobs[2:]], ["ok", "ok"])

    def test_error_after_a_successful_retry_still_closes_the_replacement_process(self):
        # Verifier case: SIGSEGV once, the retry succeeds on a fresh process, then recording its result fails
        # (ENOSPC). run_servo must still close that fresh process and remove its TMPDIR.
        env = {"RENDERSIFT_STUB_CRASH": "p1@32x24/after#0:1", "RENDERSIFT_STUB_STATE": str(self.tmp / "state")}
        bench = ModeBench(None, self.tmp / "work", self.tmp / "out", "signal")
        engines = []
        start, done = bench._new_servo, bench._done

        def tracked_start():
            engines.append(start())
            return engines[-1]

        def failing_done(engine, item, job, res, pending):
            if job["id"] == "p1@32x24/after#0":
                raise OSError(errno.ENOSPC, "No space left on device")
            done(engine, item, job, res, pending)

        bench._new_servo, bench._done = tracked_start, failing_done
        self.addCleanup(lambda: [e.kill() for e in engines])
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(OSError) as raised:
                bench.run_servo(items())

        self.assertEqual(raised.exception.errno, errno.ENOSPC)  # the injected error, not some other failure
        self.assertEqual(len(engines), 2)  # the first process and the replacement that ran the retry
        self.assertEqual([e.proc.pid for e in engines if e.proc.poll() is None], [], "servo-render left running")
        self.assert_no_leftover_tmp()

    def test_crash_in_warmup_is_retried(self):
        bench, _ = self.run_label("warmup#0", times=1)

        self.assertEqual([j["status"] for j in read(self.tmp / "out" / "jobs.csv")], ["ok"] * 4)
        self.assertEqual(bench.engine_starts, 2)
        self.assert_no_leftover_tmp()


class EntryPointWorkDirGuardTest(unittest.TestCase):
    """Every entry point that writes under WORK_ROOT refuses a work dir inside the repo and creates nothing there."""

    ENTRY_POINTS = ("p0.run", "p0_5.run", "p0_6.run", "p0_6.crashes")

    def test_each_entry_point_refuses_a_work_dir_inside_the_repo(self):
        for module in self.ENTRY_POINTS:
            with self.subTest(module=module):
                inside = p0.REPO / f".work-guard-test-{module.replace('.', '_')}-{os.getpid()}"
                self.addCleanup(lambda d=inside: __import__("shutil").rmtree(d, ignore_errors=True))
                env = {k: v for k, v in os.environ.items() if k not in ("P0_WORK_DIR", "P0_SERVO_TMP")}
                env[p0.WORK_DIR_ENV] = str(inside)
                proc = subprocess.run([sys.executable, "-m", module], cwd=HARNESS, env=env, capture_output=True,
                                      text=True, timeout=120)
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("is inside the repo", proc.stderr)
                self.assertFalse(inside.exists(), f"{module} created {inside.name} inside the repo")


class P0RunDirTest(unittest.TestCase):
    """p0.analyze finds PNGs where the run recorded them (environment.json work_dir), not under today's default."""

    PROBE = ("import json, pathlib, sys; from p0 import from_portable; from p0.analyze import run_dir; "
             "out = pathlib.Path(sys.argv[1]); env = json.loads((out / 'environment.json').read_text()); "
             "print(run_dir(out)); print(from_portable(env['work_dir']) if 'work_dir' in env else '')")

    def resolve(self, out: pathlib.Path, **extra: str) -> tuple[pathlib.Path, str]:
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-rundir-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        env = {k: v for k, v in os.environ.items() if k not in ("P0_WORK_DIR", "P0_RUN_DIR")}
        env.update(P0_CACHE=str(tmp / "legacy"), RENDERSIFT_WORK_DIR=str(tmp / "work"), **extra)
        proc = subprocess.run([sys.executable, "-c", self.PROBE, str(out)], cwd=HARNESS, env=env,
                              capture_output=True, text=True, timeout=60, check=True)
        got, want = proc.stdout.splitlines()
        return pathlib.Path(got), want

    def test_committed_p0_results_resolve_to_their_recorded_work_dir(self):
        got, want = self.resolve(p0.REPO / "poc" / "results")
        self.assertIn("legacy", want)  # the committed P0 run recorded $P0_CACHE/runs/<run_id>
        self.assertEqual(got, pathlib.Path(want))

    def test_results_without_a_recorded_work_dir_fall_back_to_the_work_root(self):
        out = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-out-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        (out / "environment.json").write_text('{"run_id": "r1"}')
        got, _ = self.resolve(out)
        self.assertEqual((got.parent.name, got.parent.parent.name, got.name), ("runs", "work", "r1"))

    def test_p0_run_dir_env_still_overrides(self):
        got, _ = self.resolve(p0.REPO / "poc" / "results", P0_RUN_DIR="/nonexistent/override")
        self.assertEqual(got, pathlib.Path("/nonexistent/override"))


class P0WorkDirOverrideReanalysisTest(unittest.TestCase):
    """A run written with P0_WORK_DIR outside $RENDERSIFT_WORK_DIR and $P0_CACHE records `<outside repo>/<name>`.
    Re-analysing it with the same P0_WORK_DIR must find that dir (P0, and P0.5/P0.6 via resolve_work)."""

    # Records the label exactly as p0.run / p0_5.run / p0_6.run do, then prints what each analysis resolves.
    PROBE = ("import json, pathlib, sys; from p0 import run_work_dir, portable; from p0.analyze import run_dir; "
             "from p0_5.analyze import resolve_work; import p0_6.analyze; "
             "out = pathlib.Path(sys.argv[1]); work = run_work_dir('r1'); label = portable(work); "
             "(out / 'environment.json').write_text(json.dumps({'run_id': 'r1', 'work_dir': label})); "
             "print(label); print(work); print(run_dir(out)); print(resolve_work(label)); "
             "print(p0_6.analyze.resolve_work(label))")

    def test_runs_written_with_p0_work_dir_resolve_to_it(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rendersift-p0wd-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        (tmp / "out").mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("P0_RUN_DIR", "P0_SERVO_TMP")}
        env.update(P0_CACHE=str(tmp / "legacy"), RENDERSIFT_WORK_DIR=str(tmp / "work"), P0_WORK_DIR=str(tmp / "custom"))
        proc = subprocess.run([sys.executable, "-c", self.PROBE, str(tmp / "out")], cwd=HARNESS, env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        label, work, p0_dir, p0_5_dir, p0_6_dir = proc.stdout.splitlines()
        self.assertEqual(label, "<outside repo>/r1")
        self.assertEqual(pathlib.Path(work), (tmp / "custom" / "r1").resolve())
        found = {pathlib.Path(d).resolve() for d in (p0_dir, p0_5_dir, p0_6_dir)}  # same dir; /tmp may be a symlink
        self.assertEqual(found, {pathlib.Path(work)}, "analysis did not find the P0_WORK_DIR run")


class WorkDirTest(unittest.TestCase):
    def test_repo_tree_is_refused(self):
        with self.assertRaises(p0.WorkDirError):
            p0.outside_repo(p0.REPO / ".p0-cache" / "runs", "work dir")

    def test_outside_path_is_accepted(self):
        out = pathlib.Path(tempfile.gettempdir()).resolve()
        self.assertEqual(p0.outside_repo(out, "work dir"), out)

    def test_portable_labels_round_trip_without_absolute_paths(self):
        label = p0.portable(p0.WORK_DIR / "runs" / "p0_6-x")
        self.assertEqual(label, f"${p0.WORK_DIR_ENV}/runs/p0_6-x")
        self.assertEqual(p0.from_portable(label), p0.WORK_DIR / "runs" / "p0_6-x")
        self.assertEqual(p0.from_portable("$P0_CACHE/runs/p0_5-x"), p0.CACHE / "runs" / "p0_5-x")


if __name__ == "__main__":
    unittest.main()
