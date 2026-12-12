"""P0.5 near-miss clean set: false positives on harmless changes just under each detector threshold.

python -m p0_5.near_miss [--runs 5] [--out poc/results/p0_5/near_miss]

Same render contract, detector and false-positive rule as the P0.5 clean pairs (p0_5.analyze):
a case is a false positive if ANY run has an `after` finding whose (type, selector) key is absent
from `before` (same engine, same run). The pairs live in fixtures/p0_5/near_miss.json, apart from
pairs.json, so the published P0.5 numbers are unchanged. Writes renders.csv, checks.csv (timing),
near_miss.csv (one row per engine x case) and run_meta.json to --out.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import json
import pathlib
import time
from collections.abc import Callable

from p0 import run_work_dir
from p0.chromium import ChromiumSession
from p0.run import environment
from p0.server import Servers

from . import FIXTURES, PAIRS_FILE, RESULTS, portable
from .analyze import ENGINES, new_findings
from .bench import Bench

NEAR_MISS_FILE = FIXTURES / "p0_5" / "near_miss.json"
OUT = RESULTS / "near_miss"
ROW_FIELDS = ["engine", "case", "pair", "detector", "runs", "runs_ok", "runs_with_new", "false_positive", "new_keys"]

Detector = Callable[[str, str, str, int], "list[dict] | None"]  # (engine, case, variant, run) -> findings


def load_manifest(path: pathlib.Path = NEAR_MISS_FILE) -> tuple[list[dict], list[list[int]]]:
    """Pairs + viewports, checked: clean pairs only, unique ids that do not reuse a pairs.json id, files present."""
    manifest = json.loads(path.read_text())
    pairs, viewports = manifest["pairs"], manifest["viewports"]
    published = {p["id"] for p in json.loads(PAIRS_FILE.read_text())["pairs"]}
    ids = [p["id"] for p in pairs]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path.name}: duplicate pair ids")
    for p in pairs:
        if p["kind"] != "clean" or p.get("target") is not None:
            raise ValueError(f"{p['id']}: near-miss pairs must be clean with no target")
        if p["id"] in published:
            raise ValueError(f"{p['id']}: id already used in {PAIRS_FILE.name}")
        if not p.get("detector") or not p.get("threshold"):
            raise ValueError(f"{p['id']}: needs the detector and threshold it sits under")
        if p["framework"] == "static" and not (FIXTURES / p["path"].lstrip("/")).is_file():
            raise ValueError(f"{p['id']}: missing fixture {p['path']}")
    return pairs, viewports


def summarize(pairs: list[dict], viewports: list[list[int]], runs: int, detector: Detector) -> list[dict]:
    """One row per engine x case. A run whose before or after render failed counts as not ok, not as clean."""
    rows = []
    for engine in ENGINES:
        for pair in pairs:
            for w, h in viewports:
                case = f"{pair['id']}@{w}x{h}"
                ok, with_new, keys = 0, 0, set()
                for run in range(runs):
                    before, after = (detector(engine, case, v, run) for v in ("before", "after"))
                    if before is None or after is None:
                        continue
                    ok += 1
                    new = new_findings(before, after)
                    with_new += bool(new)
                    keys |= {f"{f['type']} {f['selector']}" for f in new}
                rows.append({"engine": engine, "case": case, "pair": pair["id"], "detector": pair["detector"],
                             "runs": runs, "runs_ok": ok, "runs_with_new": with_new,
                             "false_positive": with_new > 0, "new_keys": "; ".join(sorted(keys))})
    return rows


def headline(rows: list[dict]) -> str:
    lines = []
    for engine in ENGINES:
        mine = [r for r in rows if r["engine"] == engine]
        fp = [r["case"] for r in mine if r["false_positive"]]
        short = sum(r["runs_ok"] < r["runs"] for r in mine)
        lines.append(f"{engine}: false positives {len(fp)}/{len(mine)}"
                     + (f" ({', '.join(fp)})" if fp else "") + (f"; {short} cases with failed runs" if short else ""))
    return "\n".join(lines)


def work_detector(bench: Bench) -> Detector:
    """Reads the detector JSON that Bench.record wrote next to each ok render."""
    ok = {(r["engine"], r["case"], int(r["run"])) for r in _read(bench.renders.path) if r["status"] == "ok"}

    def get(engine: str, case: str, variant: str, run: int) -> list[dict] | None:
        if (engine, f"{case}/{variant}", run) not in ok:
            return None
        path = bench.work / engine / "pairs" / "full" / case / variant / f"{run}.json"
        return json.loads(path.read_text())["findings"]
    return get


def _read(path: pathlib.Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    work = run_work_dir(f"p0_5-near-miss-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}")
    pairs, viewports = load_manifest()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("renders.csv", "checks.csv", "near_miss.csv"):
        (out / stale).unlink(missing_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    with Servers() as servers:
        bench = Bench(servers, work, out)
        items = list(bench.pair_work(pairs, viewports, args.runs))
        print(f"[near-miss] {len(items)} renders per engine; work dir {portable(work)}", flush=True)
        bench.run_both(items)
    rows = summarize(pairs, viewports, args.runs, work_detector(bench))
    with (out / "near_miss.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, ROW_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    meta = {"environment": environment(asyncio.run(_chromium_version())), "work_dir": portable(work),
            "runs": args.runs, "pairs": len(pairs), "renders_per_engine": len(items),
            "bench_wall_s": round(time.perf_counter() - started, 1)}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(headline(rows), flush=True)


async def _chromium_version() -> str:
    async with ChromiumSession() as s:
        return await s.version()


if __name__ == "__main__":
    main()
