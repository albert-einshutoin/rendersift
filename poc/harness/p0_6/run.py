"""Entry point: python -m p0_6.run [--quick] [--phases seq,diag,tput] [--modes fixed200,none,...] [--max-retries N]

Raw rows go to poc/results/p0_6/ as renders finish (runs/<label>/, diag/<label>/, throughput.csv,
tput_renders.csv); then p0_6.analyze compares every mode with the 200 ms baseline and with P0.5.
Order: every Servo mode, the baseline again (fixed200_end, machine drift), then Chromium.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import pathlib
import os
import time

from p0.bench import Csv
from p0.run import environment
from p0.server import Servers
from p0_5 import PAIRS_FILE
from p0_5.run import chromium_version

from p0 import run_work_dir, work_dir_note

from . import (BASELINE, BASELINE_END, CHROMIUM, DEFAULT_LABEL, MAX_RETRIES_ENV, MODES, RECYCLE_EVERY, RESULTS,
               analyze, log, max_retries_default, portable)
from .bench import TPUT_FIELDS, TPUT_RENDER_FIELDS, ModeBench

QUICK_PAIRS = {"b01-promo-overflow", "b10-tabs-wrap", "c01-button-color", "c09-tab-copy"}
DIAG_MODES = ("fixed200", "none")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="seq,diag,tput")
    ap.add_argument("--modes", default=",".join(MODES))
    ap.add_argument("--runs", type=int, default=5, help="pair runs in the one-process sequential phase")
    ap.add_argument("--parallel", default="1,4,8")
    ap.add_argument("--tput-reps", type=int, default=2, help="repetitions of the whole throughput phase")
    ap.add_argument("--quick", action="store_true", help="4 pairs, 2 runs, parallel 1,4")
    ap.add_argument("--recycle-every", type=int, default=RECYCLE_EVERY,
                    help=f"sequential phase: restart servo-render every N jobs for the `{DEFAULT_LABEL}` label "
                         "(0 = never); the other labels never recycle")
    ap.add_argument("--max-retries", type=int, default=max_retries_default(),
                    help="sequential phase: when servo-render dies mid-job, rerun that job on a fresh process up to "
                         f"N times (default ${MAX_RETRIES_ENV} or 1; 0 = record the crash, no retry)")
    ap.add_argument("--out", help="results dir (default poc/results/p0_6/; --quick: a new dir in the run's "
                                  "work dir under $RENDERSIFT_WORK_DIR, so a quick run never overwrites committed "
                                  "results)")
    args = ap.parse_args()
    if args.max_retries < 0:
        ap.error("--max-retries must be >= 0")
    work = run_work_dir(f"p0_6-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}")  # repo-tree check, nothing created yet

    manifest = json.loads(PAIRS_FILE.read_text())
    pairs, viewports = manifest["pairs"], manifest["viewports"]
    if args.quick:
        pairs = [p for p in pairs if p["id"] in QUICK_PAIRS]
        args.runs, args.parallel, args.tput_reps = 2, "1,4", 1
    modes = args.modes.split(",")
    if BASELINE not in modes:
        raise SystemExit(f"--modes must include the baseline {BASELINE}")
    phases = set(args.phases.split(","))
    parallel = [int(n) for n in args.parallel.split(",")]

    work.mkdir(parents=True, exist_ok=True)
    log(work_dir_note())
    log(f"crash retries per job: {args.max_retries}")
    out = pathlib.Path(args.out) if args.out else (work / "results" if args.quick else RESULTS)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("throughput.csv", "tput_renders.csv"):
        (out / stale).unlink(missing_ok=True)
    log(f"results -> {out}")
    started = time.perf_counter()
    seq_labels = [*modes, BASELINE_END, CHROMIUM]
    meta = {"work_dir": portable(work), "phases": sorted(phases), "quick": args.quick, "runs": args.runs,
            "modes": modes, "seq_labels": seq_labels,
            "recycle_every": {DEFAULT_LABEL: args.recycle_every} if DEFAULT_LABEL in modes else {},
            "max_retries": args.max_retries, "diag_labels": list(DIAG_MODES), "parallel": parallel, "tput_reps": args.tput_reps,
            "pairs": len(pairs), "viewports": viewports, "labels": {}}

    with Servers() as servers:
        if "seq" in phases:
            for label in seq_labels:
                bench = ModeBench(servers, work, out / "runs" / label, label,
                                  recycle_every=args.recycle_every if label == DEFAULT_LABEL else 0,
                                  max_retries=args.max_retries)
                items = list(bench.pair_work(pairs, viewports, args.runs))
                load_before = os.getloadavg()
                t = time.perf_counter()
                bench.run_seq(items)
                wall = time.perf_counter() - t
                # 1/5/15-min load averages around the label: the labels run one after another, so other work on
                # the machine during one label biases the comparison between labels.
                meta["labels"][label] = {"jobs": len(items), "wall_s": round(wall, 1), "peak_rss_bytes": bench.peak_rss,
                                         "engine_starts": bench.engine_starts,
                                         "crash_retries": bench.crash_retries,
                                         "loadavg_before": [round(x, 2) for x in load_before],
                                         "loadavg_after": [round(x, 2) for x in os.getloadavg()]}
                log(f"seq {label}: {len(items)} jobs in {wall:.0f}s, peak RSS {bench.peak_rss / 2**20:.0f} MiB, "
                    f"load avg 1/5/15 min after {meta['labels'][label]['loadavg_after']}, "
                    f"crash retries {bench.crash_retries}")
        if "diag" in phases:
            for label in DIAG_MODES:
                bench = ModeBench(servers, work / "diag", out / "diag" / label, label, diag_docs=True,
                                  max_retries=args.max_retries)
                t = time.perf_counter()
                bench.run_seq(list(bench.pair_work(pairs, viewports, 1)))
                log(f"diag {label}: {time.perf_counter() - t:.0f}s")
        if "tput" in phases:
            tput, renders = Csv(out / "throughput.csv", TPUT_FIELDS), Csv(out / "tput_renders.csv", TPUT_RENDER_FIELDS)
            for rep in range(args.tput_reps):
                for label in [*modes, CHROMIUM]:
                    bench = ModeBench(servers, work / "tput", work / "tput-rows" / label, label)
                    bench.rep = rep
                    items = list(bench.pair_work(pairs, viewports, 1))
                    for n in parallel:
                        t = time.perf_counter()
                        if label == CHROMIUM:
                            asyncio.run(bench.tput_chromium(items, n, tput, renders))
                        else:
                            bench.tput_servo(items, n, tput, renders)
                        log(f"tput rep {rep} {label} x{n}: {time.perf_counter() - t:.0f}s")

    meta["environment"] = environment(asyncio.run(chromium_version()))
    meta["bench_wall_s"] = round(time.perf_counter() - started, 1)
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    if "seq" in phases:  # a tput-only run (make p0_6-control) is analyzed with the main run
        analyze.main(out)
    log(f"total wall-clock {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    main()
