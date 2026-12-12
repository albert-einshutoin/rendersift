"""P0.6 phases on top of the P0.5 bench (same jobs, stabilizer, detector, settle and timeouts).

  seq   the P0.5 pairs (30 pairs x 2 viewports x before/after) x N runs, all in ONE servo-render
        process per teardown mode (5 runs = 600 jobs + 1 warmup), then the same on Chromium.
        Besides the P0.5 renders/checks rows, every job adds a jobs.csv row with the engine's RSS
        and thread count right after the job, for the leak trend.
  diag  1 run with `--diag-docs`: live documents (memory report) when each job starts.
  tput  the pairs once (120 renders) through 1/4/8 parallel workers per mode, and Chromium with
        1/4/8 concurrent contexts in one browser. Each worker is warmed with one render first.
"""
from __future__ import annotations

import asyncio
import pathlib
import queue
import re
import threading
import time

import psutil

from p0.bench import SELF, Csv, is_servo, sampler
from p0.chromium import ChromiumSession, is_chromium
from p0.metrics import load_rgb, pixel_sha
from p0.rss import tree_rss
from p0.servo import ServoEngine, ServoProcessError, check_disk, render_until_loaded
from p0_5 import stabilize_js
from p0_5.bench import SETTLE_MS, TIMEOUT_MS, Bench, _f, findings_sha
from p0_5.engines import chromium_render, servo_job

from . import CHROMIUM, DEFAULT_MAX_RETRIES, log, servo_args

JOB_FIELDS = ["label", "job_index", "case", "run", "status", "engine_starts", "recycled", "restart_ms", "t_total_ms",
              "t_job_ms", "t_wait_ms", "teardown_ms", "teardown_signal", "docs_at_start", "rss_bytes", "threads",
              "retries", "crash_reason", "load_retries", "third_party_retries"]
TPUT_FIELDS = ["label", "rep", "engine", "parallel", "renders", "failures", "wall_s", "pages_per_min", "peak_rss_bytes"]
TPUT_RENDER_FIELDS = ["label", "rep", "parallel", "case", "status", "error", "png_sha", "findings_sha", "png"]
_ABS_PATH = re.compile(r"(?:/[^/\s:'\"]+)+/")


def clean_error(text: str) -> str:
    """Error text safe to commit: panic messages carry absolute source paths; keep only the file name."""
    return _ABS_PATH.sub("", str(text))[:300].strip()


def engine_of(label: str) -> str:
    return CHROMIUM if label == CHROMIUM else "servo"


class ModeBench(Bench):
    """One label (a teardown mode, or chromium): rows under out/, PNGs under work/<label>/."""

    def __init__(self, servers, work: pathlib.Path, out: pathlib.Path, label: str, diag_docs: bool = False,
                 recycle_every: int = 0, max_retries: int = DEFAULT_MAX_RETRIES):
        out.mkdir(parents=True, exist_ok=True)
        for stale in ("renders.csv", "checks.csv", "jobs.csv"):
            (out / stale).unlink(missing_ok=True)
        super().__init__(servers, work, out)
        self.label, self.diag_docs = label, diag_docs
        self.jobs = Csv(out / "jobs.csv", JOB_FIELDS)
        self.n_jobs = 0
        self.eng: ServoEngine | None = None
        self.peak_rss = 0
        self.rep = 0  # throughput repetition (PNG file name)
        self.engine_starts = 0  # servo-render processes started for this label's sequential run (1 = no restart)
        # Sequential run: replace servo-render after this many jobs on one process (0 = never). The job
        # that pays the restart carries its cost in t_total_ms (close + start happen inside its clock).
        self.recycle_every = recycle_every
        self.jobs_on_engine = 0
        self.restart_ms: float | None = None
        # P0.7: a job whose servo-render died is run again on a fresh process, up to max_retries times.
        self.max_retries = max_retries
        self.crash_retries = 0  # retries run in this label's sequential run (sum of the jobs.csv column)

    def job(self, engine, phase, mode, case_id, url, w, h, run, stab, probe) -> dict:
        # Same job as P0.5; only the PNG lands under the label so labels never overwrite each other.
        d = self.work / self.label / engine / phase / mode / case_id
        d.mkdir(parents=True, exist_ok=True)
        return {"id": f"{case_id}#{run}", "url": url, "width": w, "height": h,
                "out_settled": str(d / f"{run}.png"), "timeout_ms": TIMEOUT_MS, "settle_ms": SETTLE_MS,
                "stabilize_js": stabilize_js(stab), "probe_js": probe}

    # ---- sequential --------------------------------------------------------------------------
    def run_seq(self, items: list[tuple]) -> None:
        if engine_of(self.label) == CHROMIUM:
            with sampler(is_chromium) as s:
                asyncio.run(self.run_chromium(items))
        else:
            with sampler(is_servo) as s:
                self.run_servo(items)
        self.peak_rss = s.peak

    def _new_servo(self) -> ServoEngine:
        # Also the crash restart in P0.5's _servo_one: the replacement keeps this label's teardown mode.
        self.engine_starts += 1
        eng = ServoEngine(servo_args(self.label, self.diag_docs))
        self.eng = eng
        return eng

    def run_servo(self, work: list[tuple]) -> None:
        eng = self._new_servo()
        try:
            first = work[0]
            warmup = self.job("servo", "warmup", "x", "warmup", first[5], first[6], first[7], 0, first[9], first[10])
            eng, res, _ = self._render_retrying(eng, warmup)
            if res["status"] == "crash":  # not a measured job; the jobs below still get their own retries
                log(f"{self.label} warmup failed after {self.max_retries} retries: {res['error']}")
            pending = {}
            for item in work:
                eng = self._servo_one(eng, item, pending)
        finally:
            # self.eng is the newest process. After a crash swap inside _servo_one, an error while recording the
            # job (e.g. ENOSPC) skips the assignment above, so `eng` can be the dead one; close both.
            for e in {id(x): x for x in (eng, self.eng) if x is not None}.values():
                e.close()

    def _render_retrying(self, eng: ServoEngine, job: dict) -> tuple[ServoEngine, dict, int]:
        """Render `job`; when servo-render dies (signal, unexpected exit, or no answer in time) start a fresh
        process and run the same job again, up to max_retries times. Returns (live engine, result, retries).
        Out of retries: status `crash` and the reason of every death. A replacement process that cannot start
        raises (aborts the run loudly) rather than dropping jobs."""
        reasons: list[str] = []
        while True:
            try:
                res = render_until_loaded(eng, servo_job(job))
                self.jobs_on_engine += 1 + res["load_retries"] + res["third_party_retries"]
                break
            except ServoProcessError as e:
                eng.kill()  # also removes the dead process' TMPDIR
                reasons.append(clean_error(e))
                retry = len(reasons) <= self.max_retries
                log(f"{self.label} job {job['id']}: servo-render died ({reasons[-1]}); "
                    + (f"retry {len(reasons)}/{self.max_retries} on a fresh process" if retry
                       else f"out of retries ({self.max_retries}), recorded as failed"))
                eng = self._new_servo()  # the next job needs a live engine either way
                self.jobs_on_engine = 0
                if not retry:
                    res = {"status": "crash", "error": " || ".join(reasons)}
                    break
        res["retries"] = min(len(reasons), self.max_retries)
        self.crash_retries += res["retries"]
        res["crash_reason"] = " || ".join(reasons)
        return eng, res, res["retries"]

    def _servo_one(self, eng, item, pending):
        """P0.5's _servo_one plus recycling and crash retries: restarts and retries run inside the job's clock."""
        phase, mode, case_id, page, variant, url, w, h, run, stab, probe = item
        job = self.job("servo", phase, mode, case_id, url, w, h, run, stab, probe)
        t0 = time.perf_counter()
        self.restart_ms = None
        if self.recycle_every and self.jobs_on_engine >= self.recycle_every:
            eng.close()
            eng = self._new_servo()
            self.jobs_on_engine = 0
            self.restart_ms = (time.perf_counter() - t0) * 1000
        eng, res, _ = self._render_retrying(eng, job)
        res["t_total_ms"] = (time.perf_counter() - t0) * 1000
        self._done("servo", item, job, res, pending)
        return eng

    def _done(self, engine, item, job, res, pending):
        super()._done(engine, item, job, res, pending)
        self.n_jobs += 1
        check_disk(self.work)  # outside the job's clock
        rss, threads = self._engine_rss(engine)
        t_total, t_job = res.get("t_total_ms"), res.get("t_job_ms")
        self.jobs.add({
            "label": self.label, "job_index": self.n_jobs, "case": item[2], "run": item[8],
            "status": res.get("status"), "engine_starts": self.engine_starts if self.label != CHROMIUM else "",
            "recycled": int(self.restart_ms is not None) if engine != CHROMIUM else "",
            "restart_ms": _f(self.restart_ms),
            "t_total_ms": _f(t_total), "t_job_ms": _f(t_job),
            "t_wait_ms": _f(t_total - t_job) if t_total is not None and t_job is not None else "",
            "teardown_ms": _f(res.get("teardown_ms")), "teardown_signal": res.get("teardown_signal") or "",
            "docs_at_start": "" if res.get("docs_at_start") is None else res["docs_at_start"],
            "rss_bytes": rss, "threads": threads,
            "retries": res.get("retries", 0) if engine != CHROMIUM else "",
            "crash_reason": res.get("crash_reason") or "",
            "load_retries": res.get("load_retries", 0) if engine != CHROMIUM else "",
            "third_party_retries": res.get("third_party_retries", 0) if engine != CHROMIUM else "",
        })

    def _engine_rss(self, engine: str) -> tuple[int, int | str]:
        """RSS of the engine right after a job: the servo-render process, or all Chromium processes."""
        if engine == CHROMIUM:
            return tree_rss(SELF, lambda p: p.pid != SELF.pid and is_chromium(p)), ""
        try:
            return self.eng.ps.memory_info().rss, self.eng.ps.num_threads()
        except (psutil.Error, AttributeError):  # crashed and replaced mid-job
            return 0, ""

    # ---- throughput --------------------------------------------------------------------------
    def tput_servo(self, items: list[tuple], n: int, tput: Csv, renders: Csv) -> None:
        engines = [ServoEngine(servo_args(self.label)) for _ in range(n)]
        for eng in engines:
            self._warmup_servo(eng, items[0])
        todo: queue.Queue = queue.Queue()
        for item in items:
            todo.put(item)
        failures = []

        def worker(eng: ServoEngine):
            while True:
                try:
                    item = todo.get_nowait()
                except queue.Empty:
                    break
                job = self._tput_job("servo", item, n)
                try:
                    res = render_until_loaded(eng, servo_job(job))
                except ServoProcessError as e:
                    res = {"status": "crash", "error": str(e)}
                    eng.kill()
                    eng = ServoEngine(servo_args(self.label))
                self._tput_row(renders, n, item, job, res, failures)
            eng.close()

        with sampler(is_servo) as s:
            t0 = time.perf_counter()
            threads = [threading.Thread(target=worker, args=(e,)) for e in engines]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            wall = time.perf_counter() - t0
        self._tput_summary(tput, "servo", n, len(items), len(failures), wall, s.peak)

    async def tput_chromium(self, items: list[tuple], n: int, tput: Csv, renders: Csv) -> None:
        async with ChromiumSession() as session:
            browser = await session.launch()
            try:
                sem = asyncio.Semaphore(n)
                failures = []
                first = items[0]
                await asyncio.gather(*(chromium_render(browser, self.job(
                    "chromium", "warmup", "x", f"warmup{i}", first[5], first[6], first[7], 0, first[9], first[10]))
                    for i in range(n)))

                async def one(item):
                    async with sem:
                        job = self._tput_job("chromium", item, n)
                        res = await chromium_render(browser, job)
                        self._tput_row(renders, n, item, job, res, failures)

                with sampler(is_chromium) as s:
                    t0 = time.perf_counter()
                    await asyncio.gather(*(one(item) for item in items))
                    wall = time.perf_counter() - t0
            finally:
                await browser.close()
        self._tput_summary(tput, "chromium", n, len(items), len(failures), wall, s.peak)

    def _tput_job(self, engine, item, n) -> dict:
        phase, mode, case_id, page, variant, url, w, h, run, stab, probe = item
        return self.job(engine, f"tput{n}", mode, case_id, url, w, h, self.rep, stab, probe)

    def _tput_row(self, renders: Csv, n, item, job, res, failures) -> None:
        ok = res.get("status") == "ok"
        if not ok:
            failures.append(item[2])
        png = pathlib.Path(job["out_settled"])
        if ok and res.get("probe_result"):
            png.with_suffix(".json").write_text(res["probe_result"])
        renders.add({"label": self.label, "rep": self.rep, "parallel": n, "case": item[2], "status": res.get("status"),
                     "error": res.get("error") or "", "png_sha": pixel_sha(load_rgb(png)) if ok else "",
                     "findings_sha": findings_sha(res.get("probe_result")),
                     "png": png.relative_to(self.work).as_posix() if ok else ""})

    def _tput_summary(self, tput: Csv, engine, n, renders, failures, wall, peak) -> None:
        tput.add({"label": self.label, "rep": self.rep, "engine": engine, "parallel": n, "renders": renders, "failures": failures,
                  "wall_s": f"{wall:.2f}", "pages_per_min": f"{renders / wall * 60:.1f}", "peak_rss_bytes": peak})
