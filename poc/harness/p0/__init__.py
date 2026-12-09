"""RenderSift P0 harness: Servo (embedded via libservo) vs Playwright + Chromium."""
import os
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[3]
# Heavy, machine-local state (cargo target, Playwright browsers, run PNGs). Never committed.
CACHE = pathlib.Path(os.environ.get("P0_CACHE", REPO / ".p0-cache"))
WORK_ROOT = pathlib.Path(os.environ.get("P0_WORK_DIR", CACHE / "runs"))


def portable(path: os.PathLike | str) -> str:
    """Machine-independent label for a local path, safe to commit (no home dirs or volume names)."""
    p = pathlib.Path(path).resolve()
    for root, label in ((CACHE.resolve(), "$P0_CACHE"), (REPO.resolve(), ".")):
        if p == root or root in p.parents:
            return f"{label}/{p.relative_to(root).as_posix()}"
    return f"<outside repo>/{p.name}"
