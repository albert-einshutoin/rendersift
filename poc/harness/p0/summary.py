"""Threshold evaluation and markdown blocks from the per-case aggregate.

Every number in docs/p0-feasibility.md that comes from the data is written by `sync_doc`, which replaces the
`<!-- p0:NAME -->` ... `<!-- /p0:NAME -->` regions with the blocks below. Do not hand-edit inside them.
"""
from __future__ import annotations

import pathlib
import re
import statistics
from collections import defaultdict

ENGINES = ("servo", "chromium")
PASS_OUTCOMES = {"success", "js_error"}  # rendered content; JS errors are reported but not a blank/crash
THRESHOLDS = {"success_rate": 0.80, "diff_share": 0.70, "memory_ratio": 0.50, "cold_ratio": 0.50, "determinism": 1.0}
DIFF_LIMIT = 0.02
PIXEL_TOLERANCE = 25


def _med(xs):
    xs = [float(x) for x in xs if x not in (None, "")]
    return statistics.median(xs) if xs else None


def _ratio(a, b):
    return a / b if a is not None and b else None


def _short(case: str) -> str:
    """'b01-overflow@1280x800' -> 'b01 @1280'."""
    page, vp = case.split("@")
    return f"{page.split('-')[0]} @{vp.split('x')[0]}"


# ---- computation -------------------------------------------------------------------------------------

def summarize(cases: list[dict], rows: list[dict], tput: list[dict], driver_ms: float | None = None, *,
              n_warm: int = 0, cold_runs: int = 0, annotations: dict | None = None,
              superseded: dict[str, list[dict]] | None = None) -> dict:
    n = len(cases)
    ok = {e: [c for c in cases if c[f"{e}_outcome"] in PASS_OUTCOMES] for e in ENGINES}
    clean = {e: sum(c[f"{e}_outcome"] == "success" for c in cases) for e in ENGINES}
    diff_ok = [c for c in cases if c["diff_le_2pct"]]
    det = {e: sum(1 for c in ok[e] if c[f"{e}_deterministic"]) for e in ENGINES}
    meds = {k: {e: _med([c[f"{e}_{k}"] for c in cases]) for e in ENGINES}
            for k in ("cold_ms", "warm_native_ms", "warm_settled_ms", "cold_rss_mb", "warm_rss_mb")}
    meds["cold_total_ms"] = {e: _med([r["t_cold_total_ms"] for r in rows if r["engine"] == e and r["phase"] == "cold"
                                      and r["status"] == "ok" and r.get("t_cold_total_ms")]) for e in ENGINES}
    mem, cold = meds["cold_rss_mb"], meds["cold_ms"]
    runs = _run_counts(rows)
    s_ok, c_ok = len(ok["servo"]), len(ok["chromium"])
    thresholds = [
        _t("Render success (no blank/crash/timeout)", ">= 80% of cases", s_ok / n, THRESHOLDS["success_rate"],
           f"{s_ok}/{n} = {s_ok / n:.1%} (Chromium {c_ok}/{n}). Counts `js_error` as success; "
           f"excluding it: Servo {clean['servo']}/{n}, Chromium {clean['chromium']}/{n}. "
           f"Cold runs that produced a PNG: Servo {runs['servo']['cold_ok']}/{runs['servo']['cold']}, "
           f"Chromium {runs['chromium']['cold_ok']}/{runs['chromium']['cold']}"),
        _t(f"Visual diff ratio <= {DIFF_LIMIT:.0%} vs Chromium", ">= 70% of cases", len(diff_ok) / n,
           THRESHOLDS["diff_share"], f"{len(diff_ok)}/{n} = {len(diff_ok) / n:.1%}"),
        _t("Peak memory vs Chromium (median per-page, cold)", "<= 50%", _ratio(mem["servo"], mem["chromium"]),
           THRESHOLDS["memory_ratio"], f"{mem['servo']} MiB vs {mem['chromium']} MiB = {_pct(mem['servo'], mem['chromium'])}",
           lower=True),
        _t("Cold start vs Chromium (median, engine start -> native PNG written)", "<= 50%",
           _ratio(cold["servo"], cold["chromium"]), THRESHOLDS["cold_ratio"],
           f"{_r(cold['servo'])} ms vs {_r(cold['chromium'])} ms = {_pct(cold['servo'], cold['chromium'])}", lower=True),
        _t(f"Deterministic output (all {n_warm} warm runs completed, identical pixels and PNG bytes)",
           "100% of successful cases", det["servo"] / s_ok if s_ok else None, THRESHOLDS["determinism"],
           f"{det['servo']}/{s_ok} (Chromium {det['chromium']}/{c_ok})"),
    ]
    tp8 = {t["engine"]: float(t["pages_per_min"]) for t in tput if str(t["parallel"]) == "8"}
    return {
        "cases": n, "warm_runs": n_warm, "cold_runs": cold_runs, "thresholds": thresholds, "medians": meds,
        "success": {e: {"rendered": len(ok[e]), "excluding_js_error": clean[e]} for e in ENGINES},
        "runs": runs, "playwright_driver_start_ms": driver_ms,
        "diff_le_2pct": len(diff_ok),
        "diff_1px_le_2pct": sum(1 for c in cases if c.get("diff_ratio_1px") is not None and c["diff_ratio_1px"] <= DIFF_LIMIT),
        "cold_ratio": _ratio(cold["servo"], cold["chromium"]),
        "cold_ratio_incl_driver": _ratio(cold["servo"], cold["chromium"] + driver_ms) if driver_ms and cold["chromium"] else None,
        "cold_total_ratio": _ratio(meds["cold_total_ms"]["servo"], meds["cold_total_ms"]["chromium"]),
        "memory": {"cold_ratio": _ratio(mem["servo"], mem["chromium"]),
                   "warm_ratio": _ratio(meds["warm_rss_mb"]["servo"], meds["warm_rss_mb"]["chromium"]),
                   "chromium_over_servo_cold": _ratio(mem["chromium"], mem["servo"]),
                   "chromium_over_servo_warm": _ratio(meds["warm_rss_mb"]["chromium"], meds["warm_rss_mb"]["servo"])},
        "throughput_x8_servo_over_chromium": _ratio(tp8.get("servo"), tp8.get("chromium")),
        "cold_failures": _cold_failures(rows),
        "deterministic": det,
        "nondeterministic": _nondeterministic(cases),
        "categories": _categories(cases), "throughput": tput, "annotations": annotations or {},
        "ready": _ready(cases, rows),
        "cold_history": _cold_history(superseded or {}, rows),
        "failures": [c for c in cases if c["servo_outcome"] not in PASS_OUTCOMES or not c["diff_le_2pct"]],
    }


def _cold_stats(rows: list[dict]) -> dict:
    """Per engine: median across cases of the per-case median ok t_cold_ms, plus failed/total cold runs."""
    out = {}
    for e in ENGINES:
        cold = [r for r in rows if r["engine"] == e and r["phase"] == "cold"]
        if not cold:
            continue
        per_case = defaultdict(list)
        for r in cold:
            if r["status"] == "ok" and r.get("t_cold_ms"):
                per_case[r["case"]].append(float(r["t_cold_ms"]))
        out[e] = {"cold_ms": _med([statistics.median(v) for v in per_case.values()]),
                  "failed": sum(r["status"] != "ok" for r in cold), "runs": len(cold)}
    return out


def _cold_history(superseded: dict[str, list[dict]], rows: list[dict]) -> list[dict]:
    """Superseded cold measurements (poc/results/superseded/*.csv, sorted by name) followed by the current rows.
    An engine missing from a superseded file was not re-measured in that version: its current rows are used."""
    current = _cold_stats(rows)
    out = []
    for name, srows in [*sorted(superseded.items()), ("current", rows)]:
        stats = {**current, **_cold_stats(srows)}
        out.append({"version": name, "engines": stats,
                    "measured": sorted(_cold_stats(srows)),
                    "ratio": _ratio(stats.get("servo", {}).get("cold_ms"), stats.get("chromium", {}).get("cold_ms"))})
    return out


def _run_counts(rows):
    out = {}
    for e in ENGINES:
        mine = [r for r in rows if r["engine"] == e]
        out[e] = {ph + suffix: sum(1 for r in mine if r["phase"] == ph and (not suffix or r["status"] == "ok"))
                  for ph in ("cold", "warm") for suffix in ("", "_ok")}
    return out


def _cold_failures(rows):
    """Case outcome uses warm run 0; cold runs are separate processes, so their failures are listed here."""
    return {e: [{"case": r["case"], "viewport": r["viewport"], "run": int(r["run"]), "status": r["status"],
                 "error": r["error"]}
                for r in rows if r["engine"] == e and r["phase"] == "cold" and r["status"] != "ok"] for e in ENGINES}


def _nondeterministic(cases):
    return {e: [{"case": c["case"], "outcome": c[f"{e}_outcome"], "warm_ok_runs": c[f"{e}_warm_ok_runs"],
                 "distinct": c[f"{e}_distinct_outputs"], "distinct_after_first": c[f"{e}_distinct_after_first"],
                 "max_diff": c[f"{e}_det_max_diff"]}
                for c in cases if not c[f"{e}_deterministic"]] for e in ENGINES}


def _t(name, target, value, limit, actual, lower=False):
    met = None if value is None else (value <= limit if lower else value >= limit)
    return {"name": name, "target": target, "value": value, "actual": actual, "met": met}


def _r(v):
    return None if v is None else round(v)


def _pct(a, b):
    return f"{a / b:.0%}" if a is not None and b else "n/a"


def _categories(cases):
    groups = defaultdict(list)
    for c in cases:
        groups[c["category"]].append(c)
    return [{
        "category": cat, "cases": len(cs),
        "servo_success": sum(c["servo_outcome"] in PASS_OUTCOMES for c in cs),
        "chromium_success": sum(c["chromium_outcome"] in PASS_OUTCOMES for c in cs),
        "diff_le_2pct": sum(bool(c["diff_le_2pct"]) for c in cs),
        "median_diff": _med([c["diff_ratio"] for c in cs]),
        "median_diff_1px": _med([c.get("diff_ratio_1px") for c in cs]), "median_ssim": _med([c["ssim"] for c in cs]),
        "servo_deterministic": sum(bool(c["servo_deterministic"]) for c in cs),
        "chromium_deterministic": sum(bool(c["chromium_deterministic"]) for c in cs),
        "servo_ready_wrong": sum(int(c["servo_ready_wrong_runs"]) for c in cs),
        "chromium_ready_wrong": sum(int(c["chromium_ready_wrong_runs"]) for c in cs),
    } for cat, cs in groups.items()]


def _ready(cases, rows):
    out = {}
    for e in ENGINES:
        warm = [r for r in rows if r["engine"] == e and r["phase"] == "warm" and r["status"] == "ok"]
        out[e] = {"runs": len(warm),
                  "wrong_runs": sum(int(c[f"{e}_ready_wrong_runs"]) for c in cases),
                  "marker_missing_runs": sum(int(c[f"{e}_marker_missing_runs"]) for c in cases),
                  "marker_not_set_at_native": sum(1 for r in warm if r["marker_at_native"] != "True")}
    return out


# ---- markdown blocks ----------------------------------------------------------------------------------

def _fmt(v, nd=3):
    return "—" if v in (None, "") else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def _met(m):
    return "—" if m is None else ("**yes**" if m else "**no**")


def block_thresholds(s: dict) -> list[str]:
    L = ["| Criterion | Target | Actual | Met |", "|---|---|---|---|"]
    L += [f"| {t['name']} | {t['target']} | {t['actual']} | {_met(t['met'])} |" for t in s["thresholds"]]
    L += ["", "Sensitivity checks (none of these is a threshold metric):", ""]
    if s.get("cold_ratio_incl_driver") is not None:
        L.append(f"- **Cold start including the Playwright driver** (median {s['playwright_driver_start_ms']:.0f} ms, "
                 f"added to Chromium only): Servo/Chromium = {_p(s['cold_ratio_incl_driver'])}.")
    if s.get("cold_total_ratio") is not None:
        t = s["medians"]["cold_total_ms"]
        L.append(f"- **Cold start until the engine call returned** (`t_cold_total_ms`: adds the post-PNG page probes, "
                 f"Servo's fixed 200 ms WebView teardown and Chromium's context close): {_r(t['servo'])} ms vs "
                 f"{_r(t['chromium'])} ms = {_p(s['cold_total_ratio'])}.")
    L.append(f"- **Diff with ±1 px tolerance:** {s['diff_1px_le_2pct']}/{s['cases']} cases are <= {DIFF_LIMIT:.0%}.")
    L += ["", *block_cold_failures(s)]
    return L


def block_cold_failures(s: dict) -> list[str]:
    L = [f"Cold runs that failed ({s['cold_runs']} per case, each a fresh engine process; the case outcome above "
         "comes from warm run 0, so these are not in the success row):", ""]
    for e in ENGINES:
        runs, fails = s["runs"][e], s["cold_failures"][e]
        detail = "; ".join(f"{_short(f['case'])} run {f['run']} ({f['status']}: {f['error'].strip()})" for f in fails)
        L.append(f"- **{e}:** {len(fails)}/{runs['cold']}" + (f": {detail}" if detail else ""))
    return L


def block_medians(s: dict) -> list[str]:
    m = s["medians"]
    L = ["| Metric (median across cases) | Servo | Chromium |", "|---|---|---|"]
    for k, label, nd in (("cold_ms", "Cold: engine start → native PNG written (ms)", 0),
                         ("cold_total_ms", "Cold: engine start → engine call returned (ms, median over runs)", 0),
                         ("warm_native_ms", "Warm: native ready → PNG (ms)", 2),
                         ("warm_settled_ms", "Warm: marker + 300 ms settle → PNG (ms)", 0),
                         ("cold_rss_mb", "Peak RSS, cold single page (MiB)", 2),
                         ("warm_rss_mb", "Peak RSS during a warm render (MiB)", 2)):
        L.append(f"| {label} | {_fmt(m[k]['servo'], nd)} | {_fmt(m[k]['chromium'], nd)} |")
    return L


def block_throughput(s: dict) -> list[str]:
    notes = s["annotations"].get("throughput", {})
    L = ["| Engine | Parallel | Renders | Failures | Wall (s) | Pages/min | Peak RSS (MiB) |", "|---|---|---|---|---|---|---|"]
    marks = {}
    for t in s["throughput"]:
        key = f"{t['engine']}/{t['parallel']}"
        mark = ""
        if key in notes:
            mark = " " + "†" * (marks.setdefault(key, len(marks) + 1))
        rss = f"{int(t['peak_rss_bytes']) / 2**20:.0f}"
        L.append(f"| {t['engine']} | {t['parallel']} | {t['renders']} | {t['failures']} | {t['wall_s']} | "
                 f"{t['pages_per_min']} | {('≥ ' + rss) if mark else rss}{mark} |")
    for key, i in marks.items():
        L += ["", f"{'†' * i} {notes[key]}"]
    return L


def block_categories(s: dict) -> list[str]:
    L = ["| Category | Cases | Servo success | Chromium success | Diff ≤ 2% | Median diff | Median diff ±1px | Median SSIM "
         "| Deterministic (Servo / Chromium) | Ready wrong, warm runs (Servo / Chromium) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for c in s["categories"]:
        L.append(f"| {c['category']} | {c['cases']} | {c['servo_success']} | {c['chromium_success']} | {c['diff_le_2pct']} | "
                 f"{_fmt(c['median_diff'], 4)} | {_fmt(c['median_diff_1px'], 4)} | {_fmt(c['median_ssim'], 3)} | "
                 f"{c['servo_deterministic']} / {c['chromium_deterministic']} | {c['servo_ready_wrong']} / {c['chromium_ready_wrong']} |")
    return L


def block_ready(s: dict) -> list[str]:
    r = s["ready"]
    L = ["| Engine | Successful warm runs | Native ≠ settled, or marker missing | Marker never seen | Marker not yet set at native capture |",
         "|---|---|---|---|---|"]
    L += [f"| {e} | {r[e]['runs']} | {r[e]['wrong_runs']} | {r[e]['marker_missing_runs']} | {r[e]['marker_not_set_at_native']} |"
          for e in ENGINES]
    L += ["", f"“Native ≠ settled” means: in that run, at least one pixel of the native capture differs from the settled "
              f"capture by more than {PIXEL_TOLERANCE}/255 in some RGB channel, or the app-ready marker was never seen."]
    return L


def block_determinism(s: dict) -> list[str]:
    L = [f"Rule: a case is deterministic only if all {s['warm_runs']} warm runs completed and their settled PNGs share one "
         "decoded-pixel hash and one file hash. Successful cases that pass: "
         f"Servo {s['deterministic']['servo']}/{s['success']['servo']['rendered']}, "
         f"Chromium {s['deterministic']['chromium']}/{s['success']['chromium']['rendered']}.", ""]
    for e in ENGINES:
        nd = s["nondeterministic"][e]
        items = "; ".join(f"{_short(d['case'])}: {d['warm_ok_runs']} runs ok, {d['distinct']} distinct outputs "
                          f"({d['distinct_after_first']} after run 0), max diff {d['max_diff']:.2%}" for d in nd)
        L.append(f"- **{e}** not deterministic: {items or 'none'}.")
    return L


def block_failures(s: dict) -> list[str]:
    L = ["| Case | Diff | Diff ±1px | SSIM | Servo outcome | Image |", "|---|---|---|---|---|---|"]
    for c in sorted(s["failures"], key=lambda c: (c["page"], c["viewport"])):
        name = c["asset"].rsplit("/", 1)[-1].removesuffix(".jpg") if c["asset"] else ""
        img = f"[{name}]({c['asset']})" if c["asset"] else "—"
        L.append(f"| {_short(c['case'])} | {_fmt(c['diff_ratio'], 3)} | {_fmt(c['diff_ratio_1px'], 3)} | "
                 f"{_fmt(c['ssim'], 2)} | {c['servo_outcome']} | {img} |")
    return L


def _p(v):
    return "n/a" if v is None else f"{v:.2%}"


def _x(v):
    return "n/a" if v is None else f"{v:.2f}×"


def block_key_ratios(s: dict) -> list[str]:
    mem, n = s["memory"], s["cases"]
    cf = {e: len(s["cold_failures"][e]) for e in ENGINES}
    return [
        f"- Visual parity: {s['diff_le_2pct']}/{n} = {_p(s['diff_le_2pct'] / n)} of cases within {DIFF_LIMIT:.0%} "
        f"(target 70%); {s['diff_1px_le_2pct']}/{n} with ±1 px tolerance.",
        f"- Cold start, Servo/Chromium: {_p(s['cold_ratio'])} to native PNG; {_p(s['cold_ratio_incl_driver'])} with the "
        f"Playwright driver added to Chromium; {_p(s['cold_total_ratio'])} until the engine call returned.",
        f"- Memory, Servo/Chromium: {_p(mem['cold_ratio'])} cold, {_p(mem['warm_ratio'])} warm "
        f"(Chromium uses {_x(mem['chromium_over_servo_cold'])} cold and {_x(mem['chromium_over_servo_warm'])} warm).",
        f"- Throughput at ×8, Servo/Chromium: {_x(s['throughput_x8_servo_over_chromium'])}.",
        f"- Cold-run failures: Servo {cf['servo']}/{s['runs']['servo']['cold']}, "
        f"Chromium {cf['chromium']}/{s['runs']['chromium']['cold']}.",
    ]


def block_cold_history(s: dict) -> list[str]:
    out = ["| Version | Servo cold median | Chromium cold median | Servo/Chromium | Servo cold failures | Chromium cold failures |",
           "|---|---|---|---|---|---|"]
    for h in s["cold_history"]:
        cells = []
        for e in ENGINES:
            st = h["engines"].get(e)
            mark = "" if e in h["measured"] or h["version"] == "current" else " (current)"
            cells.append("n/a" if not st or st['cold_ms'] is None else f"{st['cold_ms']:.2f} ms{mark}")
        fails = [f"{h['engines'][e]['failed']}/{h['engines'][e]['runs']}" if e in h["engines"] else "n/a" for e in ENGINES]
        out.append(f"| `{h['version']}` | {cells[0]} | {cells[1]} | {_p(h['ratio'])} | {fails[0]} | {fails[1]} |")
    return out


BLOCKS = {
    "thresholds": block_thresholds, "medians": block_medians, "throughput": block_throughput,
    "categories": block_categories, "ready": block_ready, "determinism": block_determinism,
    "failures": block_failures, "key-ratios": block_key_ratios, "cold-history": block_cold_history,
}


def sync_doc(doc: pathlib.Path, s: dict) -> None:
    """Replace each <!-- p0:NAME --> ... <!-- /p0:NAME --> region in `doc` with the generated block."""
    text = doc.read_text()
    for name, fn in BLOCKS.items():
        pat = re.compile(rf"(<!-- p0:{name} -->\n).*?(<!-- /p0:{name} -->)", re.DOTALL)
        if not pat.search(text):
            raise ValueError(f"{doc.name}: missing <!-- p0:{name} --> block")
        body = "\n".join(fn(s)) + "\n"
        text = pat.sub(lambda m, body=body: m.group(1) + body + m.group(2), text)
    doc.write_text(text)


def to_markdown(s: dict, cases: list[dict]) -> str:
    L = ["# P0 results summary (generated)", "", "## Thresholds", "", *block_thresholds(s),
         "", "## Key ratios", "", *block_key_ratios(s),
         "", "## Medians across cases", "", *block_medians(s),
         "", "## Cold-start history (superseded measurements)", "", *block_cold_history(s),
         "", "## Per category", "", *block_categories(s),
         "", "## Throughput", "", *block_throughput(s),
         "", "## Ready detection", "", *block_ready(s),
         "", "## Determinism", "", *block_determinism(s),
         "", "## Per case", "",
         "| Case | Servo | Chromium | Diff | Diff ±1px | SSIM | Servo det. | Chromium det. | Servo cold ms | Chromium cold ms "
         "| Servo RSS MiB | Chromium RSS MiB | Image |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in cases:
        L.append(f"| {c['case']} | {c['servo_outcome']} | {c['chromium_outcome']} | {_fmt(c['diff_ratio'], 4)} | "
                 f"{_fmt(c['diff_ratio_1px'], 4)} | {_fmt(c['ssim'], 3)} | {c['servo_deterministic']} | "
                 f"{c['chromium_deterministic']} | {_fmt(c['servo_cold_ms'], 0)} | {_fmt(c['chromium_cold_ms'], 0)} | "
                 f"{_fmt(c['servo_cold_rss_mb'], 1)} | {_fmt(c['chromium_cold_rss_mb'], 1)} | "
                 f"{('[img](../../docs/' + c['asset'] + ')') if c['asset'] else '—'} |")
    return "\n".join(L) + "\n"
