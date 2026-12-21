"""P0.5 analysis: recall, false positives, agreement, localization, timing, determinism.

python -m p0_5.analyze [--out poc/results/p0_5] [--no-docs]
Reads renders.csv/checks.csv + run_meta.json from --out and the PNGs + detector JSON from the
run's work dir ($RENDERSIFT_WORK_DIR/runs, or $P0_CACHE/runs for results from before P0.7).
Writes cases.csv, findings.csv, determinism.csv, summary.json,
summary.md, failure images under docs/p0_5-assets/, and syncs the generated blocks in the doc.

Rules (including the post-run Q5 decision; see docs/p0_5-bug-detection.md "Method"):
  new finding  an `after` finding whose (type, selector) key is absent from `before` (same engine, same run)
  hit          a new finding with type == the pair's bug type whose element or related element
               carries the pair's target id (`ids` / `related_ids` = ancestor id chain)
  case hit     hit in EVERY run (a pre-check that fires only sometimes is not counted)
  match level  how close the hit lands (reported, the lenient rule above is the headline):
                 strict   the finding's own element IS the target (#target)
                 element  the target is the finding's element or one of its ancestors (`ids`)
                 lenient  ... or the related element / its ancestors (`related_ids`) - the hit rule
  false pos.   clean case with >= 1 new finding in ANY run
  localized    same-engine before/after diff mask (|Δ|>25, the P0 rule) touches the target's
               rect before or after (clipped to the viewport), or an empty mask with a new
               hit's own rect (unclipped). Both rules use run 0.
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import statistics
from collections import defaultdict

import numpy as np

from p0.metrics import file_sha, load_rgb

from p0 import recorded_work_dir

from . import DOC, P0_SUMMARY, PAIRS_FILE, RESULTS
from .bench import diff_mask

ENGINES = ("servo", "chromium")


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def resolve_work(label: str) -> pathlib.Path:
    return recorded_work_dir(label, pathlib.PurePosixPath(label).name)


def keyset(findings: list[dict]) -> set[tuple[str, str]]:
    return {(f["type"], f["selector"]) for f in findings}


def new_findings(before: list[dict], after: list[dict]) -> list[dict]:
    old = keyset(before)
    return [f for f in after if (f["type"], f["selector"]) not in old]


def is_hit(f: dict, pair: dict) -> bool:
    return f["type"] == pair["type"] and pair["target"] in set(f.get("ids", [])) | set(f.get("related_ids", []))


def match_level(f: dict, pair: dict) -> int:
    """0 = no hit, 1 = lenient (via the related element), 2 = element or ancestor, 3 = the element itself."""
    if not is_hit(f, pair):
        return 0
    if f["selector"] == f"#{pair['target']}":
        return 3
    return 2 if pair["target"] in set(f.get("ids", [])) else 1


def touches(mask: np.ndarray, rect: dict | None) -> bool:
    if not rect:
        return False
    h, w = mask.shape
    x0, y0 = max(0, int(rect["x"])), max(0, int(rect["y"]))
    x1, y1 = min(w, int(np.ceil(rect["x"] + rect["w"]))), min(h, int(np.ceil(rect["y"] + rect["h"])))
    return x1 > x0 and y1 > y0 and bool(mask[y0:y1, x0:x1].any())


class Run:
    """Loaded detector outputs for one result set."""

    def __init__(self, out: pathlib.Path):
        self.out = out
        self.meta = json.loads((out / "run_meta.json").read_text())
        self.work = resolve_work(self.meta["work_dir"])
        self.renders = read_csv(out / "renders.csv")
        self.checks = read_csv(out / "checks.csv")
        manifest = json.loads(PAIRS_FILE.read_text())
        self.pairs = {p["id"]: p for p in manifest["pairs"]}
        self.categories = manifest["categories"]
        self.by_key = {(r["engine"], r["phase"], r["mode"], r["case"], int(r["run"])): r for r in self.renders}

    def detector(self, engine: str, case: str, variant: str, run: int) -> dict | None:
        r = self.by_key.get((engine, "pairs", "full", f"{case}/{variant}", run))
        if not r or r["status"] != "ok":
            return None
        return json.loads((self.work / r["png"]).with_suffix(".json").read_text())

    def png(self, engine: str, case: str, variant: str, run: int) -> pathlib.Path:
        return self.work / self.by_key[(engine, "pairs", "full", f"{case}/{variant}", run)]["png"]

    def pair_cases(self) -> list[tuple[str, dict, str]]:
        seen = []
        for c in self.checks:
            item = (c["case"], self.pairs[c["pair"]], c["viewport"])
            if item not in seen:
                seen.append(item)
        return seen

    def runs(self) -> list[int]:
        return sorted({int(c["run"]) for c in self.checks})


def case_rows(run: Run) -> tuple[list[dict], list[dict]]:
    """One row per engine x pair case, plus one findings row per new finding (all runs)."""
    rows, frows = [], []
    for case, pair, vp in run.pair_cases():
        for eng in ENGINES:
            hits, levels, n_new, new_types, ok_runs = [], [], [], set(), 0
            for r in run.runs():
                b, a = run.detector(eng, case, "before", r), run.detector(eng, case, "after", r)
                if b is None or a is None:
                    hits.append(False)
                    levels.append(0)
                    continue
                ok_runs += 1
                new = new_findings(b["findings"], a["findings"])
                hits.append(any(is_hit(f, pair) for f in new))
                levels.append(max((match_level(f, pair) for f in new), default=0))
                n_new.append(len(new))
                new_types |= {f["type"] for f in new}
                frows += [{"engine": eng, "case": case, "pair": pair["id"], "kind": pair["kind"], "run": r,
                           "type": f["type"], "selector": f["selector"], "hit": is_hit(f, pair),
                           "rect": json.dumps(f["rect"]), "detail": json.dumps(f.get("detail", {}))} for f in new]
            loc = localization(run, eng, case, pair) if pair["kind"] == "bug" and ok_runs else None
            times = [float(c["t_check_ms"]) for c in run.checks
                     if c["engine"] == eng and c["case"] == case and c["t_check_ms"]]
            rows.append({
                "engine": eng, "case": case, "pair": pair["id"], "kind": pair["kind"], "type": pair["type"],
                "framework": pair["framework"], "viewport": vp, "runs_ok": ok_runs, "runs": len(run.runs()),
                "hit_runs": sum(hits), "hit": ok_runs == len(run.runs()) and all(hits),
                "hit_element": ok_runs == len(run.runs()) and min(levels, default=0) >= 2,
                "hit_strict": ok_runs == len(run.runs()) and min(levels, default=0) >= 3,
                "new_findings_max": max(n_new, default=""), "new_types": " ".join(sorted(new_types)),
                "fp": pair["kind"] == "clean" and any(n_new), "localized": "" if loc is None else loc[0],
                "diff_px": "" if loc is None else loc[1],
                "t_check_med_ms": f"{statistics.median(times):.1f}" if times else "",
            })
    return rows, frows


def localization(run: Run, eng: str, case: str, pair: dict) -> tuple[bool, int]:
    b, a = run.detector(eng, case, "before", 0), run.detector(eng, case, "after", 0)
    mask = diff_mask(load_rgb(run.png(eng, case, "before", 0)), load_rgb(run.png(eng, case, "after", 0)))
    diff_px = int(mask.sum())
    if diff_px == 0:
        new = new_findings(b["findings"], a["findings"])
        return any(is_hit(f, pair) and {"x", "y", "w", "h"}.issubset(f.get("rect") or {}) for f in new), 0
    sel = f"#{pair['target']}"
    hit = touches(mask, b["probes"].get(sel)) or touches(mask, a["probes"].get(sel))
    return hit, diff_px


def agreement(run: Run) -> list[dict]:
    """Finding-by-finding Servo vs Chromium on run 0, for the new findings and for all after findings."""
    out = []
    for case, pair, vp in run.pair_cases():
        d = {e: (run.detector(e, case, "before", 0), run.detector(e, case, "after", 0)) for e in ENGINES}
        if any(v[0] is None or v[1] is None for v in d.values()):
            continue
        for scope in ("new", "after"):
            sets = {e: keyset(new_findings(d[e][0]["findings"], d[e][1]["findings"]) if scope == "new"
                           else d[e][1]["findings"]) for e in ENGINES}
            out.append({"case": case, "pair": pair["id"], "kind": pair["kind"], "type": pair["type"], "viewport": vp,
                        "scope": scope, "match": len(sets["servo"] & sets["chromium"]),
                        "servo_only": len(sets["servo"] - sets["chromium"]),
                        "chromium_only": len(sets["chromium"] - sets["servo"]),
                        "servo_only_keys": " | ".join(f"{t} {s}" for t, s in sorted(sets["servo"] - sets["chromium"])),
                        "chromium_only_keys": " | ".join(f"{t} {s}" for t, s in sorted(sets["chromium"] - sets["servo"]))})
    return out


def determinism(run: Run) -> list[dict]:
    """Per engine x phase x mode x case: distinct decoded-pixel hashes, PNG file hashes (P0 required both)
    and detector-output hashes over the runs."""
    groups = defaultdict(list)
    for r in run.renders:
        groups[(r["engine"], r["phase"], r["mode"], r["case"])].append(r)
    rows = []
    for (eng, phase, mode, case), rs in sorted(groups.items()):
        ok = [r for r in rs if r["status"] == "ok"]
        files = {file_sha(run.work / r["png"]) for r in ok}
        rows.append({"engine": eng, "phase": phase, "mode": mode, "case": case, "runs": len(rs), "ok": len(ok),
                     "distinct_png": len({r["png_sha"] for r in ok}), "distinct_file": len(files),
                     "deterministic_file": len(ok) == len(rs) and len(files) == 1,
                     "distinct_findings": len({r["findings_sha"] for r in ok}),
                     "deterministic": len(ok) == len(rs) and len({r["png_sha"] for r in ok}) == 1,
                     "unstable_bbox": unstable_bbox(run, ok)})
    return rows


def unstable_bbox(run: Run, ok: list[dict]) -> str:
    """Bounding box (x,y,w,h) of every pixel that differs from run 0 in any later run, for the cause study."""
    if len({r["png_sha"] for r in ok}) <= 1:
        return ""
    ref = load_rgb(run.work / ok[0]["png"])
    union = np.zeros(ref.shape[:2], bool)
    for r in ok[1:]:
        union |= diff_mask(ref, load_rgb(run.work / r["png"]))[: ref.shape[0], : ref.shape[1]]
    if not union.any():
        return "sub-tolerance"
    ys, xs = np.nonzero(union)
    return f"{xs.min()},{ys.min()},{xs.max() - xs.min() + 1},{ys.max() - ys.min() + 1}"


def write_csv(path: pathlib.Path, rows: list[dict]) -> None:
    if not rows:
        path.unlink(missing_ok=True)
        return
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(out: pathlib.Path = RESULTS, work: pathlib.Path | None = None, write_docs: bool = True) -> dict:
    from . import report  # local import: report imports this module

    run = Run(out)
    cases, findings = case_rows(run)
    agree = agreement(run)
    det = determinism(run)
    write_csv(out / "cases.csv", cases)
    write_csv(out / "findings.csv", findings)
    write_csv(out / "agreement.csv", agree)
    write_csv(out / "determinism.csv", det)
    summary = report.summarize(run, cases, agree, det)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "summary.md").write_text(report.to_markdown(summary))
    if write_docs:
        summary["assets"] = report.failure_assets(run, cases)
        summary["doc"] = report.doc_extras(cases, det, json.loads(PAIRS_FILE.read_text())["pairs"],
                                           json.loads(P0_SUMMARY.read_text()))
        report.sync_doc(DOC, summary)
    print(report.to_markdown(summary))
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(RESULTS))
    ap.add_argument("--no-docs", action="store_true")
    a = ap.parse_args()
    main(pathlib.Path(a.out), write_docs=not a.no_docs)
