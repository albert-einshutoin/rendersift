"""Entry point: python -m p0_5.run [--quick] [--phases pairs,det,ablation]

Writes raw rows to poc/results/p0_5/{renders,checks}.csv as renders finish, then runs the analysis
(p0_5.analyze), which reads the PNGs + detector JSON from the work dir under $RENDERSIFT_WORK_DIR.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import pathlib
import time

from p0.chromium import ChromiumSession
from p0.run import environment
from p0.server import Servers

from p0 import run_work_dir

from . import ABLATIONS, P0_PAGES, PAIRS_FILE, RESULTS, analyze, portable
from .bench import Bench

ABLATION_PAGES = ("h02-iframes-animation", "v01-board")
ABLATION_VIEWPORT = [[1280, 800]]


async def chromium_version() -> str:
    async with ChromiumSession() as s:
        return await s.version()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="pairs,det,ablation")
    ap.add_argument("--runs-pairs", type=int, default=5)
    ap.add_argument("--runs-det", type=int, default=10)
    ap.add_argument("--quick", action="store_true", help="4 pairs, 2 P0 pages, 2 runs each")
    ap.add_argument("--out", default=str(RESULTS))
    args = ap.parse_args()
    work = run_work_dir(f"p0_5-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}")  # repo-tree check, nothing created yet

    manifest = json.loads(PAIRS_FILE.read_text())
    pairs, viewports = manifest["pairs"], manifest["viewports"]
    pages = json.loads(P0_PAGES.read_text())["pages"]
    page_ids = {p["id"] for p in pages}
    missing = set(ABLATION_PAGES) - page_ids
    if missing:
        raise SystemExit(f"ablation pages missing from pages.json: {sorted(missing)}")
    if args.quick:
        keep = {"b01-promo-overflow", "b10-tabs-wrap", "c01-button-color", "c09-tab-copy"}
        pairs = [p for p in pairs if p["id"] in keep]
        pages = [p for p in pages if p["id"] in ABLATION_PAGES]
        args.runs_pairs, args.runs_det = 2, 2
    phases = set(args.phases.split(","))

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("renders.csv", "checks.csv"):
        (out / stale).unlink(missing_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()

    with Servers() as servers:
        bench = Bench(servers, work, out)
        items: list[tuple] = []
        if "pairs" in phases:
            items += list(bench.pair_work(pairs, viewports, args.runs_pairs))
        if "det" in phases:
            items += list(bench.page_work("det", pages, viewports, args.runs_det, ("none", "full")))
        if "ablation" in phases:
            abl = [p for p in pages if p["id"] in ABLATION_PAGES]
            items += list(bench.page_work("ablation", abl, ABLATION_VIEWPORT, args.runs_det,
                                          tuple(ABLATIONS)))
        print(f"[p0_5] {len(items)} renders per engine; work dir {portable(work)}", flush=True)
        t = time.perf_counter()
        bench.run_servo(items)
        print(f"[p0_5] servo done in {time.perf_counter() - t:.0f}s", flush=True)
        t = time.perf_counter()
        asyncio.run(bench.run_chromium(items))
        print(f"[p0_5] chromium done in {time.perf_counter() - t:.0f}s", flush=True)

    meta = {
        "environment": environment(asyncio.run(chromium_version())),
        "work_dir": portable(work), "phases": sorted(phases), "quick": args.quick,
        "runs_pairs": args.runs_pairs, "runs_det": args.runs_det, "renders_per_engine": len(items),
        "bench_wall_s": round(time.perf_counter() - started, 1),
    }
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    analyze.main(out, work, write_docs=not args.quick)
    print(f"[p0_5] total wall-clock {time.perf_counter() - started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
