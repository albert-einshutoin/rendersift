"""Crash check: many short-lived servo-render processes per --teardown mode.

python -m p0_6.crashes [--modes fixed200,none,signal] [--starts 150] [--jobs 3] [--out DIR]

Each start launches servo-render, runs its warmup job plus `--jobs - 1` pair jobs (the start of a
sequential run, where one SIGSEGV was seen once), and closes it. Writes crashes.csv (one row per
start) and prints crashes per mode. Output defaults to the run's work dir under $RENDERSIFT_WORK_DIR.

`status` is the process outcome only (ok, startup_crash, crash, exit_nonzero): the crash metric. A job
servo-render answered with another status than ok (e.g. load_failed) does not end the start; it is left out
of `jobs_ok` and shown in `job_statuses` (every answered job's status, warmup first).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
from collections import Counter

from p0.bench import Csv
from p0.server import Servers
from p0.servo import ServoEngine, ServoProcessError
from p0_5 import PAIRS_FILE
from p0_5.engines import servo_job

from p0 import run_work_dir

from . import servo_args
from .bench import ModeBench, clean_error

FIELDS = ["mode", "start", "jobs_ok", "status", "exit_code", "error", "job_statuses"]


def one_start(bench: ModeBench, mode: str, items: list[tuple], start: int, jobs: int) -> dict:
    row = {"mode": mode, "start": start, "jobs_ok": 0, "status": "ok", "exit_code": "", "error": "",
           "job_statuses": ""}
    try:
        eng = ServoEngine(servo_args(mode))
    except ServoProcessError as e:
        return {**row, "status": "startup_crash", "error": clean_error(e)}
    statuses: list[str] = []
    errors: list[str] = []

    def answered(res: dict) -> None:
        statuses.append(str(res.get("status")))
        if res.get("status") != "ok" and not errors:
            errors.append(clean_error(res.get("error") or ""))

    def summary() -> dict:
        return {**row, "jobs_ok": statuses.count("ok"), "job_statuses": " ".join(statuses),
                "error": errors[0] if errors else ""}

    try:
        answered(bench._warmup_servo(eng, items[start % len(items)]))
        for k in range(1, jobs):
            item = items[(start + k) % len(items)]
            phase, m, case_id, _page, _variant, url, w, h, run, stab, probe = item
            answered(eng.render(servo_job(bench.job("servo", phase, m, case_id, url, w, h, start, stab, probe))))
    except ServoProcessError as e:
        eng.kill()
        return {**summary(), "status": "crash", "exit_code": eng.proc.returncode, "error": clean_error(e)}
    eng.close()
    code = eng.proc.returncode
    return {**summary(), "exit_code": code, "status": "ok" if code == 0 else "exit_nonzero"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", default="fixed200,none,signal")
    ap.add_argument("--starts", type=int, default=150)
    ap.add_argument("--jobs", type=int, default=3, help="jobs per process, warmup included")
    ap.add_argument("--out")
    args = ap.parse_args()
    work = run_work_dir(f"p0_6-crashes-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}")  # repo-tree check first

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
            not_ok: Counter = Counter()
            for start in range(args.starts):
                row = one_start(bench, mode, items, start, args.jobs)
                rows.add(row)
                tally[(mode, row["status"])] += 1
                not_ok.update(s for s in row["job_statuses"].split() if s != "ok")
            print(f"[p0_6.crashes] {mode}: " + ", ".join(f"{s} {n}" for (m, s), n in sorted(tally.items())
                                                         if m == mode)
                  + "; jobs not ok: " + (", ".join(f"{s} {n}" for s, n in sorted(not_ok.items())) or "none"),
                  flush=True)
    print(f"[p0_6.crashes] rows in {out / 'crashes.csv'}", flush=True)


if __name__ == "__main__":
    main()
