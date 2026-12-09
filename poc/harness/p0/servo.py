"""Client for poc/servo-render: one long-lived process = one warm Servo engine."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import threading
import time

import psutil

from . import CACHE

SERVO_BIN = pathlib.Path(os.environ.get(
    "P0_SERVO_BIN", CACHE / "target" / "release" / "servo-render"))
STARTUP_TIMEOUT_S = 60
RESULT_GRACE_S = 30  # beyond the job's own timeout before we declare the process hung


class ServoProcessError(RuntimeError):
    pass


class ServoEngine:
    def __init__(self, args: tuple[str, ...] = ()):
        """`args` go to servo-render (P0.6: `--teardown=<mode>`, `--diag-docs`); none = P0/P0.5 behavior."""
        self.t_spawn = time.perf_counter()
        self.proc = subprocess.Popen(
            [str(SERVO_BIN), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
        self.ps = psutil.Process(self.proc.pid)
        self.stderr_tail: list[str] = []
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        ready = self._read_line(STARTUP_TIMEOUT_S)
        ready.pop("_t_arrived", None)
        if ready.get("event") != "ready":
            raise ServoProcessError(f"unexpected first line: {ready}")
        self.init_ms = ready["init_ms"]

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
            raise ServoProcessError(f"no response within {timeout_s}s")
        line, arrived = box[0]
        if not line:
            code = self.proc.wait(timeout=10)
            tail = " | ".join(self.stderr_tail[-5:])
            raise ServoProcessError(f"servo-render exited with code {code}: {tail}")
        return {**json.loads(line), "_t_arrived": arrived}

    def render(self, job: dict) -> dict:
        self.proc.stdin.write(json.dumps(job) + "\n")
        self.proc.stdin.flush()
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

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
