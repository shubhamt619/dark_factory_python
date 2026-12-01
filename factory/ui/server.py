"""Local dashboard server: python -m factory.ui [--port 8787] [--demo]

Serves a static single-page app plus a tiny JSON API over the factory's event log.
Binds to 127.0.0.1 only, uses the standard library only.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import subprocess
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from factory import events
from factory.config import REPO_ROOT, load_config, paused

STATIC = Path(__file__).resolve().parent / "static"
LOCAL_HOSTS = ("localhost", "127.0.0.1")


def repo_name() -> str:
    try:
        url = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=REPO_ROOT,
                             capture_output=True, text=True, check=False).stdout.strip()
    except OSError:
        url = ""
    parts = [p for p in re.split(r"[:/]", url.removesuffix(".git")) if p]
    return "/".join(parts[-2:]) if len(parts) >= 2 else REPO_ROOT.name


def build_state() -> dict:
    cfg = load_config()
    runs = events.summarize(events.read_events())
    for run in runs:
        run["log"] = run["log"][-400:]
    return {
        "now": time.time(),
        "factory": {
            "repo": repo_name(),
            "paused": paused(cfg),
            "base_url": cfg.base_url,
            "model": cfg.model,
            "base_branch": cfg.base_branch,
            "auto_merge": cfg.auto_merge,
            "max_calls": cfg.max_calls,
            "max_tokens": cfg.max_tokens,
        },
        "runs": runs[:40],
    }


def set_paused(flag: bool):
    cfg = load_config()
    kill = REPO_ROOT / cfg.kill_file
    if flag:
        kill.touch()
    else:
        kill.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "FactoryUI"

    def log_message(self, *args):  # keep the terminal quiet
        pass

    def _host_ok(self) -> bool:
        return urlsplit("//" + (self.headers.get("Host") or "")).hostname in LOCAL_HOSTS

    def _send(self, status: int, body: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, status: int = 200):
        self._send(status, json.dumps(payload).encode(), "application/json")

    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            return self._json(build_state())
        rel = "index.html" if path == "/" else path.lstrip("/")
        target = (STATIC / rel).resolve()
        if not target.is_relative_to(STATIC) or not target.is_file():
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def do_POST(self):
        # Same-origin only: a web page elsewhere must not be able to pause the factory.
        origin = self.headers.get("Origin", "")
        if not self._host_ok() or (origin and urlsplit(origin).hostname not in LOCAL_HOSTS):
            return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
        if self.path.split("?", 1)[0] == "/api/pause":
            length = int(self.headers.get("Content-Length") or 0)
            try:
                flag = bool(json.loads(self.rfile.read(length) or b"{}").get("paused"))
            except (ValueError, AttributeError):
                return self._json({"error": "bad request"}, HTTPStatus.BAD_REQUEST)
            set_paused(flag)
            return self._json({"paused": flag})
        return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory.ui")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--demo", action="store_true",
                        help="show simulated runs instead of the real event log")
    args = parser.parse_args(argv)
    if args.demo:
        from factory.ui import demo
        demo.start()
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Factory dashboard: http://localhost:{args.port}"
          f"{'  (demo data)' if args.demo else ''}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
