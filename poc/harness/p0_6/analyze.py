"""P0.6 analysis: each teardown mode vs the 200 ms baseline and vs the committed P0.5 results.

python -m p0_6.analyze [--out poc/results/p0_6]
Per sequential label it builds a scratch p0_5 result set (that label's Servo rows + the Chromium
rows) under the run's work dir and reuses the P0.5 rules unchanged (p0_5.analyze.case_rows,
p0_5.report.timing). Writes variants.csv, case_diff.csv, finding_diff.csv, determinism.csv,
rss.csv, summary.json and summary.md next to the raw rows.

"Safe" (all must hold, decided before the run):
  every render ok (no crash/timeout/error), in the sequential and the throughput phases
  per-case verdicts identical to P0.5 (hit, element, strict, fp, localized, hit_runs, new types/count)
  new-finding rows identical to P0.5 findings.csv (type, selector, hit, rect, detail; every run)
  deterministic within tolerance on all 120 renders: max channel drift <= 7/255 across runs AND
    one findings hash per render
  throughput renders give the same findings hash as the sequential runs
RSS and timing are reported next to the verdict, not folded into it.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import pathlib
import statistics
from collections import Counter, defaultdict

import numpy as np

from p0.metrics import load_rgb
from p0_5.analyze import Run, case_rows, keyset, read_csv, resolve_work, write_csv
from p0_5.report import _q, time_to_findings, timing

from . import BASELINE, BASELINE_END, CHROMIUM, CONTROL, DRIFT_TOLERANCE, P0_5_RESULTS, RESULTS

VERDICT_FIELDS = ("runs_ok", "hit_runs", "hit", "hit_element", "hit_strict", "new_findings_max", "new_types", "fp",
                  "localized")
FINDING_KEY = ("case", "run", "type", "selector", "hit", "rect", "detail")
RSS_AT = (1, 50, 200, 400)
RSS_FIT_FROM = 50  # jobs before this are warm-up growth (caches filling), not a leak
MIB = 2**20


def engine_of(label: str) -> str:
    return CHROMIUM if label == CHROMIUM else "servo"


def label_run(out: pathlib.Path, meta: dict, label: str) -> Run:
    """A p0_5 Run over this label's rows plus the Chromium rows (p0_5's rules expect both engines)."""
    d = resolve_work(meta["work_dir"]) / "analysis" / label
    d.mkdir(parents=True, exist_ok=True)
    sources = [label] if label == CHROMIUM else [label, CHROMIUM]
    if CHROMIUM not in meta["seq_labels"]:
        sources = [label]
    for name in ("renders.csv", "checks.csv"):
        write_csv(d / name, [r for s in sources for r in read_csv(out / "runs" / s / name)])
    (d / "run_meta.json").write_text(json.dumps({"work_dir": meta["work_dir"]}) + "\n")
    return Run(d)


TPUT_DIFF_HEADER = ("source", "label", "rep", "parallel", "case", "n_missed", "n_extra", "missed", "extra",
                    "elements", "seq_elements")


def rows_csv(rows: list[dict], empty_header: tuple[str, ...] = ("label",)) -> str:
    """CSV text for rows whose keys differ (baseline rows lack the vs-baseline columns).

    No rows still gives a header, so "no differences" is a file with no data rows, not a missing file.
    report_sync calls this too, to check the CSVs that summary.json repeats.
    """
    fields = list(dict.fromkeys(k for r in rows for k in r)) or list(empty_header)
    f = io.StringIO(newline="")
    w = csv.DictWriter(f, fields, restval="")
    w.writeheader()
    w.writerows(rows)
    return f.getvalue()


def write_rows(path: pathlib.Path, rows: list[dict], empty_header: tuple[str, ...] = ("label",)) -> None:
    path.write_text(rows_csv(rows, empty_header), newline="")


def variant_rows(variants: list[dict]) -> list[dict]:
    """variants.csv rows: summary.json's variants with dict cells stored as JSON."""
    return [{k: (json.dumps(v) if isinstance(v, dict) else v) for k, v in s.items()} for s in variants]


def as_str(row: dict, keys) -> tuple[str, ...]:
    return tuple(str(row[k]) for k in keys)


# ---- findings ------------------------------------------------------------------------------------
def verdicts(cases: list[dict], engine: str) -> dict:
    rows = [c for c in cases if c["engine"] == engine]
    bug, clean = [c for c in rows if c["kind"] == "bug"], [c for c in rows if c["kind"] == "clean"]
    return {"bug_cases": len(bug), "clean_cases": len(clean),
            "recall_lenient": sum(c["hit"] for c in bug), "recall_element": sum(c["hit_element"] for c in bug),
            "recall_strict": sum(c["hit_strict"] for c in bug), "fp": sum(c["fp"] for c in clean),
            "localized": sum(c["localized"] is True for c in bug)}


def case_diff(label: str, cases: list[dict], ref: list[dict], ref_name: str, engine: str) -> list[dict]:
    ref_by = {r["case"]: r for r in ref if r["engine"] == engine}
    out = []
    for c in (c for c in cases if c["engine"] == engine):
        r = ref_by.get(c["case"])
        changed = [k for k in VERDICT_FIELDS if r is None or str(c[k]) != str(r[k])]
        if changed:
            out.append({"label": label, "vs": ref_name, "case": c["case"], "fields": " ".join(changed),
                        "ref": " ".join(f"{k}={r[k] if r else '-'}" for k in changed),
                        "new": " ".join(f"{k}={c[k]}" for k in changed)})
    return out


def finding_diff(label: str, frows: list[dict], ref: list[dict], ref_name: str, engine: str,
                 cases: list[dict], runs: list[int]) -> list[dict]:
    mine = Counter(as_str(f, FINDING_KEY) for f in frows if f["engine"] == engine)
    # Only the cases and runs this result set has (a --quick run covers 4 pairs x 2 runs).
    scope = {(c, str(r)) for c, r, *_ in mine} | {(c["case"], str(r)) for c in cases for r in runs}
    theirs = Counter(k for k in (as_str(f, FINDING_KEY) for f in ref if f["engine"] == engine) if k[:2] in scope)
    out = []
    for side, diff in (("only_ref", theirs - mine), ("only_new", mine - theirs)):
        for key, n in sorted(diff.items()):
            out.append({"label": label, "vs": ref_name, "side": side, "count": n, **dict(zip(FINDING_KEY, key))})
    return out


# ---- pixels --------------------------------------------------------------------------------------
def max_drift(a: np.ndarray, b: np.ndarray) -> int:
    if a.shape != b.shape:
        return 255
    return int(np.abs(a.astype(np.int16) - b.astype(np.int16)).max())


def pair_renders(run_or_rows, engine: str) -> dict[str, list[dict]]:
    rows = run_or_rows.renders if isinstance(run_or_rows, Run) else run_or_rows
    by = defaultdict(list)
    for r in rows:
        if r["engine"] == engine and r["phase"] == "pairs":
            by[r["case"]].append(r)
    return {k: sorted(v, key=lambda r: int(r["run"])) for k, v in by.items()}


def determinism(label: str, run: Run, engine: str, refs: dict[str, tuple[pathlib.Path, dict]]) -> list[dict]:
    """Per render (case/variant): drift across this label's runs, and vs each reference (same run)."""
    out = []
    for case, rows in sorted(pair_renders(run, engine).items()):
        ok = [r for r in rows if r["status"] == "ok"]
        imgs = {int(r["run"]): load_rgb(run.work / r["png"]) for r in ok}
        drift = max((max_drift(imgs[min(imgs)], im) for im in imgs.values()), default=0)
        row = {"label": label, "case": case, "runs": len(rows), "ok": len(ok),
               "distinct_png": len({r["png_sha"] for r in ok}), "max_drift": drift,
               "distinct_findings": len({r["findings_sha"] for r in ok})}
        row["within_tolerance"] = (len(ok) == len(rows) and drift <= DRIFT_TOLERANCE
                                   and row["distinct_findings"] == 1)
        for name, (work, ref_rows) in refs.items():
            ref = {int(r["run"]): r for r in ref_rows.get(case, []) if r["status"] == "ok"}
            pairs = [(k, ref[k]) for k in imgs if k in ref]
            row[f"same_png_{name}"] = sum(next(r for r in ok if int(r["run"]) == k)["png_sha"] == rr["png_sha"]
                                          for k, rr in pairs)
            row[f"drift_{name}"] = max((max_drift(imgs[k], load_rgb(work / rr["png"])) for k, rr in pairs), default="")
            row[f"same_findings_{name}"] = sum(next(r for r in ok if int(r["run"]) == k)["findings_sha"]
                                               == rr["findings_sha"] for k, rr in pairs)
        out.append(row)
    return out


# ---- timing --------------------------------------------------------------------------------------
def timing_row(run: Run, engine: str, jobs: list[dict]) -> dict:
    t = timing(run)[engine]
    wait = {(j["case"], j["run"]): float(j["t_wait_ms"]) for j in jobs if j["t_wait_ms"]}
    aligned = []
    for c in (c for c in run.checks if c["engine"] == engine):
        ttf = time_to_findings(run, engine, c)
        waits = [wait.get((f"{c['case']}/{v}", c["run"])) for v in ("before", "after")]
        if ttf is not None and (engine == CHROMIUM or None not in waits):
            aligned.append(ttf + (0 if engine == CHROMIUM else sum(waits)))
    teardown = [float(j["teardown_ms"]) for j in jobs if j["teardown_ms"]]
    waits = list(wait.values())
    return {"ttf_median_ms": t["ttf_median_ms"], "ttf_p90_ms": t["ttf_p90_ms"],
            "ttf_harness_median_ms": _q(aligned, 0.5), "ttf_harness_p90_ms": _q(aligned, 0.9),
            "job_end_median_ms": t["check_median_ms"], "job_end_p90_ms": t["check_p90_ms"],
            "teardown_median_ms": _q(teardown, 0.5), "teardown_max_ms": _q(teardown, 1.0),
            "wait_median_ms": _q(waits, 0.5), "wait_p90_ms": _q(waits, 0.9),
            "signals": dict(Counter(j["teardown_signal"] for j in jobs if j["teardown_signal"]))}


def rss_row(label: str, jobs: list[dict], peak: int) -> dict:
    pts = [(int(j["job_index"]), int(j["rss_bytes"])) for j in jobs if j["rss_bytes"] and int(j["rss_bytes"]) > 0]
    by = dict(pts)
    fit = [(i, r) for i, r in pts if i >= RSS_FIT_FROM]
    slope = float(np.polyfit(*zip(*fit), 1)[0]) * 100 / MIB if len(fit) > 2 else None
    threads = [int(j["threads"]) for j in jobs if j["threads"]]
    last = max(by) if by else None
    row = {"label": label, "jobs": len(jobs), "peak_rss_mib": round(peak / MIB, 1),
           "max_after_job_mib": round(max(by.values()) / MIB, 1) if by else None,
           **{f"rss_job{i}_mib": round(by[i] / MIB, 1) if i in by else None for i in RSS_AT},
           "rss_last_mib": round(by[last] / MIB, 1) if last else None, "last_job": last,
           "growth_from_job50_mib": round((by[last] - by[RSS_FIT_FROM]) / MIB, 1) if last and RSS_FIT_FROM in by else None,
           "slope_mib_per_100_jobs": round(slope, 2) if slope is not None else None,
           "threads_first": threads[0] if threads else "", "threads_last": threads[-1] if threads else "",
           "threads_max": max(threads) if threads else ""}
    return row


RSS_CURVE_EVERY = 25


def recycling(label: str, jobs: list[dict]) -> tuple[dict, list[dict]]:
    """Process recycling in a sequential run: restart cost, and the RSS curve with its sawtooth.

    The curve keeps every RSS_CURVE_EVERY-th job plus the last job on each process and the first job on the
    next, so each tooth's top and bottom are in it. Per process ("segment"): jobs and the highest RSS.
    """
    rec = [j for j in jobs if j.get("recycled") == "1"]
    restart = [float(j["restart_ms"]) for j in rec if j["restart_ms"]]
    t_rec = [float(j["t_total_ms"]) for j in rec if j["t_total_ms"]]
    t_other = [float(j["t_total_ms"]) for j in jobs if j.get("recycled") != "1" and j["t_total_ms"]]
    segs = defaultdict(list)
    for j in jobs:
        if j["rss_bytes"] and int(j["rss_bytes"]) > 0:
            segs[j.get("engine_starts") or "1"].append((int(j["job_index"]), int(j["rss_bytes"])))
    seg_rows = [{"segment": k, "first_job": v[0][0], "last_job": v[-1][0], "jobs": len(v),
                 "rss_first_mib": round(v[0][1] / MIB, 1), "rss_max_mib": round(max(r for _, r in v) / MIB, 1),
                 "rss_last_mib": round(v[-1][1] / MIB, 1)} for k, v in sorted(segs.items(), key=lambda kv: int(kv[0]))]
    edges = {r["first_job"] for r in seg_rows} | {r["last_job"] for r in seg_rows}
    curve = [{"label": label, "job_index": j["job_index"], "process": j.get("engine_starts") or "1",
              "recycled": j.get("recycled", ""), "rss_mib": round(int(j["rss_bytes"]) / MIB, 1)}
             for j in jobs if j["rss_bytes"] and int(j["rss_bytes"]) > 0
             and (int(j["job_index"]) % RSS_CURVE_EVERY == 0 or int(j["job_index"]) in edges)]
    row = {"label": label, "recycles": len(rec), "processes": len(seg_rows),
           "restart_median_ms": _q(restart, 0.5), "restart_max_ms": _q(restart, 1.0),
           "recycle_job_median_ms": _q(t_rec, 0.5), "recycle_job_max_ms": _q(t_rec, 1.0),
           "other_job_median_ms": _q(t_other, 0.5), "segments": seg_rows}
    return row, curve


# ---- throughput ----------------------------------------------------------------------------------
def throughput(out: pathlib.Path, meta: dict, seq_keys: dict[str, dict[str, set]],
               seq_dir: pathlib.Path | None = None, seq_elems: dict | None = None,
               source: str = "main") -> tuple[list[dict], dict, list[dict]]:
    """Renders/min per label x parallel (median over reps), and whether parallel renders find the same.

    Under 4-8 parallel engines the same findings can land a few px off (rect), on the 200 ms baseline
    too, so the check is on finding keys (type, selector) against the label's sequential runs; full
    detector-output hashes that match no sequential run are counted separately.
    """
    path = out / "throughput.csv"
    if not path.exists():
        return [], {}, []
    groups = defaultdict(list)
    for r in read_csv(path):
        groups[(r["label"], r["engine"], int(r["parallel"]))].append(r)
    rows = []
    for (label, eng, n), rs in groups.items():
        ppm = [float(r["pages_per_min"]) for r in rs]
        rows.append({"label": label, "engine": eng, "parallel": n, "reps": len(rs), "renders": int(rs[0]["renders"]),
                     "failures": sum(int(r["failures"]) for r in rs),
                     "pages_per_min": round(statistics.median(ppm), 1), "pages_per_min_reps": " ".join(f"{x:.1f}" for x in ppm),
                     "peak_rss_bytes": max(int(r["peak_rss_bytes"]) for r in rs)})
    chrome = {r["parallel"]: r["pages_per_min"] for r in rows if r["label"] == CHROMIUM}
    for r in rows:
        r["vs_chromium"] = round(r["pages_per_min"] / chrome[r["parallel"]], 2) if r["parallel"] in chrome else ""
    work = resolve_work(meta["work_dir"]) / "tput"
    seq_full = defaultdict(set)
    for label in meta["seq_labels"]:
        path = (seq_dir or out) / "runs" / label / "renders.csv"
        for r in read_csv(path) if path.exists() else []:
            seq_full[(label, r["case"])].add(r["findings_sha"])
    check = defaultdict(lambda: {"checked": 0, "not_ok": 0, "keys_differ": 0, "missed": 0, "extra": 0,
                                 "output_differs": 0, "examples": []})
    diffs = []
    for r in read_csv(out / "tput_renders.csv"):
        c = check[(r["label"], int(r["parallel"]))]
        c["checked"] += 1
        if r["status"] != "ok":
            c["not_ok"] += 1
            c["examples"].append(f"rep{r['rep']} {r['case']} {r['status']}")
            continue
        det = json.loads((work / r["png"]).with_suffix(".json").read_text())
        keys = frozenset(keyset(det["findings"]))
        seq = seq_keys.get(r["label"], {}).get(r["case"], {keys})
        if keys not in seq:
            # Missed = a (type, selector) every sequential run found; extra = one no sequential run found.
            missed, extra = frozenset.intersection(*seq) - keys, keys - frozenset.union(*seq)
            c["keys_differ"] += 1
            c["missed"] += bool(missed)
            c["extra"] += bool(extra)
            c["examples"].append(f"rep{r['rep']} {r['case']} keys")
            diffs.append({"source": source, "label": r["label"], "rep": r["rep"], "parallel": r["parallel"],
                          "case": r["case"], "n_missed": len(missed), "n_extra": len(extra),
                          "missed": " | ".join(sorted(f"{t}:{sel}" for t, sel in missed)),
                          "extra": " | ".join(sorted(f"{t}:{sel}" for t, sel in extra)),
                          "elements": det["meta"].get("elements"),
                          "seq_elements": " ".join(map(str, sorted((seq_elems or {}).get(r["label"], {}).get(r["case"], ()))))})
        if r["findings_sha"] not in seq_full.get((r["label"], r["case"]), {r["findings_sha"]}):
            c["output_differs"] += 1
    for r in rows:
        r.update({k: v for k, v in check[(r["label"], r["parallel"])].items() if k != "examples"})
    order = [*meta["seq_labels"], CHROMIUM]
    rows.sort(key=lambda r: (order.index(r["label"]) if r["label"] in order else 99, r["parallel"]))
    bad = {}
    for (label, n), c in check.items():
        if c["not_ok"] or c["keys_differ"]:
            bad.setdefault(label, []).extend(f"x{n} {e}" for e in c["examples"])
    return rows, bad, diffs


def diag(out: pathlib.Path) -> dict:
    res = {}
    for d in sorted((out / "diag").glob("*")) if (out / "diag").exists() else []:
        jobs = read_csv(d / "jobs.csv")
        res[d.name] = {"jobs": len(jobs), "docs_at_start": dict(sorted(Counter(j["docs_at_start"] for j in jobs).items())),
                       "not_ok": sum(j["status"] != "ok" for j in jobs)}
    return res


# ---- main ----------------------------------------------------------------------------------------
def processes(eng: str, jobs: list[dict]) -> int:
    """servo-render processes that ran the label's jobs, from the data: the highest engine_starts (recycles and
    crash restarts both start one). Rows without that column (runs before it existed) restart only after a crash.
    Chromium: one browser per label."""
    if eng != "servo":
        return 1
    starts = [int(j["engine_starts"]) for j in jobs if j.get("engine_starts")]
    return max(starts) if starts else 1 + sum(j["status"] == "crash" for j in jobs)


def analyze_label(out, meta, label, p05, base) -> dict:
    eng = engine_of(label)
    run = label_run(out, meta, label)
    cases, frows = case_rows(run)
    jobs = read_csv(out / "runs" / label / "jobs.csv")
    refs = {"p0_5": (p05["work"], p05["renders"].get(eng, {}))}
    if base and label != BASELINE and eng == "servo":
        refs[BASELINE] = (base["run"].work, pair_renders(base["run"], "servo"))
    det = determinism(label, run, eng, refs)
    cdiff = case_diff(label, cases, p0_5_cases(p05, run.runs(), meta), "p0_5", eng)
    fdiff = finding_diff(label, frows, p05["findings"], "p0_5", eng, cases, run.runs())
    if base and label != BASELINE and eng == "servo":
        cdiff += case_diff(label, cases, base["cases"], BASELINE, eng)
        fdiff += finding_diff(label, frows, base["frows"], BASELINE, eng, cases, run.runs())
    renders = [r for r in run.renders if r["engine"] == eng]
    s = {"label": label, "engine": eng, "renders": len(renders),
         "not_ok": sum(r["status"] != "ok" for r in renders),
         "crashes": sum(j["status"] == "crash" for j in jobs),
         # P0.7 crash retries (jobs.csv column; 0 for runs before it existed).
         "crash_retries": sum(int(j.get("retries") or 0) for j in jobs),
         "retried_ok": sum(int(j.get("retries") or 0) > 0 and j["status"] == "ok" for j in jobs),
         "processes": processes(eng, jobs),
         **verdicts(cases, eng),
         "case_diffs_vs_p0_5": sum(d["vs"] == "p0_5" for d in cdiff),
         "finding_diffs_vs_p0_5": sum(d["count"] for d in fdiff if d["vs"] == "p0_5"),
         "case_diffs_vs_baseline": sum(d["vs"] == BASELINE for d in cdiff),
         "finding_diffs_vs_baseline": sum(d["count"] for d in fdiff if d["vs"] == BASELINE),
         "det_cases": len(det), "det_exact": sum(d["distinct_png"] == 1 for d in det),
         "det_within_tolerance": sum(d["within_tolerance"] for d in det),
         "max_drift": max((d["max_drift"] for d in det), default=None),
         "max_drift_vs_p0_5": max((d["drift_p0_5"] for d in det if d["drift_p0_5"] != ""), default=None),
         "same_png_vs_p0_5": sum(d["same_png_p0_5"] for d in det),
         **timing_row(run, eng, jobs)}
    s["max_drift_vs_baseline"] = (
        max((d[f"drift_{BASELINE}"] for d in det if d[f"drift_{BASELINE}"] != ""), default=None)
        if f"drift_{BASELINE}" in (det[0] if det else {}) else None)
    return {"summary": s, "cases": cases, "frows": frows, "run": run, "det": det, "cdiff": cdiff, "fdiff": fdiff,
            "rss": rss_row(label, jobs, meta["labels"].get(label, {}).get("peak_rss_bytes", 0)),
            "recycling": recycling(label, jobs) if eng == "servo" else None,
            "seq_keys": seq_keys(run, eng), "seq_elements": seq_elements(run, eng)}


def seq_keys(run: Run, eng: str) -> dict[str, set]:
    """Per render (case/variant): the finding-key sets the sequential runs produced."""
    out = defaultdict(set)
    for case, rows in pair_renders(run, eng).items():
        base, variant = case.rsplit("/", 1)
        for r in rows:
            d = run.detector(eng, base, variant, int(r["run"]))
            if d is not None:
                out[case].add(frozenset(keyset(d["findings"])))
    return out


def seq_elements(run: Run, eng: str) -> dict[str, set]:
    """Per render (case/variant): the element counts (detector meta) the sequential runs saw."""
    out = defaultdict(set)
    for case, rows in pair_renders(run, eng).items():
        base, variant = case.rsplit("/", 1)
        for r in rows:
            d = run.detector(eng, base, variant, int(r["run"]))
            if d is not None:
                out[case].add(d["meta"].get("elements"))
    return out


def p0_5_drift(p05: dict) -> list[dict]:
    """P0.5's own run-to-run drift (stabilization `full`, P0 pages and pairs), under the 7/255 criterion."""
    groups = defaultdict(list)
    for r in read_csv(P0_5_RESULTS / "renders.csv"):
        if r["mode"] == "full" and r["phase"] in ("det", "pairs") and r["status"] == "ok":
            groups[(r["engine"], r["phase"], r["case"])].append(load_rgb(p05["work"] / r["png"]))
    worst = defaultdict(lambda: {"cases": 0, "within": 0, "max_drift": 0, "case": ""})
    for (eng, phase, case), imgs in sorted(groups.items()):
        d = max(max_drift(imgs[0], im) for im in imgs)
        w = worst[(eng, phase)]
        w["cases"] += 1
        w["within"] += d <= DRIFT_TOLERANCE
        if d > w["max_drift"]:
            w["max_drift"], w["case"] = d, case
    return [{"engine": e, "phase": ph, **w} for (e, ph), w in sorted(worst.items())]


def p0_5_cases(p05: dict, runs: list[int], meta: dict) -> list[dict]:
    """P0.5 case verdicts over the same run indices as this result set.

    Verdicts such as runs_ok and hit_runs are counts over runs, so a --quick run (runs 0-1) is compared
    with P0.5 runs 0-1 re-scored by the same rules, not with the committed 5-run cases.csv.
    """
    if runs == p05["runs"]:
        return p05["cases"]
    key = ",".join(map(str, runs))
    if key not in p05["subset_cases"]:
        d = resolve_work(meta["work_dir"]) / "analysis" / f"p0_5-runs-{key.replace(',', '_')}"
        d.mkdir(parents=True, exist_ok=True)
        keep = {str(r) for r in runs}
        for name in ("renders.csv", "checks.csv"):
            write_csv(d / name, [r for r in read_csv(P0_5_RESULTS / name) if r["run"] in keep])
        (d / "run_meta.json").write_text(json.dumps({"work_dir": p05["work_dir"]}) + "\n")
        p05["subset_cases"][key] = case_rows(Run(d))[0]
    return p05["subset_cases"][key]


def load_p0_5() -> dict:
    meta = json.loads((P0_5_RESULTS / "run_meta.json").read_text())
    renders = read_csv(P0_5_RESULTS / "renders.csv")
    return {"work": resolve_work(meta["work_dir"]), "work_dir": meta["work_dir"],
            "cases": read_csv(P0_5_RESULTS / "cases.csv"), "subset_cases": {},
            "runs": sorted({int(c["run"]) for c in read_csv(P0_5_RESULTS / "checks.csv")}),
            "findings": read_csv(P0_5_RESULTS / "findings.csv"),
            "renders": {e: pair_renders(renders, e) for e in ("servo", CHROMIUM)},
            "summary": json.loads((P0_5_RESULTS / "summary.json").read_text())}


def main(out: pathlib.Path = RESULTS) -> dict:
    from . import report  # local import: report imports this module

    meta = json.loads((out / "run_meta.json").read_text())
    p05 = load_p0_5()
    results, base = {}, None
    for label in meta["seq_labels"]:
        res = analyze_label(out, meta, label, p05, base)
        results[label] = res
        if label == BASELINE:
            base = res
        print(f"[p0_6] analyzed {label}", flush=True)
    keys = {k: v["seq_keys"] for k, v in results.items()}
    elems = {k: v["seq_elements"] for k, v in results.items()}
    tput, tput_mismatch, tput_diffs = throughput(out, meta, keys, seq_elems=elems)
    control = out / CONTROL
    control_rows = []
    if (control / "run_meta.json").exists():
        control_rows, _, control_diffs = throughput(control, json.loads((control / "run_meta.json").read_text()),
                                                    keys, out, elems, "control")
        tput_diffs += control_diffs
    variants = []
    for label, res in results.items():
        s = res["summary"]
        # Sequential criterion (one render at a time, the agent-loop use). Parallel renders are reported
        # next to it, not folded in: under 8 parallel engines most Servo modes, the 200 ms baseline
        # included, sometimes produce other findings; the cause is not isolated (see docs/p0_6-teardown.md).
        s["seq_identical"] = (s["engine"] == "servo" and s["not_ok"] == 0 and s["case_diffs_vs_p0_5"] == 0
                              and s["finding_diffs_vs_p0_5"] == 0 and s["det_within_tolerance"] == s["det_cases"])
        for n in sorted({r["parallel"] for r in tput}):
            got = [r for r in [*tput, *control_rows] if r["label"] == label and r["parallel"] == n]
            s[f"tput_x{n}_bad"] = f"{sum(r['not_ok'] + r['keys_differ'] for r in got)}/{sum(r['checked'] for r in got)}"
            s[f"tput_x{n}_missed_extra"] = f"{sum(r['missed'] for r in got)}/{sum(r['extra'] for r in got)}"
        variants.append(s)
    write_rows(out / "variants.csv", variant_rows(variants))
    write_rows(out / "case_diff.csv", [d for r in results.values() for d in r["cdiff"]],
               ("label", "vs", "case", "fields", "ref", "new"))
    write_rows(out / "finding_diff.csv", [d for r in results.values() for d in r["fdiff"]],
               ("label", "vs", "side", "count", *FINDING_KEY))
    write_rows(out / "determinism.csv", [d for r in results.values() for d in r["det"]])
    write_rows(out / "rss.csv", [r["rss"] for r in results.values()])
    recycled = {k: r["recycling"] for k, r in results.items() if r["recycling"] and r["recycling"][0]["recycles"]}
    if recycled:
        write_rows(out / "rss_curve.csv", [c for _, curve in recycled.values() for c in curve])
    if tput:
        write_rows(out / "throughput_summary.csv", tput)
        write_rows(out / "tput_diffs.csv", tput_diffs, TPUT_DIFF_HEADER)
    summary = {"meta": meta, "variants": variants, "rss": [r["rss"] for r in results.values()],
               "throughput": tput, "control": control_rows, "p0_5_drift": p0_5_drift(p05), "tput_mismatch": tput_mismatch, "tput_diffs": tput_diffs, "diag": diag(out),
               "p0_5": {"timing": p05["summary"]["timing"], "recall": p05["summary"]["recall"],
                        "fp": p05["summary"]["fp"], "localization": p05["summary"]["localization"]},
               "recycling": [row for row, _ in recycled.values()],
               "rss_curve": [c for _, curve in recycled.values() for c in curve],
               "drift_tolerance": DRIFT_TOLERANCE, "baseline": BASELINE,
               "baseline_end": BASELINE_END}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "summary.md").write_text(report.to_markdown(summary))
    print(report.to_markdown(summary))
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(RESULTS))
    main(pathlib.Path(ap.parse_args().out))
