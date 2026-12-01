"""Structured run events for the factory UI.

Each run appends JSON lines to .factory/runs/<run_id>.jsonl. Event types:

  run_start  {run_id, model, base_url, base_branch, budget, pid}
  stage      {node, status, ...details}       node: spec|implement|checks|review|pr|ci|merge
  llm        {node, tokens, secs, rate, calls, budget_tokens}   (throttled progress)
  log        {msg}
  run_end    {status, msg, calls, tokens}      status: ok|fail|stopped|noop

Every event carries "ts" (unix seconds). Writing is best-effort: the factory never fails
because the event log could not be written.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from factory.config import REPO_ROOT

STATE_DIR = REPO_ROOT / ".factory"
RUNS_DIR = STATE_DIR / "runs"
LOCK_FILE = STATE_DIR / "run.lock"

# llm progress label -> canvas node
LABEL_NODES = {"spec agent": "spec", "implementer": "implement", "reviewer": "review"}

_path: Path | None = None
_last_progress = 0.0


def start_run(**meta) -> str:
    """Open a new run log. After a self-update restart (same process, FACTORY_RUN_ID set),
    keep writing to the same run instead of starting a second one."""
    global _path
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    resumed = os.environ.get("FACTORY_RUN_ID")
    if resumed and (RUNS_DIR / f"{resumed}.jsonl").exists():
        _path = RUNS_DIR / f"{resumed}.jsonl"
        return resumed
    run_id = time.strftime("%Y%m%d-%H%M%S")
    _path = RUNS_DIR / f"{run_id}.jsonl"
    os.environ["FACTORY_RUN_ID"] = run_id  # inherited across os.execv
    emit("run_start", run_id=run_id, pid=os.getpid(), **meta)
    return run_id


def emit(type_: str, **data):
    if _path is None:
        return
    try:
        with _path.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "type": type_, **data}) + "\n")
    except OSError:
        pass


def run_dir() -> Path | None:
    """Folder for this run's files (e.g. evidence screenshots), next to its event log."""
    if _path is None:
        return None
    folder = _path.with_suffix("")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def stage(node: str, status: str, **data):
    emit("stage", node=node, status=status, **data)


def log(msg: str):
    emit("log", msg=msg)


def llm_progress(label: str, tokens: int, secs: float, done: bool = False, **data):
    """Throttled to one event per second (plus the final one)."""
    global _last_progress
    now = time.monotonic()
    if not done and now - _last_progress < 1.0:
        return
    _last_progress = now
    rate = round(tokens / secs, 1) if secs else 0.0
    emit("llm", node=LABEL_NODES.get(label, label), tokens=tokens, secs=round(secs, 1),
         rate=rate, done=done, **data)


def end_run(status: str, msg: str = "", **data):
    global _path
    emit("run_end", status=status, msg=msg, **data)
    _path = None


# --------------------------------------------------------------------------- run lock

def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder() -> int | None:
    """PID of the factory run holding the lock, or None (stale locks are ignored)."""
    try:
        pid = int(LOCK_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    return pid if _alive(pid) else None


def acquire_lock() -> int | None:
    """Take the run lock. Returns None on success, or the PID of the run holding it."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = lock_holder()
            if holder == os.getpid():  # re-exec'd after a self-update keeps its PID
                return None
            if holder is not None:
                return holder
            LOCK_FILE.unlink(missing_ok=True)  # stale lock from a crashed run
            continue
        with os.fdopen(fd, "w") as f:
            f.write(str(os.getpid()))
        return None
    return lock_holder() or -1


def release_lock():
    if lock_holder() == os.getpid():
        LOCK_FILE.unlink(missing_ok=True)
