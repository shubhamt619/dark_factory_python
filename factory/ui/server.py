"""Local web UI for the factory: python -m factory.ui [--port 8787] [--open]

Serves a live view of factory runs from .factory/runs/*.jsonl and lets you start a run or
flip the kill switch. Stdlib only; binds to 127.0.0.1.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from factory import events, git_ops, issues, jobs, specs
from factory.config import REPO_ROOT, load_config, paused
from factory.ui import settings as ui_settings

STATIC = Path(__file__).resolve().parent / "static"
LAUNCH_LOG = events.STATE_DIR / "launcher.log"


# --------------------------------------------------------------------------- data

_jobs: jobs.Jobs | None = None


def get_jobs() -> jobs.Jobs:
    """Drafting and the run queue. FACTORY_UI_DEMO=1 fakes both (no model, no runs)."""
    global _jobs
    if _jobs is None:
        _jobs = jobs.Jobs(demo=os.environ.get("FACTORY_UI_DEMO") == "1")
    return _jobs

_issues: issues.Issues | None = None


def get_issues() -> issues.Issues:
    """GitHub issues as requests. The watcher itself is only started by main()."""
    global _issues
    if _issues is None:
        _issues = issues.Issues(get_jobs())
    return _issues


def set_spec_status(name: str, status: str) -> dict:
    """Change a spec's status in specs/. The next run commits it, like any saved spec."""
    spec = specs.get(name)
    if spec is None:
        raise ValueError("That spec does not exist.")
    if status not in specs.STATUSES:
        raise ValueError("Unknown status.")
    if events.lock_holder():
        raise ValueError("A run is in progress. Change the status when it has finished.")
    if any(q["file"] == name and q["state"] in ("queued", "running") for q in get_jobs().snapshot()):
        raise ValueError("This spec is in the queue. Cancel it there first.")
    spec.set_status(status)
    return {"file": name, "status": status}


def read_events(path: Path) -> list[dict]:
    out = []
    try:
        with path.open() as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass  # a line being written right now
    except OSError:
        pass
    return out


_summary_cache: dict[str, tuple[float, dict]] = {}


def summarize(path: Path) -> dict:
    mtime = path.stat().st_mtime
    cached = _summary_cache.get(path.name)
    if cached and cached[0] == mtime:
        return cached[1]
    s = {"id": path.stem, "status": "running", "spec": None, "branch": None, "pr": None,
         "verdict": None, "model": None, "started": None, "ended": None, "calls": 0,
         "tokens": 0, "msg": ""}
    pid = None
    for e in read_events(path):
        t = e.get("type")
        if t == "run_start":
            s["started"], pid = e["ts"], e.get("pid")
        elif t == "model":
            s["model"] = e.get("model")
        elif t == "branch":
            s["branch"] = e.get("branch")
        elif t == "budget":
            s["calls"], s["tokens"] = e.get("calls", 0), e.get("tokens", 0)
        elif t == "stage" and e.get("node") == "spec" and e.get("status") == "ok":
            s["spec"] = {"number": e.get("number"), "title": e.get("title")}
        elif t == "stage" and e.get("node") == "review" and e.get("verdict"):
            s["verdict"] = e["verdict"]
        elif t == "stage" and e.get("node") == "pr" and e.get("url"):
            s["pr"] = e["url"]
        elif t == "stage" and e.get("node") == "merge" and e.get("status") == "ok":
            s["merged"] = True
        elif t == "run_end":
            s["status"], s["ended"], s["msg"] = e.get("status"), e["ts"], e.get("msg", "")
    if s["status"] == "running" and pid and events.lock_holder() != pid:
        s["status"] = "interrupted"
    _summary_cache[path.name] = (mtime, s)
    return s


def list_runs(limit: int = 60) -> list[dict]:
    if not events.RUNS_DIR.exists():
        return []
    paths = sorted(events.RUNS_DIR.glob("*.jsonl"))
    runs = [summarize(p) for p in paths]
    for i, r in enumerate(runs, 1):
        r["n"] = i
    return list(reversed(runs))[:limit]


_server_probe: dict = {"at": 0.0, "value": None}


def probe_model_server(cfg) -> dict:
    """Is the model server reachable? Cached for 15s so the UI can poll freely."""
    if time.time() - _server_probe["at"] < 15 and _server_probe["value"]:
        return _server_probe["value"]
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    req = urllib.request.Request(cfg.base_url.rstrip("/") + "/models", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            models = [m["id"] for m in json.loads(resp.read()).get("data", [])]
        value = {"ok": True, "models": models}
    except urllib.error.HTTPError as e:
        value = {"ok": False, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        value = {"ok": False, "error": str(getattr(e, "reason", e))}
    previous = _server_probe["value"]
    if not value["ok"] and previous and previous["ok"] and events.lock_holder():
        # A busy local model server can be slow to answer while a run is streaming from it.
        value = {**previous, "busy": True}
    _server_probe.update(at=time.time(), value=value)
    return value


def served_models() -> list[str]:
    return probe_model_server(load_config()).get("models") or []


def repo_name() -> str:
    url = git_ops.git("remote", "get-url", "origin", check=False).removesuffix(".git")
    if "github.com" in url:
        return url.split("github.com", 1)[1].lstrip(":/")
    return REPO_ROOT.name


def state() -> dict:
    cfg = load_config()
    server = probe_model_server(cfg)
    model = cfg.model
    if model == "auto" and server.get("models"):
        model = server["models"][0]
    return {
        "repo": repo_name(),
        "checkout": git_ops.git("rev-parse", "--abbrev-ref", "HEAD", check=False),
        "paused": paused(cfg),
        "running": events.lock_holder(),
        "server": {**server, "base_url": cfg.base_url},
        "config": {
            "model": model, "max_calls": cfg.max_calls, "max_tokens": cfg.max_tokens,
            "max_attempts": cfg.max_attempts, "review_rounds": cfg.review_rounds,
            "auto_merge": getattr(cfg, "auto_merge", False), "checks": list(cfg.checks),
            "base_branch": cfg.base_branch,
        },
        "specs": [{"number": s.number, "title": s.title, "status": s.status,
                   "file": s.path.name} for s in specs.all_specs()],
        "runs": list_runs(),
        "queue": get_jobs().snapshot(),
        "issues": get_issues().snapshot(),
    }


# --------------------------------------------------------------------------- actions

_launch_lock = threading.Lock()


def start_run() -> tuple[int, dict]:
    cfg = load_config()
    if paused(cfg):
        return 409, {"error": "The factory is paused. Resume it first."}
    with _launch_lock:
        if events.lock_holder():
            return 409, {"error": "A run is already in progress."}
        if not git_ops.is_clean():
            return 409, {"error": "The working tree has uncommitted changes."}
        events.STATE_DIR.mkdir(parents=True, exist_ok=True)
        log = LAUNCH_LOG.open("a")
        log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} run started from the UI\n")
        log.flush()
        before = set(events.RUNS_DIR.glob("*.jsonl")) if events.RUNS_DIR.exists() else set()
        proc = subprocess.Popen(
            [sys.executable, "-m", "factory.run", "--once"], cwd=REPO_ROOT,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        # Wait until the run shows up (a new event file) or the process dies. A run that exits
        # before it records anything (dirty tree, git pull failure, ...) must not look like success.
        for _ in range(150):
            started = events.RUNS_DIR.exists() and set(events.RUNS_DIR.glob("*.jsonl")) - before
            if started or proc.poll() is not None:
                break
            time.sleep(0.1)
        if not (started or proc.poll() is None):
            tail = [ln for ln in LAUNCH_LOG.read_text(errors="replace").splitlines() if ln.strip()][-6:]
            return 500, {"error": f"The run exited right away (code {proc.returncode}): "
                                  + " | ".join(tail)[-600:]}
    return 202, {"pid": proc.pid}


def set_paused(value: bool) -> tuple[int, dict]:
    kill = REPO_ROOT / load_config().kill_file
    if value:
        kill.write_text("Paused from the factory UI.\n")
    else:
        kill.unlink(missing_ok=True)
    return 200, {"paused": paused(load_config())}


# --------------------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "factory-ui"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _allowed_host(self) -> bool:
        # Blocks DNS-rebinding: only answer requests addressed to this machine.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost", "[::1]")

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data):
        self._send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        if not self._allowed_host():
            return self._json(403, {"error": "forbidden host"})
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            return self._json(200, state())
        if path.startswith("/api/runs/") and "/files/" in path:
            run_id, _, name = path[len("/api/runs/"):].partition("/files/")
            file = (events.RUNS_DIR / run_id / name).resolve()
            ok = (run_id.replace("-", "").isdigit() and name.endswith(".png")
                  and file.is_relative_to(events.RUNS_DIR.resolve()) and file.is_file())
            return self._send(200, file.read_bytes(), "image/png") if ok else \
                self._json(404, {"error": "not found"})
        if path.startswith("/api/runs/"):
            run_id = path.rsplit("/", 1)[-1]
            file = events.RUNS_DIR / f"{run_id}.jsonl"
            if not run_id.replace("-", "").isdigit() or not file.exists():
                return self._json(404, {"error": "no such run"})
            return self._json(200, {"id": run_id, "events": read_events(file)})
        if path == "/api/insights":
            from factory import report  # report imports this module

            query = dict(p.split("=", 1) for p in self.path.partition("?")[2].split("&") if "=" in p)
            last = int(query["last"]) if query.get("last", "").isdigit() else None
            runs = report.collect(last)
            data = report.insights(runs)
            data["series"] = [{k: r[k] for k in ("id", "spec", "outcome", "secs", "tokens",
                                                 "calls", "attempts", "verdicts", "pr", "model",
                                                 "started")} for r in runs]
            return self._json(200, data)
        if path == "/api/settings":
            return self._json(200, ui_settings.get_settings(served_models()))
        if path.startswith("/api/specs/draft/"):
            status = get_jobs().draft_status(path.rsplit("/", 1)[-1])
            return self._json(200, status) if status else self._json(404, {"error": "no such draft"})
        if path in ("/", "/index.html"):
            path = "/index.html"
        file = (STATIC / path.lstrip("/")).resolve()
        if file.is_file() and file.is_relative_to(STATIC):
            ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            return self._send(200, file.read_bytes(), ctype)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        # The custom header forces a CORS preflight, which we never approve, so other
        # websites open in the browser cannot trigger runs.
        if not self._allowed_host() or self.headers.get("X-Factory-UI") != "1":
            return self._json(403, {"error": "forbidden"})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "bad json"})
        try:
            if self.path == "/api/specs/draft":
                draft_id = get_jobs().start_draft(str(body.get("prompt", "")), body.get("target") or None)
                return self._json(202, {"id": draft_id})
            if self.path == "/api/specs/save":
                item = get_jobs().enqueue(str(body.get("action", "")), body.get("file") or None,
                                          str(body.get("text", "")), bool(body.get("run")))
                return self._json(202, item)
            if self.path == "/api/specs/status":
                return self._json(200, set_spec_status(str(body.get("file", "")), str(body.get("status", ""))))
            if self.path == "/api/issues/check":
                get_issues().check_now()
                return self._json(202, {"checking": True})
            m = re.fullmatch(r"/api/issues/(\d{1,9})/(approve|dismiss|retry|answer)", self.path)
            if m:
                act = getattr(get_issues(), m.group(2))
                args = [str(body.get("text", ""))] if m.group(2) == "answer" else []
                return self._json(200, act(int(m.group(1)), *args))
            if self.path.startswith("/api/queue/") and self.path.endswith("/cancel"):
                ok = get_jobs().cancel(self.path.split("/")[3])
                return self._json(200 if ok else 409, {"canceled": ok})
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        if self.path == "/api/settings":
            try:
                return self._json(200, ui_settings.save(dict(body.get("changes") or {}),
                                                        served_models()))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if self.path == "/api/run":
            return self._json(*start_run())
        if self.path == "/api/pause":
            return self._json(*set_paused(bool(body.get("paused"))))
        return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory.ui")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--open", action="store_true", help="open the UI in a browser")
    args = parser.parse_args(argv)
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}"
    get_issues().start()
    print(f"Factory UI on {url}  (Ctrl-C to stop)", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
