"""Crash check: many short-lived servo-render processes per --teardown mode.

python -m p0_6.crashes [--modes fixed200,none,signal] [--starts 150] [--jobs 3] [--out DIR]

Each start launches servo-render, runs its warmup job plus `--jobs - 1` pair jobs (the start of a
sequential run, where one SIGSEGV was seen once), and closes it. Writes crashes.csv (one row per
start) and prints crashes per mode. Output defaults to the run's work dir under $P0_CACHE.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
from collections import Counter

from p0.bench import Csv
from p0.server import Servers
from p0.servo import ServoEngine, ServoProcessError
from p0_5 import PAIRS_FILE
from p0_5.engines import servo_job

from . import WORK_ROOT, servo_args
from .bench import ModeBench

FIELDS = ["mode", "start", "jobs_ok", "status", "exit_code", "error"]
_ABS_PATH = re.compile(r"(?:/[^/\s:'\"]+)+/")


def clean_error(text: str) -> str:
    """Error text safe to commit: panic messages carry absolute source paths; keep only the file name."""
    return _ABS_PATH.sub("", str(text))[:200].strip()


def one_start(bench: ModeBench, mode: str, items: list[tuple], start: int, jobs: int) -> dict:
    row = {"mode": mode, "start": start, "jobs_ok": 0, "status": "ok", "exit_code": "", "error": ""}
    try:
        eng = ServoEngine(servo_args(mode))
    except ServoProcessError as e:
        return {**row, "status": "startup_crash", "error": clean_error(e)}
    try:
        bench._warmup_servo(eng, items[start % len(items)])
        row["jobs_ok"] += 1
        for k in range(1, jobs):
            item = items[(start + k) % len(items)]
            phase, m, case_id, _page, _variant, url, w, h, run, stab, probe = item
            res = eng.render(servo_job(bench.job("servo", phase, m, case_id, url, w, h, start, stab, probe)))
            if res.get("status") != "ok":
                return {**row, "status": f"job_{res.get('status')}", "error": clean_error(res.get("error"))}
            row["jobs_ok"] += 1
    except ServoProcessError as e:
        eng.kill()
        return {**row, "status": "crash", "exit_code": eng.proc.returncode, "error": clean_error(e)}
    eng.close()
    code = eng.proc.returncode
    return {**row, "exit_code": code, "status": "ok" if code == 0 else "exit_nonzero"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", default="fixed200,none,signal")
    ap.add_argument("--starts", type=int, default=150)
    ap.add_argument("--jobs", type=int, default=3, help="jobs per process, warmup included")
    ap.add_argument("--out")
    args = ap.parse_args()

    work = WORK_ROOT / f"p0_6-crashes-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out = pathlib.Path(args.out) if args.out else work
    out.mkdir(parents=True, exist_ok=True)
    pairs = json.loads(PAIRS_FILE.read_text())
    rows = Csv(out / "crashes.csv", FIELDS)
    tally: Counter = Counter()
    with Servers() as servers:
        for mode in args.modes.split(","):
            bench = ModeBench(servers, work, work / "rows" / mode, mode)
            items = list(bench.pair_work(pairs["pairs"], pairs["viewports"], 1))
            # Interleave would hide a mode-specific pattern; run each mode's starts back to back.
            for start in range(args.starts):
                row = one_start(bench, mode, items, start, args.jobs)
                rows.add(row)
                tally[(mode, row["status"])] += 1
            print(f"[p0_6.crashes] {mode}: " + ", ".join(f"{s} {n}" for (m, s), n in sorted(tally.items())
                                                         if m == mode), flush=True)
    print(f"[p0_6.crashes] rows in {out / 'crashes.csv'}", flush=True)


if __name__ == "__main__":
    main()
