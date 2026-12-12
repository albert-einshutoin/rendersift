"""P0.5 measurement phases. Every render follows the contract in engines.py.

Phases (each runs all Servo work first, then all Chromium work, so the engines never compete):
  pairs     P0.5 before/after pairs x 2 viewports x N warm runs, full stabilization. One "check"
            = render before + render after (each with the detector) + same-engine pixel diff.
  det       P0 fixtures (24 pages x 2 viewports) x N warm runs, without and with stabilization.
  ablation  h02 + v01 @1280 x N runs, one stabilizer switch at a time (root-cause study).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import pathlib
import time

import numpy as np

from p0.bench import Csv
from p0.chromium import ChromiumSession
from p0.metrics import CHANNEL_TOLERANCE, load_rgb, pixel_sha
from p0.servo import ServoEngine, ServoProcessError

from . import ABLATIONS, FULL_STABILIZE, detect_js, stabilize_js
from .engines import chromium_render, servo_job

TIMEOUT_MS = 15000
SETTLE_MS = 300  # same settle as P0
RENDER_FIELDS = ["engine", "phase", "mode", "case", "page", "variant", "viewport", "run", "status", "error",
                 "marker_seen", "t_marker_ms", "t_settled_ms", "t_probe_ms", "t_total_ms", "detector_ms",
                 "n_findings", "png", "png_sha", "findings_sha", "stabilize_error", "js_errors"]
CHECK_FIELDS = ["engine", "case", "pair", "viewport", "run", "status", "t_before_ms", "t_after_ms", "t_diff_ms",
                "t_check_ms", "diff_px"]


def diff_mask(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Same per-pixel rule as P0 (any channel moves > CHANNEL_TOLERANCE); sizes are equal here."""
    if a.shape != b.shape:
        h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
        pa, pb = (np.zeros((h, w, 3), np.uint8) for _ in range(2))
        pa[: a.shape[0], : a.shape[1]], pb[: b.shape[0], : b.shape[1]] = a, b
        a, b = pa, pb
    return np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2) > CHANNEL_TOLERANCE


def findings_sha(probe_result: str | None) -> str:
    """Hash of the detector output minus its own timing, for determinism of the findings."""
    if not probe_result:
        return ""
    data = json.loads(probe_result)
    data.get("meta", {}).pop("ms", None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


class Bench:
    def __init__(self, servers, work: pathlib.Path, out: pathlib.Path):
        self.servers, self.work = servers, work
        self.renders = Csv(out / "renders.csv", RENDER_FIELDS)
        self.checks = Csv(out / "checks.csv", CHECK_FIELDS)

    # ---- jobs --------------------------------------------------------------------------
    def job(self, engine, phase, mode, case_id, url, w, h, run, stab, probe) -> dict:
        d = self.work / engine / phase / mode / case_id
        d.mkdir(parents=True, exist_ok=True)
        return {"id": f"{case_id}#{run}", "url": url, "width": w, "height": h,
                "out_settled": str(d / f"{run}.png"), "timeout_ms": TIMEOUT_MS, "settle_ms": SETTLE_MS,
                "stabilize_js": stabilize_js(stab), "probe_js": probe}

    def pair_url(self, pair, variant) -> str:
        sep = "&" if "?" in pair["path"] else "?"
        return f"{self.servers.base[pair['server']]}{pair['path']}{sep}v={variant}"

    def record(self, engine, phase, mode, case_id, page, variant, w, h, run, job, res) -> None:
        ok = res.get("status") == "ok"
        probe = res.get("probe_result")
        if ok and probe:
            pathlib.Path(job["out_settled"]).with_suffix(".json").write_text(probe)
        meta = json.loads(probe)["meta"] if probe else {}
        self.renders.add({
            "engine": engine, "phase": phase, "mode": mode, "case": case_id, "page": page, "variant": variant,
            "viewport": f"{w}x{h}", "run": run, "status": res.get("status"), "error": res.get("error") or "",
            "marker_seen": res.get("marker_seen"), "t_marker_ms": _f(res.get("t_marker_ms")),
            "t_settled_ms": _f(res.get("t_settled_ms")), "t_probe_ms": _f(res.get("t_probe_ms")),
            "t_total_ms": _f(res.get("t_total_ms")), "detector_ms": meta.get("ms", ""),
            "n_findings": len(json.loads(probe)["findings"]) if probe else "",
            "png": pathlib.Path(job["out_settled"]).relative_to(self.work).as_posix() if ok else "",
            "png_sha": pixel_sha(load_rgb(job["out_settled"])) if ok else "",
            "findings_sha": findings_sha(probe), "stabilize_error": res.get("stabilize_error") or "",
            "js_errors": json.dumps(res.get("page_errors", []), ensure_ascii=False),
        })

    def check(self, engine, case_id, pair, w, h, run, res_b, res_a, job_b, job_a) -> None:
        ok = res_b.get("status") == "ok" and res_a.get("status") == "ok"
        t_diff, diff_px = None, None
        if ok:
            t0 = time.perf_counter()
            mask = diff_mask(load_rgb(job_b["out_settled"]), load_rgb(job_a["out_settled"]))
            diff_px = int(mask.sum())
            t_diff = (time.perf_counter() - t0) * 1000
        tb, ta = res_b.get("t_total_ms"), res_a.get("t_total_ms")
        self.checks.add({
            "engine": engine, "case": case_id, "pair": pair["id"], "viewport": f"{w}x{h}", "run": run,
            "status": "ok" if ok else f"{res_b.get('status')}/{res_a.get('status')}",
            "t_before_ms": _f(tb), "t_after_ms": _f(ta), "t_diff_ms": _f(t_diff),
            "t_check_ms": _f(tb + ta + t_diff) if ok else "", "diff_px": diff_px if ok else "",
        })

    # ---- work lists ----------------------------------------------------------------------
    def pair_work(self, pairs, viewports, runs):
        """(phase, mode, case_id, page, variant, url, w, h, run, stab, probe) in check order."""
        for run in range(runs):
            for pair in pairs:
                probe = detect_js([f"#{pair['target']}"] if pair.get("target") else [])
                for w, h in viewports:
                    case_id = f"{pair['id']}@{w}x{h}"
                    for variant in ("before", "after"):
                        yield ("pairs", "full", f"{case_id}/{variant}", pair, variant,
                               self.pair_url(pair, variant), w, h, run, FULL_STABILIZE, probe)

    def page_work(self, phase, pages, viewports, runs, modes):
        probe = detect_js([])
        for mode in modes:
            for run in range(runs):
                for page in pages:
                    for w, h in viewports:
                        yield (phase, mode, f"{page['id']}@{w}x{h}", page, "-", self.servers.url(page),
                               w, h, run, ABLATIONS[mode], probe)

    # ---- engines -------------------------------------------------------------------------
    def _new_servo(self) -> ServoEngine:
        """A fresh servo-render (start of a run, or the restart after a crash). P0.6 adds its mode args."""
        return ServoEngine()

    def run_servo(self, work: list[tuple]) -> None:
        eng = self._new_servo()
        try:
            self._warmup_servo(eng, work[0])
            pending = {}
            for item in work:
                eng = self._servo_one(eng, item, pending)
        finally:
            eng.close()

    def _warmup_servo(self, eng, item) -> dict:
        job = self.job("servo", "warmup", "x", "warmup", item[5], item[6], item[7], 0, item[9], item[10])
        return eng.render(servo_job(job))

    def _servo_one(self, eng, item, pending):
        phase, mode, case_id, page, variant, url, w, h, run, stab, probe = item
        job = self.job("servo", phase, mode, case_id, url, w, h, run, stab, probe)
        t0 = time.perf_counter()
        try:
            res = eng.render(servo_job(job))
        except ServoProcessError as e:
            res = {"status": "crash", "error": str(e)}
            eng.kill()
            eng = self._new_servo()
        # Harness wall clock around the whole job, like Chromium's (context create -> close).
        res["t_total_ms"] = (time.perf_counter() - t0) * 1000
        self._done("servo", item, job, res, pending)
        return eng

    async def run_chromium(self, work: list[tuple]) -> None:
        async with ChromiumSession() as session:
            browser = await session.launch()
            try:
                first = work[0]
                await chromium_render(browser, self.job("chromium", "warmup", "x", "warmup", first[5], first[6],
                                                        first[7], 0, first[9], first[10]))
                pending = {}
                for item in work:
                    phase, mode, case_id, page, variant, url, w, h, run, stab, probe = item
                    job = self.job("chromium", phase, mode, case_id, url, w, h, run, stab, probe)
                    res = await chromium_render(browser, job)
                    self._done("chromium", item, job, res, pending)
            finally:
                await browser.close()

    def _done(self, engine, item, job, res, pending):
        phase, mode, case_id, page, variant, url, w, h, run, stab, probe = item
        self.record(engine, phase, mode, case_id, page["id"], variant, w, h, run, job, res)
        if phase != "pairs":
            return
        base = case_id.rsplit("/", 1)[0]
        if variant == "before":
            pending[(base, run)] = (res, job)
        else:
            res_b, job_b = pending.pop((base, run))
            self.check(engine, base, page, w, h, run, res_b, res, job_b, job)

    def run_both(self, work: list[tuple]) -> None:
        self.run_servo(work)
        asyncio.run(self.run_chromium(work))


def _f(v):
    return f"{v:.1f}" if isinstance(v, (int, float)) else ""
