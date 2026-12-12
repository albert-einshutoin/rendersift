"""P0.5 summary numbers, markdown blocks, failure images and doc sync.

The doc's `<!-- p0_5:NAME -->` ... `<!-- /p0_5:NAME -->` regions are regenerated from summary.json
by `sync_doc`; do not hand-edit inside them.
"""
from __future__ import annotations

import json
import math
import pathlib
import re
import statistics
from collections import defaultdict

import numpy as np
from PIL import Image, ImageDraw

from p0.metrics import load_rgb

from . import ABLATIONS, ASSETS

ENGINES = ("servo", "chromium")
THRESHOLDS = {"servo_recall": 0.90, "servo_fp": 0.10, "servo_localization": 0.90, "determinism": 1.0}
MAX_ASSETS = 16


def _pct(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def _q(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[max(0, math.ceil(q * len(xs)) - 1)], 1)  # nearest-rank: the ceil(q*n)-th smallest


def summarize(run, cases: list[dict], agree: list[dict], det: list[dict]) -> dict:
    by = {(c["engine"], c["case"]): c for c in cases}
    bug = sorted({c["case"] for c in cases if c["kind"] == "bug"})
    clean = sorted({c["case"] for c in cases if c["kind"] == "clean"})
    hit = {e: {k for k in bug if by[(e, k)]["hit"]} for e in ENGINES}
    s = {
        "meta": run.meta, "n_bug_cases": len(bug), "n_clean_cases": len(clean), "runs": len(run.runs()),
        "recall": {e: _pct(len(hit[e]), len(bug)) for e in ENGINES},
        "recall_levels": {e: {"lenient": len(hit[e]),
                              "element": sum(by[(e, k)]["hit_element"] for k in bug),
                              "strict": sum(by[(e, k)]["hit_strict"] for k in bug)} for e in ENGINES},
        "servo_recall_vs_chromium": _pct(len(hit["servo"] & hit["chromium"]), len(hit["chromium"])),
        "chromium_hits": len(hit["chromium"]),
        "chromium_misses": sorted(set(bug) - hit["chromium"]),
        "servo_misses_vs_chromium": sorted(hit["chromium"] - hit["servo"]),
        "servo_only_hits": sorted(hit["servo"] - hit["chromium"]),
        "fp": {e: _pct(sum(by[(e, k)]["fp"] for k in clean), len(clean)) for e in ENGINES},
        "fp_cases": {e: sorted(k for k in clean if by[(e, k)]["fp"]) for e in ENGINES},
        "localization": {e: _pct(sum(by[(e, k)]["localized"] is True for k in bug), len(bug)) for e in ENGINES},
        "localization_misses": {e: sorted(k for k in bug if by[(e, k)]["localized"] is not True) for e in ENGINES},
        "unstable_hits": {e: sorted(k for k in bug if 0 < by[(e, k)]["hit_runs"] < by[(e, k)]["runs"]) for e in ENGINES},
        "timing": timing(run), "agreement": agreement_totals(agree),
        "per_type": per_type(run, cases, agree, by, hit),
        "determinism": det_rates(det), "ablation": ablation(det),
    }
    s["thresholds"] = thresholds(s)
    return s


def timing(run) -> dict:
    out = {}
    for e in ENGINES:
        t = [float(c["t_check_ms"]) for c in run.checks if c["engine"] == e and c["t_check_ms"]]
        d = [float(r["detector_ms"]) for r in run.renders if r["engine"] == e and r["phase"] == "pairs" and r["detector_ms"]]
        diff = [float(c["t_diff_ms"]) for c in run.checks if c["engine"] == e and c["t_diff_ms"]]
        ttf = [v for v in (time_to_findings(run, e, c) for c in run.checks if c["engine"] == e) if v is not None]
        out[e] = {"checks": len(t), "check_median_ms": _q(t, 0.5), "check_p90_ms": _q(t, 0.9),
                  "ttf_median_ms": _q(ttf, 0.5), "ttf_p90_ms": _q(ttf, 0.9),
                  "detector_median_ms": _q(d, 0.5), "detector_p90_ms": _q(d, 0.9), "diff_median_ms": _q(diff, 0.5)}
    return out


def _render_ttf(r: dict) -> float | None:
    """Render start -> detector output, excluding post-capture teardown (which differs per engine:
    Servo's servo-render spins a fixed 200 ms teardown, Chromium closes its context).
    Servo's t_probe_ms is the probe alone; Chromium's is cumulative since the job start."""
    if r["status"] != "ok" or not r["t_settled_ms"] or not r["t_probe_ms"]:
        return None
    return float(r["t_settled_ms"]) + float(r["t_probe_ms"]) if r["engine"] == "servo" else float(r["t_probe_ms"])


def time_to_findings(run, engine: str, check: dict) -> float | None:
    """One check measured to the detector output: before + after (start -> findings) + diff."""
    if check["status"] != "ok" or not check["t_diff_ms"]:
        return None
    parts = [run.by_key.get((engine, "pairs", "full", f"{check['case']}/{v}", int(check["run"]))) for v in ("before", "after")]
    ttf = [_render_ttf(r) if r else None for r in parts]
    return None if None in ttf else sum(ttf) + float(check["t_diff_ms"])


def agreement_totals(agree: list[dict]) -> dict:
    out = {}
    for scope in ("new", "after"):
        rows = [a for a in agree if a["scope"] == scope]
        out[scope] = {k: sum(a[k] for a in rows) for k in ("match", "servo_only", "chromium_only")}
    return out


def per_type(run, cases, agree, by, hit) -> list[dict]:
    rows = []
    for t, label in run.categories.items():
        ks = sorted({c["case"] for c in cases if c["type"] == t})
        if not ks:
            continue
        kind = by[("servo", ks[0])]["kind"]
        ag = [a for a in agree if a["type"] == t and a["scope"] == "new"]
        row = {"type": t, "label": label, "kind": kind, "cases": len(ks),
               "match": sum(a["match"] for a in ag), "servo_only": sum(a["servo_only"] for a in ag),
               "chromium_only": sum(a["chromium_only"] for a in ag)}
        for e in ENGINES:
            if kind == "bug":
                row[f"{e}_hits"] = sum(k in hit[e] for k in ks)
                row[f"{e}_element"] = sum(by[(e, k)]["hit_element"] for k in ks)
                row[f"{e}_strict"] = sum(by[(e, k)]["hit_strict"] for k in ks)
                row[f"{e}_loc"] = sum(by[(e, k)]["localized"] is True for k in ks)
            else:
                row[f"{e}_fp"] = sum(by[(e, k)]["fp"] for k in ks)
        if kind == "bug":
            ch = [k for k in ks if k in hit["chromium"]]
            row["servo_of_chromium"] = f"{sum(k in hit['servo'] for k in ch)}/{len(ch)}"
        rows.append(row)
    return rows


def det_rates(det: list[dict]) -> list[dict]:
    g = defaultdict(list)
    for d in det:
        g[(d["engine"], d["phase"], d["mode"])].append(d)
    return [{"engine": e, "phase": p, "mode": m, "cases": len(ds),
             "deterministic_png": sum(d["deterministic"] for d in ds),
             "deterministic_png_and_file": sum(d["deterministic"] and d["deterministic_file"] for d in ds),
             "within_tolerance": sum(d["deterministic"] or (d["ok"] == d["runs"] and d["unstable_bbox"] == "sub-tolerance")
                                     for d in ds),
             "deterministic_findings": sum(d["ok"] == d["runs"] and d["distinct_findings"] == 1 for d in ds),
             "unstable": [f"{d['case']} ({d['distinct_png']} variants, bbox {d['unstable_bbox']})"
                          for d in ds if not d["deterministic"]]}
            for (e, p, m), ds in sorted(g.items())]


def ablation(det: list[dict]) -> list[dict]:
    return [{"engine": d["engine"], "case": d["case"], "mode": d["mode"], "runs": d["runs"],
             "distinct_png": d["distinct_png"], "bbox": d["unstable_bbox"]}
            for d in det if d["phase"] == "ablation"]


def thresholds(s: dict) -> list[dict]:
    after = [d for d in s["determinism"] if d["mode"] == "full" and d["phase"] in ("det", "pairs")]
    det_rate = _pct(sum(d["deterministic_png"] for d in after), sum(d["cases"] for d in after))
    rows = [("Servo recall (of bugs Chromium detects)", "servo_recall", s["servo_recall_vs_chromium"], False),
            ("Servo false positives (of clean cases)", "servo_fp", s["fp"]["servo"], True),
            ("Servo diff localizes the bug (of bug cases)", "servo_localization", s["localization"]["servo"], False),
            ("Deterministic output after stabilization, exact pixels (both engines, P0 + P0.5 fixtures; superseded, see below)", "determinism", det_rate, False)]
    return [{"metric": name, "threshold": ("<= " if low else ">= ") + f"{THRESHOLDS[k]:.0%}", "actual": v,
             "met": v is not None and (v <= THRESHOLDS[k] if low else v >= THRESHOLDS[k])} for name, k, v, low in rows]


# ---- markdown ---------------------------------------------------------------------------------
def _p(v) -> str:
    return "n/a" if v is None else f"{v:.0%}" if v in (0, 1) else f"{v:.1%}"


def block_thresholds(s: dict) -> list[str]:
    out = ["| Metric (proposed threshold) | Threshold | Result | Met |", "|---|---|---|---|"]
    out += [f"| {t['metric']} | {t['threshold']} | {_p(t['actual'])} | {'yes' if t['met'] else '**no**'} |"
            for t in s["thresholds"]]
    return out


def _recall(s: dict, engine: str) -> str:
    """Headline recall cell: A (lenient) first, B and C beside it (owner decision Q3)."""
    lv, n = s["recall_levels"][engine], s["n_bug_cases"]
    return f"**A {lv['lenient']}/{n}** (B {lv['element']}/{n}, C {lv['strict']}/{n})"


def block_headline(s: dict) -> list[str]:
    t, a = s["timing"], s["agreement"]["new"]
    return [
        f"| | Servo | Chromium |", "|---|---|---|",
        f"| Recall, {s['n_bug_cases']} bug cases: **A** lenient (bug type, target id on the finding's or related element or their ancestors, every run), "
        f"with **B** element or ancestor and **C** strict `#target` beside it (match table) | {_recall(s, 'servo')} | {_recall(s, 'chromium')} |",
        f"| False positives, {s['n_clean_cases']} clean cases | {_p(s['fp']['servo'])} | {_p(s['fp']['chromium'])} |",
        f"| Localization (same-engine diff touches the bug), {s['n_bug_cases']} bug cases | {_p(s['localization']['servo'])} | {_p(s['localization']['chromium'])} |",
        f"| Warm check time (before + after + detector + diff), median / p90 | {t['servo']['check_median_ms']} / {t['servo']['check_p90_ms']} ms | {t['chromium']['check_median_ms']} / {t['chromium']['check_p90_ms']} ms |",
        f"| Warm time to findings (same, excluding post-capture teardown; see Method, engine differences item 8), median / p90 | {t['servo']['ttf_median_ms']} / {t['servo']['ttf_p90_ms']} ms | {t['chromium']['ttf_median_ms']} / {t['chromium']['ttf_p90_ms']} ms |",
        f"| Detector run time in the page (pair renders), median / p90 | {t['servo']['detector_median_ms']} / {t['servo']['detector_p90_ms']} ms | {t['chromium']['detector_median_ms']} / {t['chromium']['detector_p90_ms']} ms |",
        "",
        f"Finding-by-finding agreement on the new findings (run 0, all {s['n_bug_cases'] + s['n_clean_cases']} cases): {a['match']} match, "
        f"{a['servo_only']} Servo-only, {a['chromium_only']} Chromium-only. "
        f"On every `after` finding (including pre-existing ones): {s['agreement']['after']['match']} match, "
        f"{s['agreement']['after']['servo_only']} Servo-only, {s['agreement']['after']['chromium_only']} Chromium-only.",
        "",
        f"- Bugs Chromium itself misses: {_list(s['chromium_misses'])}",
        f"- Chromium-detected bugs Servo misses: {_list(s['servo_misses_vs_chromium'])}",
        f"- Bugs only Servo detects: {_list(s['servo_only_hits'])}",
        f"- Clean cases with a new finding: Servo {_list(s['fp_cases']['servo'])}; Chromium {_list(s['fp_cases']['chromium'])}",
        f"- Hits that fire in some runs only: Servo {_list(s['unstable_hits']['servo'])}; Chromium {_list(s['unstable_hits']['chromium'])}",
        f"- Localization misses: Servo {_list(s['localization_misses']['servo'])}; Chromium {_list(s['localization_misses']['chromium'])}",
    ]


def _list(xs: list[str]) -> str:
    return ", ".join(f"`{x}`" for x in xs) if xs else "none"


def block_per_type(s: dict) -> list[str]:
    out = ["| Type | Cases | Recall Servo | Recall Chromium | Servo of Chromium hits | FP Servo | FP Chromium "
           "| Agreement match / Servo-only / Chromium-only | Localized Servo | Localized Chromium |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in s["per_type"]:
        n = r["cases"]
        if r["kind"] == "bug":
            cells = [f"{r['servo_hits']}/{n}", f"{r['chromium_hits']}/{n}", r["servo_of_chromium"], "", "",
                     f"{r['match']} / {r['servo_only']} / {r['chromium_only']}", f"{r['servo_loc']}/{n}", f"{r['chromium_loc']}/{n}"]
        else:
            cells = ["", "", "", f"{r['servo_fp']}/{n}", f"{r['chromium_fp']}/{n}",
                     f"{r['match']} / {r['servo_only']} / {r['chromium_only']}", "", ""]
        out.append(f"| {r['label']} ({r['kind']}) | {n} | " + " | ".join(cells) + " |")
    return out


def block_match(s: dict) -> list[str]:
    out = ["| Type | Cases | Lenient (headline rule) Servo / Chromium | Element or its ancestor Servo / Chromium "
           "| Element itself (strict) Servo / Chromium |", "|---|---|---|---|---|"]
    rows = [r for r in s["per_type"] if r["kind"] == "bug"]
    tot = {k: sum(r[k] for r in rows) for k in ("servo_hits", "chromium_hits", "servo_element", "chromium_element",
                                                "servo_strict", "chromium_strict", "cases")}
    for r in rows + [{**tot, "label": "**all bug types**"}]:
        n = r["cases"]
        out.append(f"| {r['label']} | {n} | {r['servo_hits']}/{n} / {r['chromium_hits']}/{n} | "
                   f"{r['servo_element']}/{n} / {r['chromium_element']}/{n} | {r['servo_strict']}/{n} / {r['chromium_strict']}/{n} |")
    return out


def block_determinism(s: dict) -> list[str]:
    out = ["| Engine | Fixture set | Stabilization | Cases | Pixel-identical over all runs | PNG file bytes identical too (P0 rule) | Identical within the P0 diff tolerance (no channel moves > 25) | Detector output identical |",
           "|---|---|---|---|---|---|---|---|"]
    names = {"det": "P0 pages, re-measured in P0.5 ({n} page x viewport)",
             "pairs": "P0.5 pairs ({n} renders: case x before/after)"}
    for d in s["determinism"]:
        if d["phase"] == "ablation":
            continue
        out.append(f"| {d['engine']} | {names[d['phase']].format(n=d['cases'])} | {d['mode']} | {d['cases']} | "
                   f"{d['deterministic_png']}/{d['cases']} ({_p(_pct(d['deterministic_png'], d['cases']))}) | "
                   f"{d['deterministic_png_and_file']}/{d['cases']} | "
                   f"{d['within_tolerance']}/{d['cases']} | "
                   f"{d['deterministic_findings']}/{d['cases']} |")
    unstable = [f"{d['engine']} {d['phase']}/{d['mode']}: {u}" for d in s["determinism"]
                if d["phase"] != "ablation" for u in d["unstable"]]
    out += ["", "Unstable cases (distinct images over the runs, bounding box x,y,w,h of the changing pixels):", ""]
    out += [f"- {u}" for u in unstable] or ["- none"]
    return out


def block_ablation(s: dict) -> list[str]:
    modes = list(ABLATIONS)
    cells = defaultdict(dict)
    for a in s["ablation"]:
        cells[(a["engine"], a["case"])][a["mode"]] = a["distinct_png"]
    out = ["| Engine | Page | " + " | ".join(f"`{m}`" for m in modes) + " |", "|---|---|" + "---|" * len(modes)]
    out += [f"| {e} | {c} | " + " | ".join(str(v.get(m, "")) for m in modes) + " |" for (e, c), v in sorted(cells.items())]
    return out + ["", "Cells = distinct screenshots over the runs (1 = deterministic)."]


def block_failures(s: dict) -> list[str]:
    assets = s.get("assets", [])
    if not assets:
        return ["No failure cases."]
    return [f"- **{a['why']}**, `{a['case']}`: ![{a['case']}]({a['path']})" for a in assets]


BLOCKS = {"thresholds": block_thresholds, "headline": block_headline, "per_type": block_per_type, "match": block_match,
          "determinism": block_determinism, "ablation": block_ablation, "failures": block_failures}


def to_markdown(s: dict) -> str:
    parts = [f"# P0.5 summary (generated)\n\nRuns per case: {s['runs']}. Environment: see run_meta.json.\n"]
    for name, fn in BLOCKS.items():
        if name != "failures":
            parts.append(f"## {name}\n\n" + "\n".join(fn(s)) + "\n")
    return "\n".join(parts)


def sync_doc(doc: pathlib.Path, s: dict) -> None:
    text = doc.read_text()
    for name, fn in BLOCKS.items():
        pat = re.compile(rf"(<!-- p0_5:{name} -->\n).*?(<!-- /p0_5:{name} -->)", re.DOTALL)
        if not pat.search(text):
            raise ValueError(f"{doc.name}: missing <!-- p0_5:{name} --> block")
        text = pat.sub(lambda m: m.group(1) + "\n".join(fn(s)) + "\n" + m.group(2), text)
    doc.write_text(text)


# ---- failure images ---------------------------------------------------------------------------
def failure_assets(run, cases: list[dict]) -> list[dict]:
    by = {(c["engine"], c["case"]): c for c in cases}
    todo = []
    for c in cases:
        e, k = c["engine"], c["case"]
        other = by[("chromium" if e == "servo" else "servo", k)]
        if c["kind"] == "clean" and c["fp"]:
            todo.append((k, f"{e} false positive ({c['new_types']})"))
        elif c["kind"] == "bug" and e == "servo" and other["hit"] and not c["hit"]:
            todo.append((k, "Servo misses a Chromium-detected bug"))
        elif c["kind"] == "bug" and e == "chromium" and not c["hit"]:
            todo.append((k, "Chromium misses the bug"))
        elif c["kind"] == "bug" and c["localized"] is not True:
            todo.append((k, f"{e} diff does not localize the bug"))
    for old in ASSETS.glob("*.jpg"):
        old.unlink()
    out, seen = [], set()
    for k, why in todo:
        if (k, why) in seen or len(out) >= MAX_ASSETS:
            continue
        seen.add((k, why))
        out.append({"case": k, "why": why, "path": sheet(run, k, why)})
    return out


def sheet(run, case: str, why: str) -> str:
    """2x2 sheet: rows Servo / Chromium, columns before / after, target rect outlined in red."""
    pair = run.pairs[case.split("@")[0]]
    tiles = []
    for e in ENGINES:
        for v in ("before", "after"):
            img = Image.fromarray(load_rgb(run.png(e, case, v, 0)))
            det = run.detector(e, case, v, 0)
            r = (det or {}).get("probes", {}).get(f"#{pair['target']}") if pair.get("target") else None
            if r:
                ImageDraw.Draw(img).rectangle([r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"]], outline=(220, 0, 0), width=3)
            tiles.append((f"{e} {v}", img))
    width = 300 if tiles[0][1].width >= 800 else 180
    scaled = [(lbl, im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)) for lbl, im in tiles]
    canvas = Image.new("RGB", (width * 4 + 24, max(im.height for _, im in scaled) + 46), "white")
    d = ImageDraw.Draw(canvas)
    d.text((4, 4), f"{case}: {why}", fill=(30, 30, 30))
    for i, (lbl, im) in enumerate(scaled):
        x = i * (width + 8)
        d.text((x + 4, 24), lbl, fill=(30, 30, 30))
        canvas.paste(im, (x, 42))
    ASSETS.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^a-z0-9_-]+", "_", f"{case}_{why.split()[0]}_{why.split()[1]}".lower()) + ".jpg"
    canvas.save(ASSETS / name, quality=80, optimize=True)  # fresh image: no EXIF / metadata
    return f"p0_5-assets/{name}"
