"""RenderSift P0 harness: Servo (embedded via libservo) vs Playwright + Chromium."""
import os
import pathlib
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[3]
# Build state (cargo target, Playwright browsers). Never committed.
CACHE = pathlib.Path(os.environ.get("P0_CACHE", REPO / ".p0-cache"))

# Large/temporary measurement output (per-job PNGs and detector JSON, servo-render TMPDIRs) goes under
# $RENDERSIFT_WORK_DIR, e.g. a directory on an external disk. Unset: the system temp dir. Never the repo tree.
WORK_DIR_ENV = "RENDERSIFT_WORK_DIR"
WORK_DIR_SET = bool(os.environ.get(WORK_DIR_ENV))
WORK_DIR = (pathlib.Path(os.environ[WORK_DIR_ENV]).expanduser() if WORK_DIR_SET
            else pathlib.Path(tempfile.gettempdir()) / "rendersift")
WORK_ROOT = pathlib.Path(os.environ.get("P0_WORK_DIR", WORK_DIR / "runs"))


class WorkDirError(SystemExit):
    pass


def outside_repo(path: os.PathLike | str, what: str) -> pathlib.Path:
    """`path`, or a clear error when it is inside the repo tree (where measurement output must never go)."""
    p = pathlib.Path(path).resolve()
    repo = REPO.resolve()
    if p == repo or repo in p.parents:
        raise WorkDirError(f"{what} {p} is inside the repo; set ${WORK_DIR_ENV} to a directory outside it")
    return p


def run_work_dir(name: str) -> pathlib.Path:
    """Work dir for one run, WORK_ROOT/<name>, after the repo-tree check. Every entry point that writes under
    WORK_ROOT (p0.run, p0_5.run, p0_6.run, p0_6.crashes) calls this first, before it creates anything."""
    return outside_repo(WORK_ROOT, "work dir") / name


def work_dir_note() -> str:
    """One log line on where measurement output goes."""
    if WORK_DIR_SET:
        return f"work dir {WORK_ROOT} (${WORK_DIR_ENV})"
    return f"work dir {WORK_ROOT} (${WORK_DIR_ENV} unset: system temp dir; set it to keep output off this disk)"


def portable(path: os.PathLike | str) -> str:
    """Machine-independent label for a local path, safe to commit (no home dirs or volume names)."""
    p = pathlib.Path(path).resolve()
    for root, label in ((WORK_DIR.resolve(), f"${WORK_DIR_ENV}"), (CACHE.resolve(), "$P0_CACHE"),
                        (REPO.resolve(), ".")):
        if p == root or root in p.parents:
            return f"{label}/{p.relative_to(root).as_posix()}"
    return f"<outside repo>/{p.name}"


def from_portable(label: str) -> pathlib.Path:
    """Inverse of portable() for work dirs recorded in committed results (P0/P0.5/P0.6 used $P0_CACHE)."""
    for prefix, root in ((f"${WORK_DIR_ENV}/", WORK_DIR), ("$P0_CACHE/", CACHE)):
        if label.startswith(prefix):
            return root / label.removeprefix(prefix)
    raise ValueError(f"work dir {label!r} is not under ${WORK_DIR_ENV} or $P0_CACHE")


def recorded_work_dir(label: str, name: str) -> pathlib.Path:
    """Work dir of a recorded run, for re-analysis. The label resolves via from_portable() when it can. A label
    portable() could not map (`<outside repo>/<name>`: P0_WORK_DIR pointed outside both roots) falls back to the
    configured location, WORK_ROOT/<name>, so re-analysis needs the same P0_WORK_DIR as the run."""
    try:
        return from_portable(label)
    except ValueError:
        return WORK_ROOT / name
