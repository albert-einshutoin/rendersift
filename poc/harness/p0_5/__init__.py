"""RenderSift P0.5: layout-bug detection parity (Servo pre-check vs Chromium ground truth)."""
import json
import pathlib

from p0 import CACHE, REPO, WORK_ROOT, portable  # noqa: F401  (re-exported)

FIXTURES = REPO / "poc" / "fixtures"
SHARED = FIXTURES / "shared"
PAIRS_FILE = FIXTURES / "p0_5" / "pairs.json"
RESULTS = REPO / "poc" / "results" / "p0_5"
ASSETS = REPO / "docs" / "p0_5-assets"
DOC = REPO / "docs" / "p0_5-bug-detection.md"
P0_PAGES = FIXTURES / "pages.json"
P0_SUMMARY = REPO / "poc" / "results" / "summary.json"  # P0's published counts, quoted in DOC

CSS_STABILIZE = {"animations": True, "transitions": True, "waapi": True, "caret": True}
FULL_STABILIZE = {**CSS_STABILIZE, "restyle": True}
NO_STABILIZE = None
# Ablation modes for the determinism root-cause study: one switch at a time, then all.
ABLATIONS = {
    "none": None,
    "animations": {"animations": True},
    "transitions": {"transitions": True},
    "waapi": {"waapi": True},
    "css": CSS_STABILIZE,  # every switch except the Servo restyle fix
    "full": FULL_STABILIZE,
}


def script(name: str, opts: dict) -> str:
    """The injected JS, byte-identical for both engines: file text with __RS_OPTS__ filled in."""
    text = (SHARED / name).read_text(encoding="utf-8")
    if "__RS_OPTS__" not in text:
        raise ValueError(f"{name}: missing __RS_OPTS__ placeholder")
    return text.replace("__RS_OPTS__", json.dumps(opts, sort_keys=True))


def stabilize_js(opts: dict | None) -> str | None:
    return script("rs-stabilize.js", opts) if opts else None


def detect_js(probe: list[str]) -> str:
    return script("rs-detect.js", {"probe": probe})
