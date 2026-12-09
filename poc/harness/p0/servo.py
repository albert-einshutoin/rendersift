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
    def __init__(self):
        self.t_spawn = time.perf_counter()
        self.proc = subprocess.Popen(
            [str(SERVO_BIN)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
        self.ps = psutil.Process(self.proc.pid)
        self.stderr_tail: list[str] = []
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        ready = self._read_line(STARTUP_TIMEOUT_S)
        if ready.get("event") != "ready":
            raise ServoProcessError(f"unexpected first line: {ready}")
        self.init_ms = ready["init_ms"]

    def _drain_stderr(self):
        for line in self.proc.stderr:
            self.stderr_tail = (self.stderr_tail + [line.rstrip()])[-20:]

    def _read_line(self, timeout_s: float) -> dict:
        box: list[str] = []
        reader = threading.Thread(target=lambda: box.append(self.proc.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout_s)
        if not box:
            self.kill()
            raise ServoProcessError(f"no response within {timeout_s}s")
        if not box[0]:
            code = self.proc.wait(timeout=10)
            tail = " | ".join(self.stderr_tail[-5:])
            raise ServoProcessError(f"servo-render exited with code {code}: {tail}")
        return json.loads(box[0])

    def render(self, job: dict) -> dict:
        t_sent = time.perf_counter()
        self.proc.stdin.write(json.dumps(job) + "\n")
        self.proc.stdin.flush()
        timeout_s = job["timeout_ms"] / 1000 * 2 + RESULT_GRACE_S
        res = self._read_line(timeout_s)
        # servo-render times t_native_ms from when it picks up the job up to the native PNG being
        # written; after that it still probes the page and tears the WebView down (~200 ms) before
        # replying. Cold time stops at the PNG, as on the Chromium side.
        if res.get("t_native_ms") is not None:
            res["t_png_abs"] = t_sent + res["t_native_ms"] / 1000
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
