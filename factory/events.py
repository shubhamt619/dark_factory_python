"""Event log: the factory appends JSON lines, the dashboard (factory/ui) reads them.

Writing events never raises: observability must not be able to break a run.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from factory.config import REPO_ROOT

# Pipeline stages, in order. `checks` (ruff + pytest) happens inside `implement`.
STAGES = ("spec", "implement", "checks", "review", "pr", "ci", "merge")
READ_TAIL_BYTES = 4_000_000


def events_file() -> Path:
    override = os.environ.get("FACTORY_EVENTS_FILE")
    return Path(override) if override else REPO_ROOT / ".factory" / "events.jsonl"


class _Current:
    run_id: str | None = None
    outcome: str | None = None


_current = _Current()


def emit(type_: str, **data):
    rec = {"t": round(time.time(), 3), "run": _current.run_id, "type": type_, **data}
    try:
        path = events_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
    except OSError:
        pass


def begin_run(**meta) -> str:
    _current.run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    _current.outcome = None
    emit("run_start", pid=os.getpid(), **meta)
    return _current.run_id


def meta(**fields):
    emit("meta", **fields)


def stage(name: str, status: str, detail: str = "", **data):
    """status: running | ok | fail | skipped"""
    emit("stage", name=name, status=status, detail=detail, **data)


def log(msg: str, level: str = "info"):
    emit("log", msg=msg, level=level)


def set_outcome(outcome: str):
    _current.outcome = outcome


def end_run(default_outcome: str, **data):
    emit("run_end", outcome=_current.outcome or default_outcome, **data)
    _current.run_id = None
    _current.outcome = None


def budget_dict(budget) -> dict:
    return {"calls": budget.calls, "max_calls": budget.max_calls,
            "tokens": budget.tokens, "max_tokens": budget.max_tokens}


# ---------------------------------------------------------------- reading / reducing

def read_events(path: Path | None = None) -> list[dict]:
    path = path or events_file()
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > READ_TAIL_BYTES:
                f.seek(size - READ_TAIL_BYTES)
                f.readline()  # drop the partial first line
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict) and rec.get("run"):
            out.append(rec)
    return out


def pid_alive(pid) -> bool:
    if not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _new_stage() -> dict:
    return {"status": "pending", "detail": "", "runs": 0, "elapsed": 0.0,
            "started": None, "ended": None, "_since": None}


def summarize(events: list[dict], alive=pid_alive) -> list[dict]:
    """Fold the raw event stream into one summary per run, newest first."""
    runs: dict[str, dict] = {}
    for ev in events:
        rid = ev["run"]
        run = runs.get(rid)
        if run is None:
            run = runs[rid] = {
                "id": rid, "started": ev["t"], "ended": None, "pid": None,
                "outcome": None, "spec": None, "branch": None, "pr": None,
                "model": None, "budget": None, "reviews": [], "log": [],
                "stages": {name: _new_stage() for name in STAGES}, "_active": None,
            }
        kind = ev.get("type")
        if kind == "run_start":
            run["started"] = ev["t"]
            run["pid"] = ev.get("pid")
            for key in ("model", "base_branch", "repo"):
                run[key] = ev.get(key, run.get(key))
        elif kind == "meta":
            for key, val in ev.items():
                if key not in ("t", "run", "type") and val is not None:
                    run[key] = val
        elif kind == "stage":
            _apply_stage(run, ev)
        elif kind == "log":
            run["log"].append({"t": ev["t"], "msg": ev.get("msg", ""),
                               "level": ev.get("level", "info"), "stage": run["_active"]})
        elif kind == "run_end":
            run["ended"] = ev["t"]
            run["outcome"] = ev.get("outcome")
            for st in run["stages"].values():
                _close_stage(st, ev["t"])
                if st["status"] == "running":
                    st["status"] = "fail"

    out = []
    for run in runs.values():
        run.pop("_active", None)
        for st in run["stages"].values():
            st["live_since"] = st.pop("_since")
        if run["ended"] is None:
            run["status"] = "running" if alive(run["pid"]) else "interrupted"
            if run["status"] == "interrupted":
                for st in run["stages"].values():
                    st["live_since"] = None
                    if st["status"] == "running":
                        st["status"] = "fail"
        else:
            run["status"] = run["outcome"] or "done"
        run["verdict"] = run["reviews"][-1]["verdict"] if run["reviews"] else None
        run["revisions"] = max(0, len(run["reviews"]) - 1)
        out.append(run)
    out.sort(key=lambda r: r["started"], reverse=True)
    return out


def _close_stage(st: dict, t: float):
    if st["_since"] is not None:
        st["elapsed"] += max(0.0, t - st["_since"])
        st["_since"] = None


def _apply_stage(run: dict, ev: dict):
    st = run["stages"].get(ev.get("name"))
    if st is None:
        return
    status, t = ev.get("status"), ev["t"]
    if status == "running":
        _close_stage(st, t)
        st["runs"] += 1
        st["_since"] = t
        st["started"] = st["started"] or t
        run["_active"] = ev["name"]
    else:
        _close_stage(st, t)
        st["ended"] = t
        if ev["name"] == "checks":
            run["_active"] = "implement"  # the gate runs inside the implement stage
    st["status"] = status or st["status"]
    if ev.get("detail"):
        st["detail"] = ev["detail"]
    if ev.get("budget"):
        run["budget"] = ev["budget"]
    if ev["name"] == "review" and status in ("ok", "fail") and ev.get("verdict"):
        run["reviews"].append({
            "t": t, "verdict": ev["verdict"], "summary": ev.get("summary", ""),
            "comments": ev.get("comments", []), "model": ev.get("model"),
        })
