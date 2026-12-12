"""RenderSift P0.8: Servo findings under parallel load (x1/x4/x8) vs the sequential runs.

P0.6 saw finding keys drift when 8 servo-render processes ran at once. Cause: bursts of connects overflow the
fixture server's listen backlog (kern.ipc.somaxconn), the kernel resets them, and Servo does not retry the failed
subresource load. servo-render now reports a job whose same-origin (or unknown-URL) load failed as `load_failed`
and the harness renders it again (p0.servo.render_until_loaded); a failure proven to be on another origin only
adds `third_party_load_warnings`. See docs/p0_8-x8-drift.md.

  run    drift per render vs the sequential reference at x1/x4/x8 (`--no-load-retry` for the old behavior)
  burst  Servo-free reproducer of the backlog overflow
"""
import pathlib

from p0 import REPO

RESULTS = REPO / "poc" / "results" / "p0_8"
P0_6_DEFAULT = REPO / "poc" / "results" / "p0_6" / "default_recycle"  # sequential reference (5 runs, `default` label)
REF_LABEL = "default"


def log(msg: str) -> None:
    print(f"[p0_8] {msg}", flush=True)
