"""Regenerate every report part that comes from committed result files, without re-running a benchmark.

python -m report_sync          check: print a diff and exit 1 if any generated part differs from the repo
python -m report_sync --write  rewrite the generated parts in place

Generated parts:
  poc/results/summary.json, summary.md       P0, rebuilt from cases.csv, runs.csv, throughput.csv (+ json side files)
  docs/p0-feasibility.md                     the <!-- p0:NAME --> blocks
  poc/results/p0_5/summary.json, summary.md  P0.5, rebuilt from cases/agreement/determinism.csv + renders/checks.csv
  docs/p0_5-bug-detection.md                 the <!-- p0_5:NAME --> blocks (failure image list included; the
                                             images themselves are only checked to exist, never redrawn)
  poc/results/p0_6/{,default_recycle/}summary.md  P0.6, from summary.json
  poc/results/p0_6/{,default_recycle/}variants.csv, rss.csv, rss_curve.csv, throughput_summary.csv,
    tput_diffs.csv                           P0.6, the rows summary.json repeats (only the files the run wrote)
  docs/p0_6-teardown.md                      the <!-- p0_6:NAME --> blocks

P0.6's summary.json is not rebuilt: p0_6.analyze reads per-render PNGs and detector output from the run's work
dir, which is not committed. Its CSVs that summary.json does not repeat (case_diff, finding_diff, determinism,
throughput, tput_renders, crashes) are inputs or raw rows, not checked against anything. Text outside the
markers is not checked. CSVs are compared byte for byte (they keep their \r\n line ends); Markdown and JSON are
compared after turning CRLF into LF, so a core.autocrlf checkout is not a difference.
"""
from __future__ import annotations

import csv
import difflib
import json
import pathlib

from p0 import REPO

RESULTS = REPO / "poc" / "results"


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def typed(v: str):
    """A CSV cell back to the Python value the analyzer wrote (csv stores None as "" and bools as True/False)."""
    if v == "":
        return None
    if v in ("True", "False"):
        return v == "True"
    for kind in (int, float):
        try:
            return kind(v)
        except ValueError:
            pass
    return v


def _p0() -> list[tuple[pathlib.Path, str]]:
    from p0.analyze import med
    from p0 import summary as S

    # Columns that stay text even when they look like numbers (an outcome like "ok", counts joined as "0 1").
    text = {"case", "page", "category", "viewport", "asset"} | {
        f"{e}_{k}" for e in ("servo", "chromium")
        for k in ("outcome", "error", "cold_failed_runs", "js_errors", "console_errors", "warm_ok_runs")}
    cases = [{k: (v if k in text else typed(v)) for k, v in r.items()} for r in read_csv(RESULTS / "cases.csv")]
    env = json.loads((RESULTS / "environment.json").read_text())
    s = S.summarize(cases, read_csv(RESULTS / "runs.csv"), read_csv(RESULTS / "throughput.csv"),
                    med(env.get("playwright_driver_start_ms") or []), n_warm=int(env.get("warm_runs") or 0),
                    cold_runs=int(env.get("cold_runs") or 0),
                    annotations=json.loads((RESULTS / "annotations.json").read_text()),
                    superseded={f.stem: read_csv(f) for f in sorted((RESULTS / "superseded").glob("*.csv"))})
    doc = REPO / "docs" / "p0-feasibility.md"
    return [(RESULTS / "summary.json", json.dumps(s, indent=1, ensure_ascii=False)),
            (RESULTS / "summary.md", S.to_markdown(s, cases)),
            (doc, S.render_doc(doc.read_text(), s, doc.name))]


def _p0_5() -> tuple[list[tuple[pathlib.Path, str]], list[str]]:
    from p0_5 import ASSETS, DOC, P0_SUMMARY, PAIRS_FILE
    from p0_5 import RESULTS as OUT
    from p0_5 import report as R
    from p0_5.analyze import Run

    text = {"engine", "case", "pair", "kind", "type", "framework", "viewport", "new_types", "t_check_med_ms"}
    blank = {"localized", "new_findings_max", "diff_px"}  # written as "" (not None) when not measured
    cases = []
    for r in read_csv(OUT / "cases.csv"):
        c = {k: (v if k in text else typed(v)) for k, v in r.items()}
        cases.append({k: ("" if k in blank and v is None else v) for k, v in c.items()})
    agree = [{k: (typed(v) if k in ("match", "servo_only", "chromium_only") else v) for k, v in r.items()}
             for r in read_csv(OUT / "agreement.csv")]
    num = {"runs", "ok", "distinct_png", "distinct_file", "distinct_findings", "deterministic", "deterministic_file"}
    det = [{k: (typed(v) if k in num else v) for k, v in r.items()} for r in read_csv(OUT / "determinism.csv")]
    s = R.summarize(Run(OUT), cases, agree, det)
    out = [(OUT / "summary.json", json.dumps(s, indent=2) + "\n"), (OUT / "summary.md", R.to_markdown(s))]

    shown = R.failure_cases(cases)
    s["assets"] = [{"case": k, "why": why, "path": R.asset_path(k, why)} for k, why in shown]
    s["doc"] = R.doc_extras(cases, det, json.loads(PAIRS_FILE.read_text())["pairs"], json.loads(P0_SUMMARY.read_text()))
    out.append((DOC, R.render_doc(DOC.read_text(), s, DOC.name)))
    names = {R.asset_name(k, why) for k, why in shown}
    on_disk = {p.name for p in ASSETS.glob("*.jpg")}
    errors = [f"{ASSETS.relative_to(REPO)}/{n}: listed in {DOC.name} but not committed" for n in sorted(names - on_disk)]
    errors += [f"{ASSETS.relative_to(REPO)}/{n}: committed but no failure case lists it" for n in sorted(on_disk - names)]
    return out, errors


def _p0_6() -> list[tuple[pathlib.Path, str]]:
    from p0_6 import DEFAULT_RESULTS, RESULTS as OUT
    from p0_6 import report as R
    from p0_6.analyze import TPUT_DIFF_HEADER, rows_csv, variant_rows

    out = []
    for d in (OUT, OUT / DEFAULT_RESULTS):
        s = json.loads((d / "summary.json").read_text())
        out.append((d / "summary.md", R.to_markdown(s)))
        # p0_6.analyze writes these CSVs from the same rows it puts in summary.json, so they must match it.
        out.append((d / "variants.csv", rows_csv(variant_rows(s["variants"]))))
        out.append((d / "rss.csv", rows_csv(s["rss"])))
        if s["rss_curve"]:
            out.append((d / "rss_curve.csv", rows_csv(s["rss_curve"])))
        if s["throughput"]:
            out.append((d / "throughput_summary.csv", rows_csv(s["throughput"])))
            out.append((d / "tput_diffs.csv", rows_csv(s["tput_diffs"], TPUT_DIFF_HEADER)))
    ctx = {"main": json.loads((OUT / "summary.json").read_text()),
           "default": json.loads((OUT / DEFAULT_RESULTS / "summary.json").read_text()),
           "crashes": read_csv(OUT / "crashes" / "crashes.csv")}
    doc = REPO / "docs" / "p0_6-teardown.md"
    out.append((doc, R.render_doc(doc.read_text(), ctx, doc.name)))
    return out


def generated() -> tuple[list[tuple[pathlib.Path, str]], list[str]]:
    """(path, expected content) for every generated file, plus problems a regeneration cannot fix."""
    p05, errors = _p0_5()
    return _p0() + p05 + _p0_6(), errors


def committed(path: pathlib.Path, data: bytes) -> str:
    """The committed file as the generator would write it, for comparison.

    CSVs are compared byte for byte: Python's csv writes CRLF row ends and Git stores them as such. The Markdown
    and JSON generators write LF, so a CRLF line end there is a checkout setting (core.autocrlf=true), not a
    change; only CRLF pairs become LF, so any other byte, a lone CR included, still differs.
    """
    text = data.decode()
    return text if path.suffix == ".csv" else text.replace("\r\n", "\n")


def check(write: bool = False) -> int:
    try:
        files, errors = generated()
    except ValueError as e:  # a marker deleted, renamed or broken: nothing to compare against
        print(f"error: {e}")
        print("report-data-sync: the generated parts could not be rebuilt")
        return 1
    stale = 0
    for path, want in files:
        have = committed(path, path.read_bytes())
        if have == want:
            continue
        stale += 1
        rel = str(path.relative_to(REPO))
        if write:
            path.write_bytes(want.encode())
            print(f"rewrote {rel}")
        else:
            print("".join(difflib.unified_diff(have.splitlines(True), want.splitlines(True),
                                               f"a/{rel} (committed)", f"b/{rel} (generated)")), end="")
    for e in errors:
        print(f"error: {e}")
    if write:
        return 1 if errors else 0
    print(f"report-data-sync: {len(files)} generated files, {stale} differ from the committed results, "
          f"{len(errors)} asset error(s)")
    if stale:
        print("Fix: change the generator or the result files, then run `python -m report_sync --write` in poc/harness."
              " Do not edit text between the markers by hand.")
    return 1 if stale or errors else 0
