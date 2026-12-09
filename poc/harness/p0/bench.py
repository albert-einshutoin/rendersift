"""Benchmark phases. Every render appends one row to runs.csv as it finishes."""
from __future__ import annotations

import asyncio
import csv
import json
import pathlib
import queue
import threading
import time

import psutil

from . import chromium
from .rss import PeakSampler
from .servo import ServoEngine, ServoProcessError

TIMEOUT_MS = 15000
SETTLE_MS = 300
RUN_FIELDS = ["engine", "phase", "parallel", "case", "page", "category", "viewport", "run", "status", "error",
              "t_cold_ms", "t_cold_total_ms", "t_native_ms", "t_settled_ms", "peak_rss_bytes", "marker_at_native", "marker_seen",
              "js_errors", "console_errors", "png_native", "png_settled"]
THROUGHPUT_FIELDS = ["engine", "parallel", "renders", "failures", "wall_s", "pages_per_min", "peak_rss_bytes"]
SELF = psutil.Process()


def is_servo(proc: psutil.Process) -> bool:
    try:
        return proc.name().startswith("servo-render")
    except (psutil.Error, SystemError, OSError):
        return False


def sampler(include) -> PeakSampler:
    return PeakSampler(lambda: [SELF], include=lambda p: p.pid != SELF.pid and include(p))


class Csv:
    def __init__(self, path: pathlib.Path, fields: list[str]):
        self.path, self.fields, self.lock = path, fields, threading.Lock()
        if not path.exists():
            with path.open("w", newline="") as f:
                csv.DictWriter(f, fields).writeheader()

    def add(self, row: dict):
        with self.lock, self.path.open("a", newline="") as f:
            csv.DictWriter(f, self.fields, extrasaction="ignore").writerow(row)


class Bench:
    def __init__(self, servers, pages: list[dict], viewports: list[list[int]], work: pathlib.Path, out: pathlib.Path):
        self.servers, self.work, self.out = servers, work, out
        self.cases = [(p, w, h) for p in pages for w, h in viewports]
        self.runs = Csv(out / "runs.csv", RUN_FIELDS)
        self.tput = Csv(out / "throughput.csv", THROUGHPUT_FIELDS)

    # ---- helpers -------------------------------------------------------
    def job(self, engine, phase, page, w, h, run, settled=True) -> dict:
        d = self.work / engine / phase / f"{page['id']}@{w}x{h}"
        d.mkdir(parents=True, exist_ok=True)
        return {"id": f"{page['id']}@{w}x{h}#{run}", "url": self.servers.url(page), "width": w, "height": h,
                "out_native": str(d / f"{run}-native.png"),
                "out_settled": str(d / f"{run}-settled.png") if settled else None,
                "timeout_ms": TIMEOUT_MS, "settle_ms": SETTLE_MS}

    def record(self, engine, phase, page, w, h, run, job, res, *, t0=None, t_end=None, rss=None, parallel=1):
        """Cold runs: t_cold_ms = engine start -> native PNG written; t_cold_total_ms = until the engine
        returned (includes post-PNG probes, and on Chromium the context close)."""
        t_png = res.get("t_png_abs")
        t_cold = (t_png - t0) * 1000 if t0 is not None and t_png is not None and res.get("status") == "ok" else None
        t_total = (t_end - t0) * 1000 if t0 is not None and t_end is not None else None
        ok = res.get("status") == "ok"
        self.runs.add({
            "engine": engine, "phase": phase, "parallel": parallel, "case": f"{page['id']}@{w}x{h}",
            "page": page["id"], "category": page["category"], "viewport": f"{w}x{h}", "run": run,
            "status": res.get("status"), "error": res.get("error") or "",
            "t_cold_ms": f"{t_cold:.1f}" if t_cold is not None else "",
            "t_cold_total_ms": f"{t_total:.1f}" if t_total is not None else "",
            "t_native_ms": _f(res.get("t_native_ms")), "t_settled_ms": _f(res.get("t_settled_ms")),
            "peak_rss_bytes": rss or "", "marker_at_native": res.get("marker_at_native"),
            "marker_seen": res.get("marker_seen"),
            "js_errors": json.dumps(res.get("page_errors", []), ensure_ascii=False),
            "console_errors": json.dumps(res.get("console_errors", []), ensure_ascii=False),
            "png_native": self._rel(job["out_native"]) if ok else "",
            "png_settled": self._rel(job["out_settled"]) if ok and job["out_settled"] else "",
        })

    def _rel(self, path: str) -> str:
        """PNG paths in runs.csv are relative to the run dir so the CSV carries no local paths."""
        return pathlib.Path(path).relative_to(self.work).as_posix()

    # ---- Servo -----------------------------------------------------------
    def servo_cold(self, runs: int):
        for page, w, h in self.cases:
            for run in range(runs):
                job = self.job("servo", "cold", page, w, h, run, settled=False)
                with sampler(is_servo) as s:
                    t0 = time.perf_counter()
                    t_end = None
                    try:
                        eng = ServoEngine()
                        res = eng.render(job)
                        t_end = time.perf_counter()
                        eng.close()
                    except ServoProcessError as e:
                        res = {"status": "crash", "error": str(e)}
                self.record("servo", "cold", page, w, h, run, job, res, t0=t0, t_end=t_end, rss=s.peak)

    def servo_warm(self, runs: int):
        eng = ServoEngine()
        for page, w, h in self.cases:
            for run in range(runs):
                job = self.job("servo", "warm", page, w, h, run)
                with PeakSampler(lambda: [eng.ps]) as s:
                    try:
                        res = eng.render(job)
                    except ServoProcessError as e:
                        res = {"status": "crash", "error": str(e)}
                        eng = ServoEngine()  # replace the dead engine and keep going
                self.record("servo", "warm", page, w, h, run, job, res, rss=s.peak)
        eng.close()

    def servo_throughput(self, n: int):
        engines = [ServoEngine() for _ in range(n)]
        todo: queue.Queue = queue.Queue()
        for case in self.cases:
            todo.put(case)
        failures = []

        def worker(eng: ServoEngine):
            while True:
                try:
                    page, w, h = todo.get_nowait()
                except queue.Empty:
                    return
                job = self.job("servo", f"tput{n}", page, w, h, 0)
                try:
                    res = eng.render(job)
                except ServoProcessError as e:
                    res = {"status": "crash", "error": str(e)}
                    eng = ServoEngine()
                if res.get("status") != "ok":
                    failures.append(job["id"])
                self.record("servo", "throughput", page, w, h, 0, job, res, parallel=n)

        with sampler(is_servo) as s:
            t0 = time.perf_counter()
            threads = [threading.Thread(target=worker, args=(e,)) for e in engines]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            wall = time.perf_counter() - t0
        for e in engines:
            e.close()
        self._tput("servo", n, len(failures), wall, s.peak)

    # ---- Chromium ----------------------------------------------------------
    async def chromium_cold(self, session: chromium.ChromiumSession, runs: int):
        for page, w, h in self.cases:
            for run in range(runs):
                job = self.job("chromium", "cold", page, w, h, run, settled=False)
                with sampler(chromium.is_chromium) as s:
                    t0 = time.perf_counter()
                    browser = await session.launch()
                    res = await chromium.render(browser, job)
                    t_end = time.perf_counter()
                    await browser.close()
                self.record("chromium", "cold", page, w, h, run, job, res, t0=t0, t_end=t_end, rss=s.peak)

    async def chromium_warm(self, session: chromium.ChromiumSession, runs: int):
        browser = await session.launch()
        for page, w, h in self.cases:
            for run in range(runs):
                job = self.job("chromium", "warm", page, w, h, run)
                with sampler(chromium.is_chromium) as s:
                    res = await chromium.render(browser, job)
                self.record("chromium", "warm", page, w, h, run, job, res, rss=s.peak)
        await browser.close()

    async def chromium_throughput(self, session: chromium.ChromiumSession, n: int):
        browser = await session.launch()
        sem = asyncio.Semaphore(n)
        failures = []

        async def one(page, w, h):
            async with sem:
                job = self.job("chromium", f"tput{n}", page, w, h, 0)
                res = await chromium.render(browser, job)
                if res["status"] != "ok":
                    failures.append(job["id"])
                self.record("chromium", "throughput", page, w, h, 0, job, res, parallel=n)

        with sampler(chromium.is_chromium) as s:
            t0 = time.perf_counter()
            await asyncio.gather(*(one(*c) for c in self.cases))
            wall = time.perf_counter() - t0
        await browser.close()
        self._tput("chromium", n, len(failures), wall, s.peak)

    def _tput(self, engine, n, failures, wall, peak):
        self.tput.add({"engine": engine, "parallel": n, "renders": len(self.cases), "failures": failures,
                       "wall_s": f"{wall:.2f}", "pages_per_min": f"{len(self.cases) / wall * 60:.1f}",
                       "peak_rss_bytes": peak})


def _f(v):
    return f"{v:.1f}" if isinstance(v, (int, float)) else ""
