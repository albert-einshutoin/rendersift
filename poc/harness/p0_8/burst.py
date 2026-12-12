"""Servo-free reproducer: N clients connect at the same instant to a server shaped like the fixture server.

python -m p0_8.burst [--sizes 64,128,200,400]

The fixture server (p0.server) is a ThreadingHTTPServer with request_queue_size 1024, but the kernel caps the listen
backlog at kern.ipc.somaxconn (128 on macOS). A burst larger than that gets connection resets (errno 54) and broken
pipes (32): the same errors servo-render logs under 8 parallel processes. Prints ok / errors per burst size.
"""
from __future__ import annotations

import argparse
import collections
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BODY = b"x" * 100
START_DELAY_S = 0.5  # let every client thread reach the barrier before the burst


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 1024  # as p0.server; the kernel still caps it


def somaxconn() -> str:
    try:
        return subprocess.run(["sysctl", "-n", "kern.ipc.somaxconn"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or "?"
    except (OSError, subprocess.SubprocessError):
        return "?"


def burst(n: int) -> tuple[int, dict[str, int]]:
    srv = _Server(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    barrier = threading.Barrier(n + 1)
    lock = threading.Lock()
    errors: collections.Counter = collections.Counter()
    ok = 0

    def client() -> None:
        nonlocal ok
        with socket.socket() as s:
            barrier.wait()
            try:
                s.connect(("127.0.0.1", port))
                s.sendall(b"GET / HTTP/1.0\r\n\r\n")
                while s.recv(4096):
                    pass
                with lock:
                    ok += 1
            except OSError as e:
                with lock:
                    errors[f"{type(e).__name__} errno {e.errno}"] += 1

    threads = [threading.Thread(target=client) for _ in range(n)]
    for t in threads:
        t.start()
    barrier.wait(timeout=START_DELAY_S * 20)
    for t in threads:
        t.join()
    srv.shutdown()
    srv.server_close()
    return ok, dict(errors)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="64,128,200,400")
    args = ap.parse_args()
    print(f"kern.ipc.somaxconn = {somaxconn()}")
    for n in (int(x) for x in args.sizes.split(",")):
        ok, errors = burst(n)
        print(f"burst {n}: ok {ok}, errors {errors or 'none'}")


if __name__ == "__main__":
    main()
