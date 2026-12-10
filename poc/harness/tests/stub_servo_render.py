#!/usr/bin/env python3
"""Stand-in for poc/servo-render in tests: same stdin/stdout JSON-lines protocol, no Servo build needed.

Prints {"event":"ready"}, then per job writes a small PNG to `out_settled`, emits {"event":"png_written"} and a
JobResult-shaped line. Like Servo, it leaves a file in its $TMPDIR (the harness must remove it).

Forced-crash hook (inert unless set):
  RENDERSIFT_STUB_CRASH="<job id>:<times>"  die with SIGSEGV on that job the first <times> attempts,
                                            counted across processes in a file under
  RENDERSIFT_STUB_STATE=<dir>.
"""
import json
import os
import pathlib
import signal
import struct
import sys
import tempfile
import zlib


def png(path: str, w: int, h: int) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + b"\xff\xff\xff" * w for _ in range(h))
    pathlib.Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                                   + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def should_crash(job_id: str) -> bool:
    rule = os.environ.get("RENDERSIFT_STUB_CRASH")
    if not rule:
        return False
    target, times = rule.rsplit(":", 1)
    if job_id != target:
        return False
    state = pathlib.Path(os.environ["RENDERSIFT_STUB_STATE"]) / "attempts"
    n = int(state.read_text()) if state.exists() else 0
    state.write_text(str(n + 1))
    return n < int(times)


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main() -> None:
    (pathlib.Path(tempfile.gettempdir()) / "reg.sqlite").write_bytes(b"leftover")  # like Servo's client storage
    emit({"event": "ready", "init_ms": 1.0})
    for line in sys.stdin:
        job = json.loads(line)
        if should_crash(job["id"]):
            print(f"stub: forced crash on {job['id']}", file=sys.stderr, flush=True)
            os.kill(os.getpid(), signal.SIGSEGV)
        png(job["out_settled"], job["width"], job["height"])
        emit({"event": "png_written", "id": job["id"]})
        emit({"id": job["id"], "status": "ok", "error": None, "t_settled_ms": 1.0, "t_marker_ms": 1.0,
              "t_probe_ms": 1.0, "t_job_ms": 1.0, "marker_seen": True, "load_complete": True,
              "probe_result": json.dumps({"findings": [], "meta": {"ms": 1}}), "page_errors": [],
              "console_errors": [], "teardown_ms": 0.0, "teardown_signal": "docs=0"})


if __name__ == "__main__":
    main()
