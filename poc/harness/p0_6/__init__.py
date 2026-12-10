"""RenderSift P0.6: is servo-render's fixed 200 ms post-job teardown needed?

Re-runs the P0.5 pair benchmark once per servo-render `--teardown` mode and compares each against
the 200 ms baseline and the committed P0.5 results (findings, determinism, RSS, timing, throughput).
"""
import os

from p0 import CACHE, REPO, WORK_ROOT, portable  # noqa: F401  (re-exported)

RESULTS = REPO / "poc" / "results" / "p0_6"
P0_5_RESULTS = REPO / "poc" / "results" / "p0_5"

BASELINE = "fixed200"  # the P0/P0.5 behavior: spin 200 ms after dropping the WebView
# servo-render --teardown=<mode>; see poc/servo-render/src/main.rs.
MODES = ("fixed200", "none", "signal", "deferred", "reuse")
# The baseline again after every variant, to show how far the machine drifted during the run.
BASELINE_END = "fixed200_end"
CHROMIUM = "chromium"
# The configuration the user chose after P0.6: servo-render with no --teardown flag (its default is now
# `signal`), recycled by the harness every RECYCLE_EVERY jobs (`p0_6.run --recycle-every`).
DEFAULT_LABEL = "default"
RECYCLE_EVERY = 100
# Its own result set (poc/results/p0_6/default_recycle/, make p0_6-default), analyzed like the main run.
DEFAULT_RESULTS = "default_recycle"
# Extra 8-parallel reps of the baseline and `none` (make p0_6-control), analyzed against the main run.
CONTROL = "control_x8"

# P0.7: when servo-render dies mid-job (signal or unexpected exit), the sequential run starts a fresh process
# and runs the same job again, up to this many times (`p0_6.run --max-retries`, env RENDERSIFT_MAX_RETRIES).
# A mitigation for the first-job SIGSEGV (root cause unknown), not a fix.
MAX_RETRIES_ENV = "RENDERSIFT_MAX_RETRIES"
DEFAULT_MAX_RETRIES = 1


def max_retries_default() -> int:
    raw = os.environ.get(MAX_RETRIES_ENV, "")
    try:
        n = int(raw) if raw else DEFAULT_MAX_RETRIES
    except ValueError:
        raise SystemExit(f"${MAX_RETRIES_ENV} must be an integer >= 0, got {raw!r}") from None
    if n < 0:
        raise SystemExit(f"${MAX_RETRIES_ENV} must be >= 0, got {n}")
    return n


def log(msg: str) -> None:
    print(f"[p0_6] {msg}", flush=True)


# Determinism criterion (user decision after P0.5): deterministic within tolerance =
# max per-channel drift <= 7/255 between runs AND identical findings.
DRIFT_TOLERANCE = 7


def servo_args(label: str, diag_docs: bool = False) -> tuple[str, ...]:
    diag = ("--diag-docs",) if diag_docs else ()
    if label == DEFAULT_LABEL:
        return diag
    mode = BASELINE if label == BASELINE_END else label
    if mode not in MODES:
        raise ValueError(f"unknown teardown mode {label!r}")
    return (f"--teardown={mode}", *diag)
