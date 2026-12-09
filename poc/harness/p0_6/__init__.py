"""RenderSift P0.6: is servo-render's fixed 200 ms post-job teardown needed?

Re-runs the P0.5 pair benchmark once per servo-render `--teardown` mode and compares each against
the 200 ms baseline and the committed P0.5 results (findings, determinism, RSS, timing, throughput).
"""
from p0 import CACHE, REPO, WORK_ROOT, portable  # noqa: F401  (re-exported)

RESULTS = REPO / "poc" / "results" / "p0_6"
P0_5_RESULTS = REPO / "poc" / "results" / "p0_5"

BASELINE = "fixed200"  # the P0/P0.5 behavior: spin 200 ms after dropping the WebView
# servo-render --teardown=<mode>; see poc/servo-render/src/main.rs.
MODES = ("fixed200", "none", "signal", "deferred", "reuse")
# The baseline again after every variant, to show how far the machine drifted during the run.
BASELINE_END = "fixed200_end"
CHROMIUM = "chromium"
# Extra 8-parallel reps of the baseline and `none` (make p0_6-control), analyzed against the main run.
CONTROL = "control_x8"

# Determinism criterion (user decision after P0.5): deterministic within tolerance =
# max per-channel drift <= 7/255 between runs AND identical findings.
DRIFT_TOLERANCE = 7


def servo_args(label: str, diag_docs: bool = False) -> tuple[str, ...]:
    mode = BASELINE if label == BASELINE_END else label
    if mode not in MODES:
        raise ValueError(f"unknown teardown mode {label!r}")
    return (f"--teardown={mode}", *(["--diag-docs"] if diag_docs else []))
