"""Client for poc/servo-render: one long-lived process = one warm Servo engine."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import subprocess
import threading
import time

import shutil
import signal
import tempfile

import psutil

from . import CACHE, WORK_DIR, outside_repo

SERVO_BIN = pathlib.Path(os.environ.get(
    "P0_SERVO_BIN", CACHE / "target" / "release" / "servo-render"))
STARTUP_TIMEOUT_S = 60
RESULT_GRACE_S = 30  # beyond the job's own timeout before we declare the process hung
# Servo puts its HTTP disk cache and client storage in tempfile dirs it never removes when the process
# exits, so every servo-render start leaked a dir in $TMPDIR (1,000 short-lived starts filled the system
# disk). Each process gets its own TMPDIR under this root, deleted once the process has exited (normal
# close, recycle, crash or timeout kill). Lives under $RENDERSIFT_WORK_DIR, never in the repo tree.
SERVO_TMP_ROOT = pathlib.Path(os.environ.get("P0_SERVO_TMP", WORK_DIR / "tmp" / "servo"))
MIN_FREE_BYTES = 10 * 2**30  # refuse to start servo-render when the system disk or the tmp root has less
# P0/P0.5 behavior. servo-render's own default is `signal` since P0.6; P0/P0.5 reproductions pin this.
LEGACY_ARGS = ("--teardown=fixed200",)


class DiskSpaceError(SystemExit):
    pass


def check_disk(*paths: os.PathLike | str) -> None:
    """Abort the run (not just this job) when the system disk, or any of `paths`, has < 10 GiB free."""
    for p in ("/", SERVO_TMP_ROOT, *paths):
        p = pathlib.Path(p)
        while not p.exists():
            p = p.parent
        free = shutil.disk_usage(p).free
        if free < MIN_FREE_BYTES:
            raise DiskSpaceError(f"only {free / 2**30:.1f} GiB free on the disk holding {p}; need 10 GiB")


class ServoProcessError(RuntimeError):
    pass


def exit_reason(code: int | None) -> str:
    """`signal SIGSEGV` for a negative Popen return code, else `exit code N`."""
    if code is not None and code < 0:
        try:
            return f"signal {signal.Signals(-code).name}"
        except ValueError:
            return f"signal {-code}"
    return f"exit code {code}"


class ServoEngine:
    def __init__(self, args: tuple[str, ...] | None = None):
        """`args` go to servo-render (P0.6: `--teardown=<mode>`, `--diag-docs`); None = P0/P0.5 behavior
        (`--teardown=fixed200`), () = servo-render's own defaults."""
        check_disk()
        tmp_root = outside_repo(SERVO_TMP_ROOT, "servo-render temp root")
        tmp_root.mkdir(parents=True, exist_ok=True)
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="servo-render-", dir=tmp_root))
        self.t_spawn = time.perf_counter()
        self.proc = subprocess.Popen(
            [str(SERVO_BIN), *(LEGACY_ARGS if args is None else args)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
            env={**os.environ, "TMPDIR": f"{self.tmp}/"},
        )
        self.ps = psutil.Process(self.proc.pid)
        self.stderr_tail: list[str] = []
        self._stderr_reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_reader.start()
        try:
            ready = self._read_line(STARTUP_TIMEOUT_S)
            ready.pop("_t_arrived", None)
            if ready.get("event") != "ready":
                raise ServoProcessError(f"unexpected first line: {ready}")
        except BaseException:
            self.kill()
            raise
        self.init_ms = ready["init_ms"]

    def tail(self, n: int = 5) -> str:
        """Last stderr lines; once the process has exited, after the reader has drained the pipe."""
        if self.proc.poll() is not None:
            self._stderr_reader.join(timeout=2)
        return " | ".join(self.stderr_tail[-n:])

    def _drain_stderr(self):
        for line in self.proc.stderr:
            self.stderr_tail = (self.stderr_tail + [line.rstrip()])[-20:]

    def _read_line(self, timeout_s: float) -> dict:
        """Next JSON line from servo-render; `_t_arrived` is perf_counter() when the line was read."""
        box: list[tuple[str, float]] = []
        reader = threading.Thread(
            target=lambda: box.append((self.proc.stdout.readline(), time.perf_counter())), daemon=True)
        reader.start()
        reader.join(timeout_s)
        if not box:
            self.kill()
            raise ServoProcessError(f"no response within {timeout_s:.0f}s, killed; stderr: {self.tail()}")
        line, arrived = box[0]
        if not line:
            code = self.proc.wait(timeout=10)
            raise ServoProcessError(f"servo-render died ({exit_reason(code)}); stderr: {self.tail()}")
        return {**json.loads(line), "_t_arrived": arrived}

    def render(self, job: dict) -> dict:
        try:
            self.proc.stdin.write(json.dumps(job) + "\n")
            self.proc.stdin.flush()
        except OSError as e:  # died between jobs: report it like a death mid-job, so callers restart
            with contextlib.suppress(OSError):
                self.proc.stdin.close()
            code = self.proc.wait(timeout=10)
            raise ServoProcessError(f"servo-render died before the job ({exit_reason(code)}): {e}; "
                                    f"stderr: {self.tail()}") from e
        deadline = time.perf_counter() + job["timeout_ms"] / 1000 * 2 + RESULT_GRACE_S
        t_png = None
        while True:
            res = self._read_line(max(deadline - time.perf_counter(), 0.001))
            if res.get("event") != "png_written":
                break
            # Harness wall clock when servo-render reported the native PNG on disk (before its probes
            # and teardown), like the Chromium side stopping right after page.screenshot returns.
            t_png = res["_t_arrived"]
        res.pop("_t_arrived", None)
        if t_png is not None:
            res["t_png_abs"] = t_png
        return res

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=15)
            except (subprocess.TimeoutExpired, OSError):
                self.kill()
        self._remove_tmp()

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self._remove_tmp()

    def _remove_tmp(self):
        if self.proc.poll() is not None:  # only once the process is gone
            shutil.rmtree(self.tmp, ignore_errors=True)
            self._stderr_reader.join(timeout=2)
            for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                with contextlib.suppress(OSError, ValueError):
                    stream.close()


# P0.8: servo-render reports `load_failed` when a subresource load on the page's own origin (or of unknown URL)
# failed at the network level (connection reset, broken pipe): the page may have rendered with a fallback font or without its data, so its findings are not the
# page's. Servo itself never retries a failed connect; under 8 parallel processes the fixture server's listen backlog
# overflows and the kernel resets connections in short bursts. The job is rendered again on the same process after a
# short, growing pause; the result keeps the status of the last try, so a page that keeps failing stays `load_failed`.
LOAD_FAILED = "load_failed"
LOAD_RETRIES = 3
LOAD_RETRY_DELAY_S = 0.25


# servo-render lists failed loads on another origin than the page here; the job stays `ok` (absent = none).
THIRD_PARTY_WARNINGS = "third_party_load_warnings"
# A third-party-only failure is retried once (clears a transient reset), then kept as `ok` + warning: the
# status does not depend on it, and a persistent outage (DNS, dead host) would only waste more tries.
THIRD_PARTY_RETRIES = 1


def render_until_loaded(eng: ServoEngine, job: dict, retries: int = LOAD_RETRIES,
                        delay_s: float = LOAD_RETRY_DELAY_S, sleep=time.sleep) -> dict:
    """`eng.render(job)`, run again up to `retries` times while it returns `load_failed`, and up to
    THIRD_PARTY_RETRIES times while it returns `ok` with third-party load warnings. The two budgets are
    separate (at most 1 + retries + THIRD_PARTY_RETRIES tries), and the whole last try is returned. Adds
    `load_retries` (load_failed tries after the first), `third_party_retries`, `net_errors_retried` (network
    errors seen by the discarded tries) and `net_error_retried_sample` (the first such error). Process
    deaths (ServoProcessError) propagate to the caller's crash handling unchanged."""
    res = eng.render(job)
    tries, third_party_tries, discarded, sample = 0, 0, 0, ""
    while True:
        if res.get("status") == LOAD_FAILED and tries < retries:
            tries += 1
            step = tries
        elif res.get("status") == "ok" and res.get(THIRD_PARTY_WARNINGS) \
                and third_party_tries < THIRD_PARTY_RETRIES:
            third_party_tries += 1
            step = third_party_tries
        else:
            break
        discarded += int(res.get("net_error_count") or 0)
        sample = sample or next(iter(res.get("net_errors") or []), "")
        sleep(delay_s * step)
        res = eng.render(job)
    res["load_retries"] = tries
    res["third_party_retries"] = third_party_tries
    res["net_errors_retried"] = discarded
    res["net_error_retried_sample"] = sample
    return res
