import json
import os
from types import SimpleNamespace

import pytest

from factory import events
from factory import run as factory_run
from factory.ui import server


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    """Point the event log and run lock at a temp dir."""
    monkeypatch.setattr(events, "STATE_DIR", tmp_path)
    monkeypatch.setattr(events, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(events, "LOCK_FILE", tmp_path / "run.lock")
    monkeypatch.delenv("FACTORY_RUN_ID", raising=False)
    server._summary_cache.clear()
    yield tmp_path
    events._path = None


def only_run(state_dir):
    [path] = sorted((state_dir / "runs").glob("*.jsonl"))
    return path


def test_run_summary(state_dir):
    events.start_run(base_url="u", base_branch="main", budget={"max_calls": 3, "max_tokens": 9})
    events.emit("model", model="m")
    events.stage("spec", "running")
    events.stage("spec", "ok", number=1, title="Delete command", text="# Delete command")
    events.emit("branch", branch="factory/0001-delete-command")
    events.emit("budget", calls=2, tokens=500, max_calls=3, max_tokens=9)
    events.stage("review", "warn", verdict="request_changes", summary="s", comments=["c"])
    events.stage("review", "ok", verdict="approve", summary="s2", comments=[])
    events.stage("pr", "ok", url="https://github.com/o/r/pull/7")
    events.stage("merge", "ok")
    events.log("hello")
    events.end_run("ok", "Review: approve")

    s = server.summarize(only_run(state_dir))
    assert s["status"] == "ok"
    assert s["spec"] == {"number": 1, "title": "Delete command"}
    assert s["branch"] == "factory/0001-delete-command"
    assert s["model"] == "m"
    assert (s["calls"], s["tokens"]) == (2, 500)
    assert s["verdict"] == "approve"
    assert s["pr"] == "https://github.com/o/r/pull/7"
    assert s["merged"] is True
    json.dumps(s)  # served to the UI as JSON


def test_unfinished_run_without_live_lock_is_interrupted(state_dir):
    events.start_run()
    events.stage("implement", "running")
    events._path = None  # the process "died" without run_end
    assert server.summarize(only_run(state_dir))["status"] == "interrupted"


def test_unfinished_run_holding_the_lock_is_running(state_dir):
    assert events.acquire_lock() is None
    events.start_run()
    events.stage("implement", "running")
    assert server.summarize(only_run(state_dir))["status"] == "running"
    events.release_lock()


def test_reader_skips_garbage(state_dir):
    path = state_dir / "x.jsonl"
    path.write_text('not json\n{"ts": 1, "type": "log", "msg": "ok"}\n\n')
    assert [e["msg"] for e in server.read_events(path)] == ["ok"]
    assert server.read_events(state_dir / "missing.jsonl") == []


def test_emit_never_raises_when_unwritable(state_dir, monkeypatch):
    events.start_run()
    monkeypatch.setattr(events, "_path", state_dir)  # a directory, not a file
    events.log("still fine")


def test_progress_events_are_throttled(state_dir):
    events.start_run()
    for i in range(50):
        events.llm_progress("implementer", i, 1.0)
    events.llm_progress("implementer", 99, 2.0, done=True)
    llm = [e for e in server.read_events(only_run(state_dir)) if e["type"] == "llm"]
    assert len(llm) <= 3
    assert llm[-1]["node"] == "implement" and llm[-1]["done"] is True


def test_run_lock(state_dir):
    assert events.acquire_lock() is None
    assert events.lock_holder() == os.getpid()
    assert events.acquire_lock() is None  # re-entrant for the same process (self-update)
    events.release_lock()
    assert events.lock_holder() is None

    (state_dir / "run.lock").write_text("1")  # pid 1 is always alive
    assert events.acquire_lock() == 1
    (state_dir / "run.lock").write_text("999999999")  # stale: no such process
    assert events.acquire_lock() is None
    events.release_lock()


def test_run_once_records_a_merged_run(state_dir, monkeypatch):
    spec = SimpleNamespace(path=SimpleNamespace(name="0001-x.md"), number=1, title="X", text="# X",
                           branch="factory/0001-x", mark_done=lambda: None)
    review = SimpleNamespace(verdict="approve", summary="ok", comments=[],
                             markdown=lambda model: "md", feedback=lambda: "")

    def spec_agent(llm, name=None):
        events.stage("spec", "ok", number=1, title="X")
        return spec

    monkeypatch.setattr(factory_run, "git", lambda *a, **k: "")
    monkeypatch.setattr(factory_run.git_ops, "is_clean", lambda: True)
    monkeypatch.setattr(factory_run.git_ops, "has_gh", lambda: True)
    monkeypatch.setattr(factory_run.git_ops, "open_pr_for", lambda b: None)
    monkeypatch.setattr(factory_run.git_ops, "free_branch_name", lambda b: b)
    monkeypatch.setattr(factory_run.git_ops, "diff", lambda base: "")
    monkeypatch.setattr(factory_run.git_ops, "wait_for_checks", lambda pr, t: "pass")
    monkeypatch.setattr(factory_run.git_ops, "run", lambda *a, **k: SimpleNamespace(
        stdout="https://github.com/o/r/pull/1\n", returncode=0, stderr=""))
    monkeypatch.setattr(factory_run, "LLM", lambda cfg, budget: SimpleNamespace(
        model="test-model", resolve_model=lambda: "test-model", model_for=lambda role: "test-model"))
    monkeypatch.setattr(factory_run.agents, "spec_agent", spec_agent)
    monkeypatch.setattr(factory_run.agents, "implementer", lambda *a, **k: SimpleNamespace(
        ok=True, attempts=1, files=["todo/core.py"], test_output=""))
    monkeypatch.setattr(factory_run.agents, "reviewer", lambda *a, **k: review)
    monkeypatch.setattr(factory_run, "paused", lambda cfg: False)
    monkeypatch.setattr(factory_run.sync, "sync_base", lambda base: "current")
    monkeypatch.setattr(factory_run.sync, "sync_open_prs", lambda llm, cfg: [])
    monkeypatch.setattr(factory_run.sync, "merge_base",
                        lambda llm, cfg, context="": factory_run.sync.SyncResult("current"))
    monkeypatch.setattr(factory_run.git_ops, "fetch", lambda *refs: False)

    assert factory_run.main(["--once"]) == 0

    path = only_run(state_dir)
    s = server.summarize(path)
    assert s["status"] == "ok" and s["merged"] is True
    assert s["pr"] == "https://github.com/o/r/pull/1"
    assert s["spec"]["title"] == "X"
    stages = {}
    for e in server.read_events(path):
        if e["type"] == "stage":
            stages[e["node"]] = e["status"]
    assert stages == {"spec": "ok", "review": "ok", "pr": "ok", "ci": "ok", "merge": "ok"}
    assert events.lock_holder() is None  # released at the end of the run


def test_start_run_reports_a_run_that_dies_before_recording(state_dir, monkeypatch):
    monkeypatch.setattr(server, "LAUNCH_LOG", state_dir / "launcher.log")
    monkeypatch.setattr(server, "REPO_ROOT", state_dir)
    monkeypatch.setattr(server, "paused", lambda cfg: False)
    monkeypatch.setattr(server.git_ops, "is_clean", lambda: True)

    def fake_popen(cmd, **kw):
        kw["stdout"].write("[factory] error: git pull failed\n")
        kw["stdout"].flush()
        return SimpleNamespace(pid=1, returncode=1, poll=lambda: 1)

    monkeypatch.setattr(server.subprocess, "Popen", fake_popen)
    code, body = server.start_run()
    assert code == 500 and "git pull failed" in body["error"]


def test_restart_after_self_update_continues_the_same_run(state_dir):
    first = events.start_run()
    events._path = None  # os.execv: same process, fresh module state, env kept
    assert events.start_run() == first
    assert len(list((state_dir / "runs").glob("*.jsonl"))) == 1


def test_run_that_fails_before_any_step_is_recorded(state_dir, monkeypatch):
    import subprocess

    def broken_git(*args, **kwargs):
        raise subprocess.CalledProcessError(
            128, ["git", *args], stderr="fatal: 'main' is already used by worktree at '/x'\n")

    monkeypatch.setattr(factory_run, "paused", lambda cfg: False)
    monkeypatch.setattr(factory_run.git_ops, "is_clean", lambda: True)
    monkeypatch.setattr(factory_run, "git", broken_git)

    assert factory_run.main(["--once"]) == 1
    s = server.summarize(only_run(state_dir))
    assert s["status"] == "fail"
    assert "already used by worktree" in s["msg"]
    assert events.lock_holder() is None
