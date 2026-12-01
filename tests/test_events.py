import json
from types import SimpleNamespace

import pytest

from factory import events
from factory import run as factory_run


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("FACTORY_EVENTS_FILE", str(path))
    return path


def test_stage_lifecycle_and_review_summary(log_file):
    events.begin_run(model="m")
    events.stage("spec", "running")
    events.stage("spec", "ok", detail="Delete command")
    events.stage("checks", "running")
    events.stage("checks", "fail", detail="pytest")
    events.stage("checks", "running")
    events.stage("checks", "ok")
    events.stage("review", "fail", verdict="request_changes", summary="s", comments=["c"])
    events.stage("review", "ok", verdict="approve", summary="s2", comments=[])
    events.log("hello")
    events.end_run("done")

    [run] = events.summarize(events.read_events())
    assert run["status"] == "done"
    assert run["stages"]["spec"]["detail"] == "Delete command"
    assert run["stages"]["checks"]["runs"] == 2
    assert run["verdict"] == "approve" and run["revisions"] == 1
    assert [entry["msg"] for entry in run["log"]] == ["hello"]


def test_unfinished_run_with_dead_pid_is_interrupted(log_file):
    events.begin_run()
    events.stage("implement", "running")
    [run] = events.summarize(events.read_events(), alive=lambda pid: False)
    assert run["status"] == "interrupted"
    assert run["stages"]["implement"]["status"] == "fail"
    [live] = events.summarize(events.read_events(), alive=lambda pid: True)
    assert live["status"] == "running"


def test_reader_skips_garbage_and_missing_file(log_file):
    assert events.read_events() == []
    log_file.write_text('not json\n{"run": "a", "t": 1, "type": "run_start"}\n[1]\n')
    assert [e["run"] for e in events.read_events()] == ["a"]


def test_emit_never_raises_when_unwritable(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_EVENTS_FILE", str(tmp_path))  # a directory, not a file
    events.begin_run()
    events.log("still fine")


def test_run_once_records_a_merged_run(log_file, monkeypatch):
    spec = SimpleNamespace(path=SimpleNamespace(name="0001-x.md"), number=1, title="X",
                           branch="factory/0001-x", mark_done=lambda: None)
    review = SimpleNamespace(verdict="approve", summary="ok", comments=[],
                             markdown=lambda model: "md", feedback=lambda: "")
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
        resolve_model=lambda: "test-model"))
    monkeypatch.setattr(factory_run.agents, "spec_agent", lambda llm: spec)
    monkeypatch.setattr(factory_run.agents, "implementer", lambda *a, **k: SimpleNamespace(
        ok=True, attempts=1, files=["todo/core.py"], test_output=""))
    monkeypatch.setattr(factory_run.agents, "reviewer", lambda *a, **k: review)

    assert factory_run.run_once() == 0

    [run] = events.summarize(events.read_events(), alive=lambda pid: False)
    assert run["status"] == "merged"
    assert run["pr"] == "https://github.com/o/r/pull/1"
    assert run["spec"]["title"] == "X"
    assert {name: st["status"] for name, st in run["stages"].items() if name != "checks"} == {
        "spec": "ok", "implement": "ok", "review": "ok", "pr": "ok", "ci": "ok", "merge": "ok"}
    json.dumps(run)  # the dashboard serves this as JSON
