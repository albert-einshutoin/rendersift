"""P0.6 summary.md tables from summary.json, and the generated blocks of docs/p0_6-teardown.md."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from p0 import docblocks

# The first P0.5 run's counts that P0.6 compares against. That run's results are in git history (f02b823,
# poc/results/p0_5/) but were replaced in the current tree by the ink-tolerance re-run, and P0.6's
# summary.json["p0_5"] keeps only that run's timing and rates. CI checks out one commit, so these stay literal and
# report_sync does not check them.
P0_5_FIRST_RUN = {"servo": {"levels": (40, 36, 28), "det": (120, 120, 111)},
                  "chromium": {"levels": (40, 36, 28), "det": (120, 120, 120)}}


def _v(x, unit: str = "") -> str:
    return "-" if x is None or x == "" else f"{x}{unit}"


def _ms(a, b) -> str:
    return f"{_v(a)} / {_v(b)}"


def variants_table(s: dict) -> list[str]:
    p = s["p0_5"]["timing"]
    lines = [
        "| label | renders ok | recall L / E / S | FP | loc. | case diffs vs P0.5 / vs 200 ms | finding-row diffs vs P0.5 / vs 200 ms "
        "| det. within tol. (exact) | max drift: runs / vs P0.5 | to findings med / p90 (ms) | to findings incl. queue wait | "
        "to job end med / p90 | teardown med / max | sequential findings identical | parallel renders not ok or with other finding keys x1 / x4 / x8 "
        "| x8 renders missing / adding findings |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        f"| P0.5 Servo (old) | 600/600 | {' / '.join(map(str, P0_5_FIRST_RUN['servo']['levels']))} of 40 | 0/20 | 38/40 "
        f"| - | - | {P0_5_FIRST_RUN['servo']['det'][1]} ({P0_5_FIRST_RUN['servo']['det'][2]}) | ≤25 / - "
        f"| {_ms(p['servo']['ttf_median_ms'], p['servo']['ttf_p90_ms'])} | - "
        f"| {_ms(p['servo']['check_median_ms'], p['servo']['check_p90_ms'])} | 200 / - | - | - | - |",
        f"| P0.5 Chromium (old) | 600/600 | - | - | - | - | - "
        f"| {P0_5_FIRST_RUN['chromium']['det'][1]} ({P0_5_FIRST_RUN['chromium']['det'][2]}) | - "
        f"| {_ms(p['chromium']['ttf_median_ms'], p['chromium']['ttf_p90_ms'])} | - "
        f"| {_ms(p['chromium']['check_median_ms'], p['chromium']['check_p90_ms'])} | - | - | - | - |",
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
            f"| {' / '.join(_v(v.get(f'tput_x{n}_bad')) for n in (1, 4, 8))} | {_v(v.get('tput_x8_missed_extra'))} |")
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


def diffs_table(s: dict) -> list[str]:
    if not s.get("tput_diffs"):
        return ["(no parallel render with other finding keys)"]
    lines = ["| run | label | rep | parallel | render | findings missing | findings added | elements (sequential) |",
             "|---|---|---|---|---|---|---|---|"]
    for d in s["tput_diffs"]:
        lines.append(f"| {d['source']} | {d['label']} | {d['rep']} | {d['parallel']} | {d['case']} | {d['n_missed']} | "
                     f"{d['n_extra']}{' (' + d['extra'] + ')' if d['extra'] else ''} | {d['elements']} ({d['seq_elements']}) |")
    return lines + ["", "Missing = a (type, selector) every sequential run of that label found; added = one none found. "
                        "Elements = the detector's element count; full lists in tput_diffs.csv."]


def recycling_tables(s: dict) -> list[str]:
    if not s.get("recycling"):
        return ["(no label recycled servo-render)"]
    lines = ["| label | recycles | processes | restart (close + start) med / max ms | job carrying the restart med / max ms "
             "| other jobs med ms | RSS per process: first → max MiB |", "|---|---|---|---|---|---|---|"]
    for r in s["recycling"]:
        segs = "; ".join(f"{g['rss_first_mib']} → {g['rss_max_mib']}" for g in r["segments"])
        lines.append(f"| {r['label']} | {r['recycles']} | {r['processes']} | {_ms(r['restart_median_ms'], r['restart_max_ms'])} "
                     f"| {_ms(r['recycle_job_median_ms'], r['recycle_job_max_ms'])} | {_v(r['other_job_median_ms'])} | {segs} |")
    lines += ["", f"RSS right after the job, every 25th job plus each process's first and last job (rss_curve.csv):", "",
              "| label | job | process | RSS MiB |", "|---|---|---|---|"]
    for c in s["rss_curve"]:
        lines.append(f"| {c['label']} | {c['job_index']}{' (restart)' if c['recycled'] == '1' else ''} | {c['process']} "
                     f"| {c['rss_mib']} |")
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


def crash_line(s: dict) -> str:
    servo = [v for v in s["variants"] if v["engine"] == "servo"]
    if "max_retries" not in s["meta"]:  # results from before P0.7 retried nothing and recorded no retry counts
        return ("Sequential crashes (each restarts servo-render with the same --teardown mode): "
                + ", ".join(f"{v['label']} {v.get('crashes', 0)}" for v in servo) + ".")
    return ("Sequential crashes (each restarts servo-render with the same --teardown mode; a job whose process died is "
            f"retried on a fresh one up to {s['meta']['max_retries']} time(s), failed jobs = still crashed after that): "
            + ", ".join(f"{v['label']} {v.get('crashes', 0)} failed, {v.get('crash_retries', 0)} retries "
                        f"({v.get('retried_ok', 0)} jobs ok on retry)" for v in servo) + ".")


def to_markdown(s: dict) -> str:
    m = s["meta"]
    signals = {v["label"]: v["signals"] for v in s["variants"] if v["signals"]}
    waits = {v["label"]: _ms(v["wait_median_ms"], v["wait_p90_ms"]) for v in s["variants"] if v["engine"] == "servo"}
    # Processes per label from the job rows (recycles and crash restarts each start one), not assumed.
    procs = "processes per label (Servo: servo-render processes; Chromium: one browser): " + ", ".join(
        f"{v['label']} {v['processes']}" for v in s["variants"])
    out = [
        "# P0.6 summary (generated by p0_6.analyze)", "",
        f"Runs per label: {m['runs']} x {m['pairs']} pairs x {len(m['viewports'])} viewports x before/after, "
        f"{procs}{' (QUICK)' if m['quick'] else ''}. Labels in run order: {', '.join(m['seq_labels'])}. "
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
        crash_line(s), "",
        "P0.5's own run-to-run drift under the same criterion (stabilization `full`): "
        + "; ".join(f"{d['engine']} {d['phase']} {d['within']}/{d['cases']} within {s['drift_tolerance']}/255, max "
                    f"{d['max_drift']}{' (' + d['case'] + ')' if d['case'] else ''}" for d in s["p0_5_drift"]) + ".", "",
        "## RSS over the sequential run", "", *rss_table(s), "",
        "## Process recycling (sequential)", "", *recycling_tables(s), "",
        "## Throughput", "", *tput_table(s), "",
        "## Parallel renders with other finding keys", "", *diffs_table(s), "",
        "## 8-parallel control (extra reps, same seq reference)", "", *control_table(s), "",
        "## Live documents at job start (diag)", "", *diag_table(s), "",
    ]
    return "\n".join(out)


# ---- docs/p0_6-teardown.md blocks -----------------------------------------------------------------------
# Context `c`: {"main": main summary.json, "default": default_recycle/summary.json, "crashes": crashes.csv rows}.

def _r1(x: float) -> str:
    return str(Decimal(str(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _name(v: dict) -> str:
    return "Chromium" if v["engine"] == "chromium" else f"`{v['label']}`"


def _var(s: dict, label: str) -> dict:
    return next(v for v in s["variants"] if v["label"] == label)


def _tput(s: dict, label: str, parallel: int) -> dict | None:
    return next((r for r in s["throughput"] if r["label"] == label and r["parallel"] == parallel), None)


def _pair(x: str) -> tuple[int, int]:
    a, b = x.split("/")
    return int(a), int(b)


def _x8(s: dict) -> list[dict]:
    """Labels that ran the parallel phase (fixed200_end did not: its x8 count is 0/0)."""
    return [v for v in s["variants"] if _pair(v["tput_x8_bad"])[1] > 0]


def block_x8_keys(c: dict) -> str:
    return ", ".join(f"{_name(v)} {v['tput_x8_bad']}" for v in _x8(c["main"]))


def block_old_vs_new(c: dict) -> list[str]:
    s = c["main"]
    p5, drift = s["p0_5"], {(d["engine"], d["phase"]): d["max_drift"] for d in s["p0_5_drift"]}
    chrome_end = _var(s, "chromium")["job_end_median_ms"]
    out = ["| | renders ok | recall lenient / element-or-ancestor / strict | FP | localization | case / finding-row diffs vs P0.5 "
           "| deterministic within tolerance (exact pixels) | max drift between runs | to findings median / p90 ms "
           "| to job end median / p90 ms |", "|---|---|---|---|---|---|---|---|---|---|"]
    bug, clean = _var(s, s["baseline"])["bug_cases"], _var(s, s["baseline"])["clean_cases"]
    for e, name in (("servo", "P0.5 Servo (old, 200 ms)"), ("chromium", "P0.5 Chromium (old)")):
        f = P0_5_FIRST_RUN[e]
        t = p5["timing"][e]
        out.append(f"| {name} | 600/600 | {' / '.join(map(str, f['levels']))} | {round(p5['fp'][e] * clean)}/{clean} "
                   f"| {round(p5['localization'][e] * bug)}/{bug} | — | {f['det'][0]}/{f['det'][1]} ({f['det'][2]}) "
                   f"| {drift[(e, 'pairs')]} | {_ms(t['ttf_median_ms'], t['ttf_p90_ms'])} "
                   f"| {_ms(t['check_median_ms'], t['check_p90_ms'])} |")
    for v in s["variants"]:
        servo = v["engine"] == "servo"
        ttf = _ms(v["ttf_median_ms"], v["ttf_p90_ms"])
        if servo and (v["wait_median_ms"] or 0) >= 100:  # the previous job's spin runs in this job's queue wait
            ttf += f" ({v['ttf_harness_median_ms']} incl. queue wait)"
        end = _ms(v["job_end_median_ms"], v["job_end_p90_ms"])
        if servo and v["job_end_median_ms"] < chrome_end:
            end = f"**{end}**"
        out.append(f"| {'Chromium (re-run)' if not servo else _name(v)} | {v['renders'] - v['not_ok']}/{v['renders']} "
                   f"| {v['recall_lenient']} / {v['recall_element']} / {v['recall_strict']} | {v['fp']}/{v['clean_cases']} "
                   f"| {v['localized']}/{v['bug_cases']} | {v['case_diffs_vs_p0_5']} / {v['finding_diffs_vs_p0_5']} "
                   f"| {v['det_within_tolerance']}/{v['det_cases']} ({v['det_exact']}) | {v['max_drift']} | {ttf} | {end} |")
    return out


def block_default_restarts(c: dict) -> str:
    r = c["default"]["recycling"][0]
    return f"{r['recycles']} restarts ({r['processes']} processes)"


def block_default_processes(c: dict) -> str:
    v = next(v for v in c["default"]["variants"] if v["label"] == c["default"]["recycling"][0]["label"])
    return f"{v['processes']} processes per {v['renders']} jobs"


def block_job_end(c: dict) -> list[str]:
    s, d, p5 = c["main"], c["default"], c["main"]["p0_5"]["timing"]
    new = d["recycling"][0]["label"]

    def end(summary: dict, label: str, x8: bool = False) -> str:
        v = _var(summary, label)
        out = _ms(v["job_end_median_ms"], v["job_end_p90_ms"])
        t = _tput(summary, label, 8) if x8 else None
        return f"{out} (x8 {t['vs_chromium']:.2f}x)" if t else out

    return ["| Job end, median / p90 ms (x8 throughput vs Chromium) | P0.5 | main study (this report) | default-config run |",
            "|---|---|---|---|",
            f"| Servo, 200 ms (`{s['baseline']}`) | {_ms(p5['servo']['check_median_ms'], p5['servo']['check_p90_ms'])} "
            f"| {end(s, s['baseline'], True)} | {end(d, d['baseline'])} |",
            f"| `signal`, one process | — | {end(s, 'signal', True)} | — |",
            f"| **`signal` + restart every {d['meta']['recycle_every'][new]} jobs (new default)** | — | — | **{end(d, new)}** |",
            f"| Chromium | {_ms(p5['chromium']['check_median_ms'], p5['chromium']['check_p90_ms'])} | {end(s, 'chromium')} "
            f"| {end(d, 'chromium')} |"]


def block_restart_cost(c: dict) -> str:
    r = c["default"]["recycling"][0]
    return (f"close + start median {r['restart_median_ms']} ms (max {r['restart_max_ms']}). The job that carries the restart "
            f"takes {r['recycle_job_median_ms']} ms median (max {r['recycle_job_max_ms']}) against "
            f"{r['other_job_median_ms']} ms for other jobs")


def block_default_rss(c: dict) -> str:
    d = c["default"]
    rss = {r["label"]: r["peak_rss_mib"] for r in d["rss"]}
    r = d["recycling"][0]
    return (f"Peak sampled RSS was {rss[r['label']]} MiB, against {rss[d['baseline']]} MiB for `{d['baseline']}` and "
            f"{rss['chromium']} MiB for Chromium in the same run. Per process, first → highest RSS: "
            + ", ".join(f"{g['rss_first_mib']} → {g['rss_max_mib']}" for g in r["segments"]) + " MiB")


def block_x8_table(c: dict) -> list[str]:
    out = ["| Renders not ok or with other finding keys than that label's sequential runs | x1 | x4 | x8 (main run + control) "
           "| x8: renders missing / adding findings |", "|---|---|---|---|---|"]
    for v in _x8(c["main"]):
        missed, extra = _pair(v["tput_x8_missed_extra"])
        out.append(f"| {_name(v)} | {v['tput_x1_bad']} | {v['tput_x4_bad']} | {v['tput_x8_bad']} | {missed} / {extra} |")
    return out


def block_crashes(c: dict) -> list[str]:
    modes: dict[str, list[dict]] = {}
    for r in c["crashes"]:
        modes.setdefault(r["mode"], []).append(r)
    segv = {m: sum(r["status"] != "ok" and r["exit_code"] == "-11" for r in rs) for m, rs in modes.items()}
    top = max(segv.values())
    out = ["| `--teardown=` | starts | ok | SIGSEGV (exit -11) | other failures | crashed at |", "|---|---|---|---|---|---|"]
    for m, rs in modes.items():
        bad = [r for r in rs if r["status"] != "ok"]
        if any(r["jobs_ok"] != "0" for r in bad):
            raise ValueError(f"crashes.csv: a {m} crash after the first job; the 'crashed at' column needs a new wording")
        at = "—" if not bad else "first job (warmup)" + (f", all {len(bad)}" if len(bad) > 1 else "")
        n = f"**{segv[m]}**" if segv[m] == top and top > 0 and list(segv.values()).count(top) == 1 else str(segv[m])
        out.append(f"| `{m}` | {len(rs)} | {len(rs) - len(bad)} | {n} | {len(bad) - segv[m]} | {at} |")
    return out


def block_memory(c: dict) -> list[str]:
    s = c["main"]
    out = ["| | after job 1 | job 50 | job 200 | job 400 | job 600 | slope per 100 jobs (job ≥ 50) | threads first / last |",
           "|---|---|---|---|---|---|---|---|"]
    rows = [r for r in s["rss"] if r["label"] != s["baseline_end"]]
    for i, r in enumerate(rows):
        if r["last_job"] != 600:
            raise ValueError(f"rss: {r['label']} ended at job {r['last_job']}, the table's last column says job 600")
        unit = " MiB" if i == 0 else ""
        chromium = r["label"] == "chromium"
        out.append(f"| {'Chromium (all processes)' if chromium else '`' + r['label'] + '`'} | {r['rss_job1_mib']}{unit} "
                   f"| {r['rss_job50_mib']} | {r['rss_job200_mib']} | {r['rss_job400_mib']} | {r['rss_last_mib']} "
                   f"| +{_r1(r['slope_mib_per_100_jobs'])}{unit} "
                   f"| {'—' if chromium else str(r['threads_first']) + ' / ' + str(r['threads_last'])} |")
    return out


def block_peak_rss(c: dict) -> str:
    """Chromium's figure is bold: the text below contrasts its in-job spikes with Servo's after-job RSS."""
    return ", ".join(f"Chromium **{r['peak_rss_mib']}**" if r["label"] == "chromium" else f"`{r['label']}` {r['peak_rss_mib']}"
                     for r in c["main"]["rss"]) + " MiB"


def block_throughput(c: dict) -> list[str]:
    s = c["main"]
    out = ["| | x1 | x4 | x8 |", "|---|---|---|---|"]
    for v in _x8(s):
        cells = []
        for n in (1, 4, 8):
            t = _tput(s, v["label"], n)
            cell = f"{t['pages_per_min']}" + ("" if v["engine"] == "chromium" else f" ({t['vs_chromium']:.2f}x)")
            ctl = next((r for r in s["control"] if r["label"] == v["label"] and r["parallel"] == n), None)
            if ctl:
                cell += f"; control {ctl['reps']} reps: {ctl['pages_per_min']}"
            cells.append(cell)
        out.append(f"| {_name(v)} | {' | '.join(cells)} |")
    return out


# Each place a figure is quoted gets its own name, so deleting one copy's markers is a "missing block" error.
DOC_BLOCKS = {"x8_keys_summary": block_x8_keys, "x8_keys_q1": block_x8_keys, "old_vs_new": block_old_vs_new,
              "default_restarts": block_default_restarts, "default_processes_crash": block_default_processes,
              "default_processes_timing": block_default_processes, "job_end": block_job_end, "restart_cost": block_restart_cost,
              "default_rss": block_default_rss, "x8_table": block_x8_table, "crashes": block_crashes,
              "memory": block_memory, "peak_rss": block_peak_rss, "throughput": block_throughput}


def render_doc(text: str, c: dict, where: str = "doc") -> str:
    return docblocks.fill(text, "p0_6", {name: (lambda fn=fn: fn(c)) for name, fn in DOC_BLOCKS.items()}, where)
