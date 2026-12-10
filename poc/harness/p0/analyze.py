"""Turn runs.csv + throughput.csv into cases.csv, summary.json and summary.md."""
from __future__ import annotations

import csv
import json
import os
import pathlib
import statistics
from collections import defaultdict

from . import WORK_ROOT, assets, recorded_work_dir
from .metrics import compare, file_sha, is_blank, load_rgb, pixel_sha
from .summary import summarize, sync_doc, to_markdown

DIFF_LIMIT = 0.02
ENGINES = ("servo", "chromium")
CASE_FIELDS = ["case", "page", "category", "viewport"] + [
    f"{e}_{k}" for e in ENGINES for k in (
        "outcome", "error", "cold_failed_runs", "js_errors", "console_errors", "warm_ok_runs", "deterministic", "det_max_diff", "distinct_outputs", "distinct_after_first",
        "ready_wrong_runs", "marker_missing_runs", "warm_native_ms", "warm_settled_ms", "cold_ms", "cold_rss_mb",
        "warm_rss_mb")
] + ["diff_ratio", "diff_ratio_1px", "exact_ratio", "ssim", "diff_le_2pct", "asset"]


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def num(v):
    return float(v) if v not in ("", None) else None


def run_dir(out: pathlib.Path) -> pathlib.Path:
    """Where this result set's PNGs live: $P0_RUN_DIR; else the work_dir label recorded in environment.json
    ($RENDERSIFT_WORK_DIR/... or, for results from before P0.7, $P0_CACHE/...); else, when no label is recorded
    or it cannot be resolved (a run written with P0_WORK_DIR elsewhere), WORK_ROOT/<run_id>."""
    if "P0_RUN_DIR" in os.environ:
        return pathlib.Path(os.environ["P0_RUN_DIR"])
    env = json.loads((out / "environment.json").read_text())
    if env.get("work_dir"):
        return recorded_work_dir(env["work_dir"], env["run_id"])
    return WORK_ROOT / env["run_id"]


def load(out: pathlib.Path, work: pathlib.Path):
    with (out / "runs.csv").open() as f:
        rows = list(csv.DictReader(f))
    for r in rows:  # runs.csv stores PNG paths relative to the run dir
        for k in ("png_native", "png_settled"):
            if r[k]:
                r[k] = str(work / r[k])
    tput = []
    if (out / "throughput.csv").exists():
        with (out / "throughput.csv").open() as f:
            tput = list(csv.DictReader(f))
    return rows, tput


def engine_case(rows: list[dict], n_warm: int) -> dict:
    """Aggregate one engine's rows for one case. n_warm is the number of warm runs the run asked for."""
    warm = sorted((r for r in rows if r["phase"] == "warm"), key=lambda r: int(r["run"]))
    cold = [r for r in rows if r["phase"] == "cold"]
    ok = [r for r in warm if r["status"] == "ok"]
    res = {"warm": warm, "ok": ok, "first": warm[0] if warm else None}
    hashes, max_diff, wrong, missing = set(), 0.0, 0, 0
    base = load_rgb(ok[0]["png_settled"]) if ok else None
    for r in ok:
        img = load_rgb(r["png_settled"])
        hashes.add(pixel_sha(img))
        if pixel_sha(img) != pixel_sha(base):
            max_diff = max(max_diff, compare(base, img)["diff_ratio"])
        native = load_rgb(r["png_native"])
        if r["marker_seen"] != "True":
            missing += 1
            wrong += 1
        elif compare(native, img)["diff_ratio"] > 0:
            wrong += 1
    res.update(
        image=base, distinct=len(hashes), det_max_diff=max_diff,
        # Separates a first-load-in-this-engine effect (cache warm-up) from ongoing nondeterminism.
        distinct_after_first=len({pixel_sha(load_rgb(r["png_settled"])) for r in ok[1:]}),
        # Deterministic = all n_warm warm runs completed AND their settled PNGs have one pixel hash AND one
        # file hash. A case with any failed or missing warm run is not deterministic.
        deterministic=n_warm > 0 and len(warm) == n_warm and len(ok) == n_warm and len(hashes) == 1
        and len({file_sha(r["png_settled"]) for r in ok}) == 1,
        ready_wrong=wrong, marker_missing=missing,
        cold_failed=f"{sum(r['status'] != 'ok' for r in cold)}/{len(cold)}",
        warm_native=med([num(r["t_native_ms"]) for r in ok]), warm_settled=med([num(r["t_settled_ms"]) for r in ok]),
        warm_rss=med([num(r["peak_rss_bytes"]) for r in ok]),
        cold_ms=med([num(r["t_cold_ms"]) for r in cold if r["status"] == "ok"]),
        cold_rss=med([num(r["peak_rss_bytes"]) for r in cold if r["status"] == "ok"]),
        js_errors=sorted({e for r in warm for e in json.loads(r["js_errors"] or "[]")}),
        console_errors=sorted({e for r in warm for e in json.loads(r.get("console_errors") or "[]")}),
    )
    return res


def outcome(res: dict, other_blank: bool) -> tuple[str, str]:
    first = res["first"]
    if first is None:
        return "not_run", ""
    if first["status"] != "ok":
        return first["status"], first["error"]
    if is_blank(res["image"]) and not other_blank:
        return "blank", "≥99.5% of pixels are one colour while the other engine rendered content"
    if res["js_errors"]:
        return "js_error", "; ".join(res["js_errors"])[:300]
    return "success", ""


def mb(v):
    return round(v / 2**20, 1) if v else None


def build_cases(rows: list[dict], assets_dir: pathlib.Path, n_warm: int) -> list[dict]:
    by_case = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by_case[r["case"]][r["engine"]].append(r)
    cases = []
    for case, per_engine in by_case.items():
        any_row = next(iter(per_engine.values()))[0]
        agg = {e: engine_case(per_engine.get(e, []), n_warm) for e in ENGINES}
        blank = {e: agg[e]["image"] is not None and is_blank(agg[e]["image"]) for e in ENGINES}
        row = {"case": case, "page": any_row["page"], "category": any_row["category"], "viewport": any_row["viewport"]}
        for e in ENGINES:
            a, other = agg[e], "chromium" if e == "servo" else "servo"
            oc, err = outcome(a, blank[other])
            row.update({
                f"{e}_outcome": oc, f"{e}_error": err, f"{e}_cold_failed_runs": a["cold_failed"], f"{e}_js_errors": " | ".join(a["js_errors"])[:300],
                f"{e}_console_errors": " | ".join(a["console_errors"])[:300],
                f"{e}_warm_ok_runs": f"{len(a['ok'])}/{len(a['warm'])}", f"{e}_deterministic": a["deterministic"],
                f"{e}_det_max_diff": round(a["det_max_diff"], 5), f"{e}_distinct_outputs": a["distinct"],
                f"{e}_distinct_after_first": a["distinct_after_first"],
                f"{e}_ready_wrong_runs": a["ready_wrong"], f"{e}_marker_missing_runs": a["marker_missing"],
                f"{e}_warm_native_ms": a["warm_native"], f"{e}_warm_settled_ms": a["warm_settled"],
                f"{e}_cold_ms": a["cold_ms"], f"{e}_cold_rss_mb": mb(a["cold_rss"]), f"{e}_warm_rss_mb": mb(a["warm_rss"]),
            })
        row.update(diff_ratio=None, diff_ratio_1px=None, exact_ratio=None, ssim=None, diff_le_2pct=False, asset="")
        s_img, c_img = agg["servo"]["image"], agg["chromium"]["image"]
        if s_img is not None and c_img is not None:
            cmp = compare(s_img, c_img, shift_tolerant=True)
            row.update(diff_ratio=round(cmp["diff_ratio"], 5), diff_ratio_1px=round(cmp["diff_ratio_1px"], 5),
                       exact_ratio=round(cmp["exact_ratio"], 5),
                       ssim=round(cmp["ssim"], 4), diff_le_2pct=cmp["diff_ratio"] <= DIFF_LIMIT)
            row["asset"] = assets.side_by_side(assets_dir, case, s_img, c_img, cmp["mask"])
        cases.append(row)
    return sorted(cases, key=lambda c: (c["page"], c["viewport"]))


def main(out: pathlib.Path, work: pathlib.Path | None, assets_dir: pathlib.Path, doc: pathlib.Path | None = None):
    """doc: a markdown report whose <!-- p0:NAME --> blocks are regenerated from this result set."""
    rows, tput = load(out, work or run_dir(out))
    env_file = out / "environment.json"
    env = json.loads(env_file.read_text()) if env_file.exists() else {}
    ann_file = out / "annotations.json"
    annotations = json.loads(ann_file.read_text()) if ann_file.exists() else {}
    for stale in assets_dir.glob("*.jpg"):  # never mix images from an earlier run
        stale.unlink()
    n_warm = int(env.get("warm_runs") or 0)
    cases = build_cases(rows, assets_dir, n_warm)
    with (out / "cases.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, CASE_FIELDS)
        w.writeheader()
        w.writerows(cases)
    summary = summarize(cases, rows, tput, med(env.get("playwright_driver_start_ms") or []),
                        n_warm=n_warm, cold_runs=int(env.get("cold_runs") or 0), annotations=annotations,
                        superseded={f.stem: list(csv.DictReader(f.read_text().splitlines())) for f in (out / "superseded").glob("*.csv")})
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    (out / "summary.md").write_text(to_markdown(summary, cases))
    if doc is not None:
        sync_doc(doc, summary)


if __name__ == "__main__":
    import argparse

    from . import REPO
    ap = argparse.ArgumentParser(description="Re-analyze a result set (PNGs from $P0_RUN_DIR or $RENDERSIFT_WORK_DIR/runs/<run_id>).")
    ap.add_argument("--out", default=str(REPO / "poc/results"))
    ap.add_argument("--assets", default=str(REPO / "docs/p0-assets"))
    ap.add_argument("--doc", default=str(REPO / "docs/p0-feasibility.md"), help="'' to skip the doc sync")
    a = ap.parse_args()
    main(pathlib.Path(a.out), None, pathlib.Path(a.assets), pathlib.Path(a.doc) if a.doc else None)
