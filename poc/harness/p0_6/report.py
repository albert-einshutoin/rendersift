"""P0.6 summary.md tables from summary.json (docs/p0_6-teardown.md quotes these numbers)."""
from __future__ import annotations


def _v(x, unit: str = "") -> str:
    return "-" if x is None or x == "" else f"{x}{unit}"


def _ms(a, b) -> str:
    return f"{_v(a)} / {_v(b)}"


def variants_table(s: dict) -> list[str]:
    p = s["p0_5"]["timing"]
    lines = [
        "| label | renders ok | recall L / E / S | FP | loc. | case diffs vs P0.5 / vs 200 ms | finding-row diffs vs P0.5 / vs 200 ms "
        "| det. within tol. (exact) | max drift: runs / vs P0.5 | to findings med / p90 (ms) | to findings incl. queue wait | "
        "to job end med / p90 | teardown med / max | sequential findings identical | parallel renders not ok or with other finding keys x1 / x4 / x8 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        f"| P0.5 Servo (old) | 600/600 | 40 / 36 / 28 of 40 | 0/20 | 38/40 | - | - | 120 (111) | ≤25 / - "
        f"| {_ms(p['servo']['ttf_median_ms'], p['servo']['ttf_p90_ms'])} | - "
        f"| {_ms(p['servo']['check_median_ms'], p['servo']['check_p90_ms'])} | 200 / - | - | - |",
        f"| P0.5 Chromium (old) | 600/600 | - | - | - | - | - | 120 (120) | - "
        f"| {_ms(p['chromium']['ttf_median_ms'], p['chromium']['ttf_p90_ms'])} | - "
        f"| {_ms(p['chromium']['check_median_ms'], p['chromium']['check_p90_ms'])} | - | - | - |",
    ]
    for v in s["variants"]:
        servo = v["engine"] == "servo"
        lines.append(
            f"| {v['label']} | {v['renders'] - v['not_ok']}/{v['renders']} "
            f"| {v['recall_lenient']} / {v['recall_element']} / {v['recall_strict']} of {v['bug_cases']} "
            f"| {v['fp']}/{v['clean_cases']} | {v['localized']}/{v['bug_cases']} "
            f"| {v['case_diffs_vs_p0_5']} / {_v(v['case_diffs_vs_baseline'] if servo and v['label'] != s['baseline'] else None)} "
            f"| {v['finding_diffs_vs_p0_5']} / {_v(v['finding_diffs_vs_baseline'] if servo and v['label'] != s['baseline'] else None)} "
            f"| {v['det_within_tolerance']}/{v['det_cases']} ({v['det_exact']}) "
            f"| {_v(v['max_drift'])} / {_v(v['max_drift_vs_p0_5'])} "
            f"| {_ms(v['ttf_median_ms'], v['ttf_p90_ms'])} | {_ms(v['ttf_harness_median_ms'], v['ttf_harness_p90_ms'])} "
            f"| {_ms(v['job_end_median_ms'], v['job_end_p90_ms'])} | {_ms(v['teardown_median_ms'], v['teardown_max_ms'])} "
            f"| {'yes' if v['seq_identical'] else ('n/a' if not servo else 'NO')} "
            f"| {' / '.join(_v(v.get(f'tput_x{n}_bad')) for n in (1, 4, 8))} |")
    return lines


def rss_table(s: dict) -> list[str]:
    lines = ["| label | jobs | peak RSS (sampled) | after job 1 | 50 | 200 | 400 | last | growth job 50→last "
             "| slope / 100 jobs (job ≥ 50) | threads first / last / max |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in s["rss"]:
        lines.append(f"| {r['label']} | {r['jobs']} | {_v(r['peak_rss_mib'], ' MiB')} | {_v(r['rss_job1_mib'])} "
                     f"| {_v(r['rss_job50_mib'])} | {_v(r['rss_job200_mib'])} | {_v(r['rss_job400_mib'])} "
                     f"| {_v(r['rss_last_mib'])} (job {_v(r['last_job'])}) | {_v(r['growth_from_job50_mib'], ' MiB')} "
                     f"| {_v(r['slope_mib_per_100_jobs'], ' MiB')} | {_v(r['threads_first'])} / {_v(r['threads_last'])} "
                     f"/ {_v(r['threads_max'])} |")
    return lines + ["", "RSS columns are MiB, read right after each job (Servo: the servo-render process; "
                        "Chromium: all browser processes)."]


def tput_table(s: dict) -> list[str]:
    if not s["throughput"]:
        return ["(throughput phase not run)"]
    lines = ["| label | parallel | renders x reps | failures | renders/min (median; each rep) | vs Chromium | peak RSS "
             "| finding keys differ | output differs (rect etc.) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in s["throughput"]:
        lines.append(f"| {r['label']} | {r['parallel']} | {r['renders']} x {r['reps']} | {r['failures']} "
                     f"| {r['pages_per_min']} ({r['pages_per_min_reps']}) | {_v(r['vs_chromium'], 'x')} "
                     f"| {int(r['peak_rss_bytes']) / 2**20:.0f} MiB | {r['keys_differ']} | {r['output_differs']} |")
    mm = s["tput_mismatch"]
    lines += ["", "'finding keys differ' = a parallel render whose (type, selector) set matches none of that label's "
              "sequential runs; 'output differs' = full detector output (incl. rects) matches none. "
              "Not ok or keys differ: " + ("; ".join(f"{k}: {', '.join(v[:6])}" for k, v in mm.items()) if mm else "none") + "."]
    return lines


def control_table(s: dict) -> list[str]:
    if not s.get("control"):
        return ["(control not run: make p0_6-control)"]
    lines = ["| label | parallel | renders x reps | renders/min (median; each rep) | finding keys differ | not ok |",
             "|---|---|---|---|---|---|"]
    for r in s["control"]:
        lines.append(f"| {r['label']} | {r['parallel']} | {r['renders']} x {r['reps']} | {r['pages_per_min']} "
                     f"({r['pages_per_min_reps']}) | {r['keys_differ']} | {r['not_ok']} |")
    return lines


def diag_table(s: dict) -> list[str]:
    if not s["diag"]:
        return ["(diag phase not run)"]
    lines = ["| mode | jobs | not ok | live documents when the next job starts (count of jobs) |", "|---|---|---|---|"]
    for k, d in s["diag"].items():
        lines.append(f"| {k} | {d['jobs']} | {d['not_ok']} | "
                     + ", ".join(f"{n} doc(s): {c}" for n, c in d["docs_at_start"].items()) + " |")
    return lines


def to_markdown(s: dict) -> str:
    m = s["meta"]
    signals = {v["label"]: v["signals"] for v in s["variants"] if v["signals"]}
    waits = {v["label"]: _ms(v["wait_median_ms"], v["wait_p90_ms"]) for v in s["variants"] if v["engine"] == "servo"}
    out = [
        "# P0.6 summary (generated by p0_6.analyze)", "",
        f"Runs per label: {m['runs']} x {m['pairs']} pairs x {len(m['viewports'])} viewports x before/after, "
        f"one process per label{' (QUICK)' if m['quick'] else ''}. Labels in run order: {', '.join(m['seq_labels'])}. "
        f"Bench wall clock {m.get('bench_wall_s', '-')} s.", "",
        "## Variants", "", *variants_table(s), "",
        f"Sequential findings identical = every render ok, case verdicts and new-finding rows identical to P0.5, all "
        f"renders deterministic within tolerance (max channel drift ≤ {s['drift_tolerance']}/255 across runs and one "
        "findings hash). The last column counts throughput renders (main run + control) that failed or whose finding "
        "keys match none of the label's sequential runs. 'to findings' uses the P0.5 definition (servo-render's own clock, start → "
        "detector output); 'incl. queue wait' adds the time each job waited before servo-render picked it up "
        "(nonzero in `deferred`, where the previous job's 200 ms spin runs then). Job end = harness wall clock, "
        "before + after + diff.", "",
        f"Queue wait per job, median / p90 ms: {', '.join(f'{k} {v}' for k, v in waits.items())}.", "",
        f"Signal outcomes: {signals or 'n/a'}.", "",
        "P0.5's own run-to-run drift under the same criterion (stabilization `full`): "
        + "; ".join(f"{d['engine']} {d['phase']} {d['within']}/{d['cases']} within {s['drift_tolerance']}/255, max "
                    f"{d['max_drift']}{' (' + d['case'] + ')' if d['case'] else ''}" for d in s["p0_5_drift"]) + ".", "",
        "## RSS over the sequential run", "", *rss_table(s), "",
        "## Throughput", "", *tput_table(s), "",
        "## 8-parallel control (extra reps, same seq reference)", "", *control_table(s), "",
        "## Live documents at job start (diag)", "", *diag_table(s), "",
    ]
    return "\n".join(out)
