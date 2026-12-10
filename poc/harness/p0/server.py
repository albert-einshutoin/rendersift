"""Local fixture servers: one HTTP server for static/SPA/template pages and the
JSON API, plus `next start` for the Next.js pages. Nothing leaves 127.0.0.1."""
from __future__ import annotations

import functools
import json
import os
import pathlib
import socket
import subprocess
import threading
import time
import urllib.request
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import jinja2

FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures"
API_DELAY_S = 0.150  # fixed latency so loading states are real but reproducible
STATIC_PREFIXES = ("/shared/", "/fonts/", "/img/", "/static/", "/css/", "/heavy/", "/broken/", "/templates/", "/p0_5/")
APP_DISTS = {"/apps/react/": FIXTURES / "apps/react/dist", "/apps/vue/": FIXTURES / "apps/vue/dist"}
# Deterministic "server" values: a real app would print a timestamp; we pin it so
# determinism measures the engine, not the fixture.
TEMPLATE_CONTEXT = {"rendered_at": "2026-12-01 09:00 UTC", "request_id": "req-7f3a9c"}

_jinja = jinja2.Environment(
    loader=jinja2.FileSystemLoader(FIXTURES / "templates"),
    autoescape=jinja2.select_autoescape(["html", "j2"]),
    undefined=jinja2.StrictUndefined,
)
EXTRA_TYPES = {".woff2": "font/woff2", ".avif": "image/avif", ".webp": "image/webp", ".mjs": "text/javascript", ".js": "text/javascript", ".svg": "image/svg+xml"}


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, **EXTRA_TYPES}

    def log_message(self, *args):  # keep benchmark output clean
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/favicon.ico":  # both engines probe it; no fixture ships one
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return None
        if path.startswith("/api/"):
            return self._api(path.removeprefix("/api/"))
        if path.startswith("/sr/"):
            return self._template(path.removeprefix("/sr/"))
        for prefix, root in APP_DISTS.items():
            if path.startswith(prefix):
                return self._file(root / path.removeprefix(prefix))
        if path.startswith(STATIC_PREFIXES):
            return self._file(FIXTURES / path.lstrip("/"))
        self.send_error(HTTPStatus.NOT_FOUND)

    def _file(self, target: pathlib.Path):
        target = target.resolve()
        if FIXTURES not in target.parents or not target.is_file():
            return self.send_error(HTTPStatus.NOT_FOUND)
        body = target.read_bytes()
        self._send(body, self.guess_type(str(target)))

    def _api(self, name: str):
        source = FIXTURES / "data" / f"api-{name}.json"
        if not name.isidentifier() or not source.is_file():
            return self.send_error(HTTPStatus.NOT_FOUND)
        time.sleep(API_DELAY_S)
        self._send(source.read_bytes(), "application/json")

    def _template(self, page_id: str):
        data_file = FIXTURES / "data" / f"{page_id}.json"
        if not data_file.is_file():
            return self.send_error(HTTPStatus.NOT_FOUND)
        context = {**json.loads(data_file.read_text(encoding="utf-8")), **TEMPLATE_CONTEXT}
        html = _jinja.get_template(f"{page_id}.html.j2").render(**context)
        self._send(html.encode("utf-8"), "text/html; charset=utf-8")

    def _send(self, body: bytes, ctype: str):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    # Default backlog is 5; 8 parallel page loads over HTTP/1.0 overflow it and the
    # kernel resets connections (seen as ERR_CONNECTION_RESET / missing scripts).
    request_queue_size = 1024

    def handle_error(self, request, client_address):
        # Engines cancel in-flight requests on teardown; a reset socket is expected, not a fixture bug.
        import sys
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class Servers:
    """Context manager that starts both servers and exposes their base URLs."""

    def __init__(self):
        self.httpd = None
        self.next_proc = None
        self.base = {}

    def __enter__(self):
        port = free_port()
        self.httpd = QuietServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base["fixtures"] = f"http://127.0.0.1:{port}"

        next_port = free_port()
        env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1", "NODE_ENV": "production"}
        next_dir = FIXTURES / "apps/next"
        self.next_proc = subprocess.Popen(
            [str(FIXTURES / "apps/node_modules/.bin/next"), "start", "-p", str(next_port), "-H", "127.0.0.1"],
            cwd=next_dir, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.base["next"] = f"http://127.0.0.1:{next_port}"
        _wait_http(self.base["next"] + "/n01", timeout_s=60)
        _wait_http(self.base["fixtures"] + "/shared/site.css", timeout_s=10)
        return self

    def url(self, page: dict) -> str:
        return self.base[page["server"]] + page["path"]

    def __exit__(self, *exc):
        if self.next_proc:
            self.next_proc.terminate()
            try:
                self.next_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.next_proc.kill()
        if self.httpd:
            self.httpd.shutdown()


def _wait_http(url: str, timeout_s: float):
    deadline = time.monotonic() + timeout_s
    last = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except OSError as e:  # server not up yet
            last = e
        time.sleep(0.2)
    raise RuntimeError(f"server did not come up: {url}: {last}")
