"""Simulated runs for `python -m factory.ui --demo`: previews the dashboard without a model."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

MODEL = "Qwen3.8-27B-Uncensored-MLX"
REPO = "acme/dark_factory_python"
_pid = os.getpid()


def _budget(calls, tokens):
    return {"calls": calls, "max_calls": 12, "tokens": tokens, "max_tokens": 200000}


class _Writer:
    """Appends events with explicit timestamps so history can be backdated."""

    def __init__(self, path: Path, run_id: str, t0: float):
        self.path, self.run, self.t = path, run_id, t0

    def at(self, dt: float, type_: str, **data):
        self.t += dt
        rec = {"t": round(self.t, 3), "run": self.run, "type": type_, **data}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def stage(self, dt, name, status, detail="", **data):
        self.at(dt, "stage", name=name, status=status, detail=detail, **data)

    def log(self, dt, msg, level="info"):
        self.at(dt, "log", msg=msg, level=level)


def _history(path: Path, now: float):
    # Run 1: merged after one revision round.
    w = _Writer(path, "20261201-140212-a1b2", now - 7200)
    w.at(0, "run_start", pid=999999, model=MODEL, base_branch="main", push=True)
    w.at(1, "meta", model=MODEL)
    w.stage(1, "spec", "running", "picking the next spec")
    w.at(0.2, "meta", spec={"file": "0001-delete-command.md", "number": 1, "title": "Delete command"},
         branch="factory/0001-delete-command")
    w.stage(0.1, "spec", "ok", "Delete command", budget=_budget(0, 0))
    w.log(0.1, f"server http://localhost:8000/v1 is up; model {MODEL}")
    w.stage(1, "implement", "running", "writing code and tests")
    w.log(0.1, "implementer attempt 1/3")
    w.stage(98, "checks", "running")
    w.stage(4, "checks", "ok", "2 checks passed")
    w.stage(0.5, "implement", "ok", "4 files, 1 attempt(s)", budget=_budget(1, 2740))
    w.log(0.1, "committed on factory/0001-delete-command: todo/cli.py, todo/core.py, tests/test_cli.py")
    w.stage(0.5, "review", "running", f"{MODEL} reviewing the diff")
    w.stage(24, "review", "fail", "changes requested", verdict="request_changes", model=MODEL,
            summary="Happy paths are covered, but nothing reloads the file after a delete, so a stale "
                    "on-disk id counter would go unnoticed.",
            comments=["After todos.delete(2), reload with TodoList(path) and assert add('d')['id'] == 3.",
                      "No test covers the legacy plain-list file format."],
            budget=_budget(2, 4310))
    w.log(0.1, "reviewer verdict: request_changes")
    w.log(0.1, "addressing review (round 1/1)")
    w.stage(0.2, "implement", "running", "revising (round 1)")
    w.log(0.1, "implementer attempt 1/3")
    w.stage(83, "checks", "running")
    w.stage(3, "checks", "ok", "2 checks passed")
    w.stage(0.3, "implement", "ok", "revision 1 done", budget=_budget(3, 7240))
    w.stage(0.3, "review", "running", f"{MODEL} reviewing the diff")
    w.stage(16, "review", "ok", "approved", verdict="approve", model=MODEL,
            summary="Counter is persisted with the items, legacy files migrate, and every criterion has "
                    "a test that would fail if it broke.", comments=[], budget=_budget(4, 11876))
    w.log(0.1, "reviewer verdict: approve")
    w.stage(2, "pr", "running", "pushing branch")
    w.at(3, "meta", pr="https://github.com/acme/dark_factory_python/pull/9")
    w.stage(0.1, "pr", "ok", "PR opened")
    w.log(0.1, "opened PR https://github.com/acme/dark_factory_python/pull/9")
    w.stage(0.5, "ci", "running", "waiting up to 600s")
    w.stage(41, "ci", "ok", "all checks passed")
    w.stage(0.5, "merge", "running", "squash merge")
    w.stage(2, "merge", "ok", "squash merged")
    w.log(0.1, "CI green and reviewer approved: merged")
    w.at(0.5, "run_end", outcome="merged", rc=0)

    # Run 2: spec drafted by the model; implementation never passed the checks.
    w = _Writer(path, "20261201-163540-c3d4", now - 3300)
    w.at(0, "run_start", pid=999999, model=MODEL, base_branch="main", push=True)
    w.stage(1, "spec", "running", "picking the next spec")
    w.at(40, "meta", spec={"file": "0003-due-dates.md", "number": 3, "title": "Due dates"})
    w.stage(0.1, "spec", "ok", "Due dates", budget=_budget(1, 980))
    w.stage(1, "implement", "running", "writing code and tests")
    for n in (1, 2, 3):
        w.log(0.1, f"implementer attempt {n}/3")
        w.stage(70, "checks", "running")
        w.stage(3, "checks", "fail", "python -m pytest -q")
    w.stage(0.3, "implement", "fail", "checks failed after 3 attempts", budget=_budget(4, 13902))
    w.log(0.1, "implementer failed after 3 attempts; discarding branch", level="error")
    w.at(0.5, "run_end", outcome="failed", rc=1)

    # Run 3: opened a PR, CI was red so nothing merged.
    w = _Writer(path, "20261201-171122-e5f6", now - 1500)
    w.at(0, "run_start", pid=999999, model=MODEL, base_branch="main", push=True)
    w.stage(1, "spec", "running", "picking the next spec")
    w.at(0.2, "meta", spec={"file": "0002-list-filters.md", "number": 2, "title": "List filters"},
         branch="factory/0002-list-filters")
    w.stage(0.1, "spec", "ok", "List filters", budget=_budget(0, 0))
    w.stage(1, "implement", "running", "writing code and tests")
    w.stage(88, "checks", "running")
    w.stage(4, "checks", "ok", "2 checks passed")
    w.stage(0.3, "implement", "ok", "3 files, 1 attempt(s)", budget=_budget(1, 2100))
    w.stage(0.3, "review", "running", f"{MODEL} reviewing the diff")
    w.stage(19, "review", "ok", "approved", verdict="approve", model=MODEL,
            summary="Flags are mutually exclusive and default behaviour is unchanged.", comments=[],
            budget=_budget(2, 3300))
    w.stage(2, "pr", "running", "pushing branch")
    w.at(3, "meta", pr="https://github.com/acme/dark_factory_python/pull/10")
    w.stage(0.1, "pr", "ok", "PR opened")
    w.stage(0.5, "ci", "running", "waiting up to 600s")
    w.stage(52, "ci", "fail", "fail")
    w.stage(0.1, "merge", "skipped", "CI was not green")
    w.log(0.1, "CI status is 'fail'; not merging", level="warn")
    w.at(0.5, "run_end", outcome="pr_open", rc=0)


def _play(path: Path, n: int):
    """One simulated run, played out in real time."""
    now = time.time()
    w = _Writer(path, time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-d{n:03d}", now)

    def step(dt, fn, *a, **k):
        time.sleep(dt)
        w.t = time.time()
        fn(0, *a, **k)

    w.at(0, "run_start", pid=_pid, model=MODEL, base_branch="main", push=True)
    step(1, w.stage, "spec", "running", "picking the next spec")
    step(3, w.log, f"server http://localhost:8000/v1 is up; model {MODEL}")
    w.at(0, "meta", spec={"file": "0004-search-command.md", "number": 4,
                           "title": "Search command"}, branch="factory/0004-search-command")
    step(1, w.stage, "spec", "ok", "Search command", budget=_budget(1, 1100))
    step(1, w.stage, "implement", "running", "writing code and tests")
    step(1, w.log, "implementer attempt 1/3")
    step(6, w.stage, "checks", "running")
    step(3, w.stage, "checks", "fail", "python -m ruff check --fix todo tests")
    step(1, w.log, "implementer attempt 2/3")
    step(6, w.stage, "checks", "running")
    step(3, w.stage, "checks", "ok", "2 checks passed")
    step(1, w.stage, "implement", "ok", "3 files, 2 attempt(s)", budget=_budget(3, 6400))
    step(1, w.stage, "review", "running", f"{MODEL} reviewing the diff")
    step(7, w.stage, "review", "ok", "approved", verdict="approve", model=MODEL,
         summary="Case-insensitive match, empty query returns nothing, and each is tested.",
         comments=[], budget=_budget(4, 9100))
    step(1, w.stage, "pr", "running", "pushing branch")
    w.at(0, "meta", pr="https://github.com/acme/dark_factory_python/pull/11")
    step(3, w.stage, "pr", "ok", "PR opened")
    step(1, w.stage, "ci", "running", "waiting up to 600s")
    step(14, w.stage, "ci", "ok", "all checks passed")
    step(1, w.stage, "merge", "running", "squash merge")
    step(3, w.stage, "merge", "ok", "squash merged")
    step(1, w.at, "run_end", outcome="merged", rc=0)


def _live(path: Path):
    n = 0
    while True:
        n += 1
        _play(path, n)
        time.sleep(25)


def start():
    path = Path(tempfile.mkdtemp(prefix="factory-demo-")) / "events.jsonl"
    os.environ["FACTORY_EVENTS_FILE"] = str(path)
    _history(path, time.time())
    threading.Thread(target=_live, args=(path,), daemon=True).start()
