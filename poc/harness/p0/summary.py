"""Threshold evaluation and markdown tables from the per-case aggregate."""
from __future__ import annotations

import statistics
from collections import defaultdict

PASS_OUTCOMES = {"success", "js_error"}  # rendered content; JS errors are reported but not a blank/crash
THRESHOLDS = {"success_rate": 0.80, "diff_share": 0.70, "memory_ratio": 0.50, "cold_ratio": 0.50, "determinism": 1.0}


def _med(xs):
    xs = [float(x) for x in xs if x not in (None, "")]
    return statistics.median(xs) if xs else None


def _ratio(a, b):
    return a / b if a is not None and b else None


def summarize(cases: list[dict], rows: list[dict], tput: list[dict], driver_ms: float | None = None) -> dict:
    n = len(cases)
    s_ok = [c for c in cases if c["servo_outcome"] in PASS_OUTCOMES]
    c_ok = [c for c in cases if c["chromium_outcome"] in PASS_OUTCOMES]
    diff_ok = [c for c in cases if c["diff_le_2pct"]]
    det = [c for c in s_ok if c["servo_deterministic"]]
    mem = {e: _med([c[f"{e}_cold_rss_mb"] for c in cases]) for e in ("servo", "chromium")}
    cold = {e: _med([c[f"{e}_cold_ms"] for c in cases]) for e in ("servo", "chromium")}
    warm = {e: _med([c[f"{e}_warm_native_ms"] for c in cases]) for e in ("servo", "chromium")}
    warm_settled = {e: _med([c[f"{e}_warm_settled_ms"] for c in cases]) for e in ("servo", "chromium")}
    warm_rss = {e: _med([c[f"{e}_warm_rss_mb"] for c in cases]) for e in ("servo", "chromium")}
    thresholds = [
        _t("Render success (no blank/crash/timeout)", ">= 80% of cases", len(s_ok) / n, THRESHOLDS["success_rate"],
           f"{len(s_ok)}/{n} = {len(s_ok) / n:.1%} (Chromium {len(c_ok)}/{n})"),
        _t("Visual diff ratio <= 2% vs Chromium", ">= 70% of cases", len(diff_ok) / n, THRESHOLDS["diff_share"],
           f"{len(diff_ok)}/{n} = {len(diff_ok) / n:.1%}"),
        _t("Peak memory vs Chromium (median per-page, cold)", "<= 50%", _ratio(mem["servo"], mem["chromium"]),
           THRESHOLDS["memory_ratio"], f"{mem['servo']} MB vs {mem['chromium']} MB = {_pct(mem['servo'], mem['chromium'])}", lower=True),
        _t("Cold start vs Chromium (median, process start -> PNG)", "<= 50%", _ratio(cold["servo"], cold["chromium"]),
           THRESHOLDS["cold_ratio"], f"{_r(cold['servo'])} ms vs {_r(cold['chromium'])} ms = {_pct(cold['servo'], cold['chromium'])}", lower=True),
        _t("Deterministic output (10 warm runs, identical pixels)", "100% of successful cases",
           len(det) / len(s_ok) if s_ok else None, THRESHOLDS["determinism"], f"{len(det)}/{len(s_ok)}"),
    ]
    return {
        "cases": n, "thresholds": thresholds,
        "medians": {"cold_ms": cold, "warm_native_ms": warm, "warm_settled_ms": warm_settled,
                    "cold_rss_mb": mem, "warm_rss_mb": warm_rss},
        "playwright_driver_start_ms": driver_ms,
        "diff_1px_le_2pct": sum(1 for c in cases if c.get("diff_ratio_1px") is not None and c["diff_ratio_1px"] <= 0.02),
        "cold_ratio_incl_driver": _ratio(cold["servo"], cold["chromium"] + driver_ms) if driver_ms and cold["chromium"] else None,
        "cold_failures": {e: _cold_failures(cases, e) for e in ("servo", "chromium")},
        "chromium_deterministic": f"{sum(1 for c in c_ok if c['chromium_deterministic'])}/{len(c_ok)}",
        "categories": _categories(cases), "throughput": tput, "ready": _ready(cases, rows),
        "failures": [c for c in cases if c["servo_outcome"] not in PASS_OUTCOMES or not c["diff_le_2pct"]],
    }


def _cold_failures(cases, e):
    """Outcome uses warm run 0; cold runs are separate processes, so their crashes are counted here."""
    failed = total = 0
    bad = []
    for c in cases:
        f, t = (int(x) for x in str(c[f"{e}_cold_failed_runs"]).split("/"))
        failed, total = failed + f, total + t
        if f:
            bad.append(c["case"])
    return {"failed": failed, "runs": total, "cases": bad}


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
    out = []
    for cat, cs in groups.items():
        out.append({
            "category": cat, "cases": len(cs),
            "servo_success": sum(c["servo_outcome"] in PASS_OUTCOMES for c in cs),
            "chromium_success": sum(c["chromium_outcome"] in PASS_OUTCOMES for c in cs),
            "diff_le_2pct": sum(bool(c["diff_le_2pct"]) for c in cs),
            "median_diff": _med([c["diff_ratio"] for c in cs]),
            "median_diff_1px": _med([c.get("diff_ratio_1px") for c in cs]), "median_ssim": _med([c["ssim"] for c in cs]),
            "servo_deterministic": sum(bool(c["servo_deterministic"]) for c in cs),
            "servo_ready_wrong": sum(int(c["servo_ready_wrong_runs"]) for c in cs),
            "chromium_ready_wrong": sum(int(c["chromium_ready_wrong_runs"]) for c in cs),
        })
    return out


def _ready(cases, rows):
    out = {}
    for e in ("servo", "chromium"):
        warm = [r for r in rows if r["engine"] == e and r["phase"] == "warm" and r["status"] == "ok"]
        out[e] = {"runs": len(warm),
                  "wrong_runs": sum(int(c[f"{e}_ready_wrong_runs"]) for c in cases),
                  "marker_missing_runs": sum(int(c[f"{e}_marker_missing_runs"]) for c in cases),
                  "marker_not_set_at_native": sum(1 for r in warm if r["marker_at_native"] != "True")}
    return out


def _fmt(v, nd=3):
    return "—" if v in (None, "") else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def to_markdown(s: dict, cases: list[dict]) -> str:
    L = ["# P0 results summary (generated)", "", "## Thresholds", "",
         "| Criterion | Target | Actual | Met |", "|---|---|---|---|"]
    for t in s["thresholds"]:
        L.append(f"| {t['name']} | {t['target']} | {t['actual']} | {'—' if t['met'] is None else ('yes' if t['met'] else 'no')} |")
    if s.get("cold_ratio_incl_driver") is not None:
        L += ["", f"Sensitivity: Chromium cold above starts after the Playwright driver is up. Adding the median driver start "
                  f"({s['playwright_driver_start_ms']:.0f} ms) gives Servo/Chromium cold = {s['cold_ratio_incl_driver']:.0%}."]
    for e, cf in s["cold_failures"].items():
        L += ["", f"{e} cold runs that failed (crash/timeout, each a fresh process; not part of the outcome above): "
                  f"{cf['failed']}/{cf['runs']}" + (f" — {', '.join(cf['cases'])}" if cf["cases"] else "")]
    L += ["", f"Chromium deterministic (same rule): {s['chromium_deterministic']}",
          "", f"Sensitivity: with a ±1 px placement tolerance (supplementary, not the threshold metric), "
              f"{s['diff_1px_le_2pct']}/{s['cases']} cases are <= 2% different."]
    m = s["medians"]
    L += ["", "## Medians across cases", "", "| Metric | Servo | Chromium |", "|---|---|---|"]
    for k, label in (("cold_ms", "Cold: process start -> PNG (ms)"), ("warm_native_ms", "Warm: native ready -> PNG (ms)"),
                     ("warm_settled_ms", "Warm: app-ready marker + 300 ms settle -> PNG (ms)"),
                     ("cold_rss_mb", "Peak RSS, cold single page (MB)"), ("warm_rss_mb", "Peak RSS during a warm render (MB)")):
        L.append(f"| {label} | {_fmt(m[k]['servo'], 1)} | {_fmt(m[k]['chromium'], 1)} |")
    L += ["", "## Per category", "", "| Category | Cases | Servo success | Chromium success | Diff <= 2% | Median diff | Median diff ±1px | Median SSIM | Servo deterministic | Ready wrong (Servo / Chromium runs) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for c in s["categories"]:
        L.append(f"| {c['category']} | {c['cases']} | {c['servo_success']} | {c['chromium_success']} | {c['diff_le_2pct']} | {_fmt(c['median_diff'], 4)} | {_fmt(c['median_diff_1px'], 4)} | {_fmt(c['median_ssim'], 3)} | {c['servo_deterministic']} | {c['servo_ready_wrong']} / {c['chromium_ready_wrong']} |")
    L += ["", "## Throughput", "", "| Engine | Parallel | Renders | Failures | Wall (s) | Pages/min | Peak RSS (MB) |", "|---|---|---|---|---|---|---|"]
    for t in s["throughput"]:
        L.append(f"| {t['engine']} | {t['parallel']} | {t['renders']} | {t['failures']} | {t['wall_s']} | {t['pages_per_min']} | {int(t['peak_rss_bytes']) / 2**20:.0f} |")
    r = s["ready"]
    L += ["", "## Ready detection", "", "| Engine | Warm runs | Native capture != settled capture (or marker missing) | Marker never seen | Marker not yet set at native capture |", "|---|---|---|---|---|"]
    for e in ("servo", "chromium"):
        L.append(f"| {e} | {r[e]['runs']} | {r[e]['wrong_runs']} | {r[e]['marker_missing_runs']} | {r[e]['marker_not_set_at_native']} |")
    L += ["", "## Per case", "", "| Case | Servo | Chromium | Diff | Diff ±1px | SSIM | Servo det. | Servo cold ms | Chromium cold ms | Servo RSS MB | Chromium RSS MB | Image |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in cases:
        L.append(f"| {c['case']} | {c['servo_outcome']} | {c['chromium_outcome']} | {_fmt(c['diff_ratio'], 4)} | {_fmt(c['diff_ratio_1px'], 4)} | {_fmt(c['ssim'], 3)} | {c['servo_deterministic']} | {_fmt(c['servo_cold_ms'], 0)} | {_fmt(c['chromium_cold_ms'], 0)} | {_fmt(c['servo_cold_rss_mb'], 1)} | {_fmt(c['chromium_cold_rss_mb'], 1)} | {('[img](../../docs/' + c['asset'] + ')') if c['asset'] else '—'} |")
    return "\n".join(L) + "\n"
