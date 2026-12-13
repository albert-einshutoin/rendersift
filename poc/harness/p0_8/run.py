"""Entry point: python -m p0_8.run [--levels 1,4,8] [--reps 3] [--tag NAME] [--no-load-retry] [--out DIR]

For every rep and level, the P0.5 pairs (120 renders) go through N servo-render processes (default arguments,
one warm-up render each) pulling from one queue, like p0_6's throughput phase. Every render is compared with the
sequential reference (p0_6 default_recycle, `default` label): missing = a (type, selector) every sequential run
found, absent here; added = one no sequential run found. Any render the detector probed is compared, `load_failed`
included. A `load_failed` render is rendered again (p0.servo.render_until_loaded) unless --no-load-retry.
Rows: renders.csv and levels.csv under --out.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import queue
import re
import subprocess
import threading
import time

from p0 import portable, run_work_dir, work_dir_note
from p0.bench import Csv, is_servo, sampler
from p0.servo import SERVO_BIN, ServoEngine, ServoProcessError, LOAD_FAILED, THIRD_PARTY_WARNINGS, check_disk, render_until_loaded
from p0.server import Servers
from p0_5 import PAIRS_FILE
from p0_5.analyze import keyset, read_csv
from p0_5.engines import servo_job
from p0_6.analyze import label_run, seq_keys
from p0_6.bench import ModeBench, clean_error
from p0_6 import servo_args

from . import P0_6_DEFAULT, REF_LABEL, RESULTS, log

RENDER_FIELDS = ["tag", "rep", "parallel", "case", "status", "error", "load_retries", "net_errors_retried",
                 "net_error_count", "net_error_retried_sample", "marker_seen", "load_complete",
                 "t_load_ms", "t_marker_ms", "t_settled_ms", "t_total_ms", "elements", "n_missing", "n_added",
                 "missing", "added", "page_errors", "console_errors", "png",
                 "third_party_retries", "third_party_load_warnings"]
LEVEL_FIELDS = ["tag", "rep", "parallel", "renders", "not_ok", "load_failed", "load_retries", "marker_missed",
                "renders_differ", "missing_keys", "added_keys", "wall_s", "pages_per_min", "peak_rss_bytes",
                "listen_overflow", "third_party_warned"]
_OVERFLOW = re.compile(r"(\d+) listen queue overflow")


def listen_overflows() -> int | None:
    """Kernel counter (macOS): connections dropped because a listen queue was full."""
    try:
        out = subprocess.run(["netstat", "-s", "-p", "tcp"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = _OVERFLOW.search(out)
    return int(m.group(1)) if m else None


def reference() -> dict[str, set]:
    meta = json.loads((P0_6_DEFAULT / "run_meta.json").read_text())
    ref = seq_keys(label_run(P0_6_DEFAULT, meta, REF_LABEL), "servo")
    if len(ref) != 120:
        raise SystemExit(f"sequential reference has {len(ref)} renders, expected 120 ({portable(P0_6_DEFAULT)})")
    return ref


def compare(keys: frozenset, seq: set) -> tuple[set, set]:
    return frozenset.intersection(*seq) - keys, keys - frozenset.union(*seq)


class LevelFailed(RuntimeError):
    """A worker stopped before the queue was empty (e.g. a replacement servo-render failed to start)."""


class Level:
    """One (rep, parallel) pass: N engines, one queue, one row per render."""

    def __init__(self, bench: ModeBench, tag: str, rep: int, n: int, ref: dict, rows: Csv, load_retry: bool = True):
        self.bench, self.tag, self.rep, self.n, self.ref, self.rows = bench, tag, rep, n, ref, rows
        self.load_retry = load_retry
        self.lock = threading.Lock()
        # A worker's exception does not leave its thread (Thread.join() does not re-raise it), so the first one is
        # kept here, the other workers stop pulling, and run() raises it: a level never ends short and "complete".
        self.failure: BaseException | None = None
        self.abort = threading.Event()
        self.stats = {"renders": 0, "not_ok": 0, "load_failed": 0, "load_retries": 0, "marker_missed": 0,
                      "renders_differ": 0, "missing_keys": 0, "added_keys": 0, "third_party_warned": 0}

    def run(self, items: list[tuple]) -> dict:
        engines = [ServoEngine(servo_args(REF_LABEL)) for _ in range(self.n)]
        for eng in engines:
            self.bench._warmup_servo(eng, items[0])
        todo: queue.Queue = queue.Queue()
        for item in items:
            todo.put(item)
        before = listen_overflows()
        with sampler(is_servo) as s:
            t0 = time.perf_counter()
            threads = [threading.Thread(target=self._worker, args=(e, todo)) for e in engines]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            wall = time.perf_counter() - t0
        if self.failure is not None:
            e = self.failure
            raise LevelFailed(f"rep {self.rep} x{self.n}: aborted after {self.stats['renders']}/{len(items)} renders "
                              f"recorded: {type(e).__name__}: {e}") from e
        after = listen_overflows()
        return {**self.stats, "tag": self.tag, "rep": self.rep, "parallel": self.n, "wall_s": f"{wall:.2f}",
                "pages_per_min": f"{self.stats['renders'] / wall * 60:.1f}", "peak_rss_bytes": s.peak,
                "listen_overflow": "" if before is None or after is None else after - before}

    def _worker(self, eng: ServoEngine | None, todo: queue.Queue) -> None:
        # BaseException: DiskSpaceError (from ServoEngine's disk check) is a SystemExit.
        try:
            while not self.abort.is_set():
                try:
                    item = todo.get_nowait()
                except queue.Empty:
                    break
                if eng is None:  # replaced only when there is a next job, never after the last one
                    eng = ServoEngine(servo_args(REF_LABEL))
                job = self.bench._tput_job("servo", item, self.n)
                t0 = time.perf_counter()
                try:
                    res = (render_until_loaded(eng, servo_job(job)) if self.load_retry
                           else eng.render(servo_job(job)))
                except ServoProcessError as e:
                    res = {"status": "crash", "error": clean_error(e)}
                    eng.kill()
                    eng = None
                res["t_total_ms"] = (time.perf_counter() - t0) * 1000
                self._record(item, job, res)
        except BaseException as e:
            with self.lock:
                self.failure = self.failure or e
            self.abort.set()
        finally:
            if eng is not None:
                eng.close()

    def _record(self, item, job, res) -> None:
        case = item[2]
        ok = res.get("status") == "ok" and res.get("probe_result")
        # Compared whenever the page was probed, `load_failed` included, so a run with --no-load-retry shows whether
        # the renders that lost a load are the ones whose findings drift.
        probed = bool(res.get("probe_result"))
        png = pathlib.Path(job["out_settled"])
        row = {"tag": self.tag, "rep": self.rep, "parallel": self.n, "case": case, "status": res.get("status"),
               "error": clean_error(res.get("error") or ""), "load_retries": res.get("load_retries", ""),
               "net_errors_retried": res.get("net_errors_retried", ""),
               "net_error_count": res.get("net_error_count", ""),
               "net_error_retried_sample": clean_error(res.get("net_error_retried_sample") or "")[:200],
               "marker_seen": res.get("marker_seen"), "load_complete": res.get("load_complete"),
               **{k: _f(res.get(k)) for k in ("t_load_ms", "t_marker_ms", "t_settled_ms", "t_total_ms")},
               "page_errors": json.dumps(res.get("page_errors") or [], ensure_ascii=False)[:500],
               "console_errors": json.dumps(res.get("console_errors") or [], ensure_ascii=False)[:500],
               "png": png.relative_to(self.bench.work).as_posix() if probed else "",
               "third_party_retries": res.get("third_party_retries", ""),
               "third_party_load_warnings": " | ".join(res.get(THIRD_PARTY_WARNINGS) or [])[:500]}
        missing, added = set(), set()
        if probed:
            png.with_suffix(".json").write_text(res["probe_result"])
            det = json.loads(res["probe_result"])
            missing, added = compare(frozenset(keyset(det["findings"])), self.ref[case])
            row["elements"] = det["meta"].get("elements")
        row.update(n_missing=len(missing), n_added=len(added),
                   missing=" | ".join(sorted(f"{t}:{s}" for t, s in missing)),
                   added=" | ".join(sorted(f"{t}:{s}" for t, s in added)))
        with self.lock:
            st = self.stats
            st["renders"] += 1
            st["not_ok"] += not ok
            st["load_failed"] += res.get("status") == LOAD_FAILED
            st["load_retries"] += res.get("load_retries") or 0
            st["third_party_warned"] += bool(res.get(THIRD_PARTY_WARNINGS))
            st["marker_missed"] += not res.get("marker_seen")
            st["renders_differ"] += bool(missing or added)
            st["missing_keys"] += len(missing)
            st["added_keys"] += len(added)
            self.rows.add(row)


def _f(v):
    return f"{v:.1f}" if isinstance(v, (int, float)) else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default="1,4,8")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--tag", default="run", help="label for the rows (e.g. before / after)")
    ap.add_argument("--no-load-retry", action="store_true",
                    help="render each job once (the pre-P0.8 behavior, for the before measurement)")
    ap.add_argument("--out", help=f"results dir (default {portable(RESULTS)}/<tag>)")
    args = ap.parse_args()
    levels = [int(n) for n in args.levels.split(",")]
    work = run_work_dir(f"p0_8-{args.tag}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}")
    out = pathlib.Path(args.out) if args.out else RESULTS / args.tag
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("renders.csv", "levels.csv"):
        (out / stale).unlink(missing_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    log(work_dir_note())
    log(f"servo-render {SERVO_BIN.name}, results -> {out}")
    ref = reference()
    rows, lv = Csv(out / "renders.csv", RENDER_FIELDS), Csv(out / "levels.csv", LEVEL_FIELDS)
    manifest = json.loads(PAIRS_FILE.read_text())
    started = time.perf_counter()
    with Servers() as servers:
        bench = ModeBench(servers, work / "tput", work / "rows", REF_LABEL)
        items = list(bench.pair_work(manifest["pairs"], manifest["viewports"], 1))
        for rep in range(args.reps):
            for n in levels:
                check_disk(work)
                bench.rep = rep
                try:
                    r = Level(bench, args.tag, rep, n, ref, rows, not args.no_load_retry).run(items)
                except LevelFailed as e:
                    raise SystemExit(f"p0_8: {e}; levels.csv has no row for this level, run_meta.json not written") from e
                lv.add(r)
                log(f"rep {rep} x{n}: {r['wall_s']}s, {r['pages_per_min']}/min, not ok {r['not_ok']}, "
                    f"load failed {r['load_failed']} (retries {r['load_retries']}), third-party warned {r['third_party_warned']}, "
                    f"marker missed {r['marker_missed']}, differ {r['renders_differ']} "
                    f"(missing {r['missing_keys']}, added {r['added_keys']}), listen overflow {r['listen_overflow']}")
    meta = {"tag": args.tag, "work_dir": portable(work), "levels": levels, "reps": args.reps,
            "servo_bin": SERVO_BIN.name, "load_retry": not args.no_load_retry, "reference": portable(P0_6_DEFAULT),
            "loadavg_after": os.getloadavg(),
            "wall_s": round(time.perf_counter() - started, 1)}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    main()
