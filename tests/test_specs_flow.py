import subprocess
import time

import pytest

from factory import git_ops, jobs, specs, specwriter
from factory import run as factory_run

GOOD = """# Search command
Status: done

## Goal
Find items by text.

## Acceptance criteria
- `todo search milk` lists items containing "milk", case-insensitively.
- No match prints `No matches` and exits 1.
"""


def test_validate_normalises_status_and_rejects_bad_specs():
    assert "Status: todo" in specwriter.validate(GOOD)
    assert specwriter.validate("# T\n\n## Acceptance criteria\n- one\n").splitlines()[1] == "Status: todo"
    with pytest.raises(ValueError):
        specwriter.validate("no title\n## Acceptance criteria\n- x")
    with pytest.raises(ValueError):
        specwriter.validate("# T\nStatus: todo\n\n## Acceptance criteria\nnothing here")


@pytest.fixture
def spec_dir(tmp_path, monkeypatch):
    d = tmp_path / "specs"
    d.mkdir()
    (d / "0001-delete-command.md").write_text("# Delete command\nStatus: done\n\n## Goal\nx\n")
    monkeypatch.setattr(specs, "SPECS_DIR", d)
    monkeypatch.setattr(jobs, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(jobs, "STATE_DIR", tmp_path / ".factory")
    monkeypatch.setattr(jobs, "QUEUE_FILE", tmp_path / ".factory" / "queue.json")
    monkeypatch.setattr(jobs, "RUNNER_LOG", tmp_path / ".factory" / "runner.log")
    return d


def test_parse_reply_new_update_pinned_and_unknown_target(spec_dir):
    new = specwriter.parse_reply("ACTION: new\n" + GOOD, None)
    assert (new.action, new.file, new.title) == ("new", None, "Search command")
    assert "Status: todo" in new.text

    upd = specwriter.parse_reply("ACTION: update 0001-delete-command.md\n" + GOOD, None)
    assert upd.action == "update" and upd.file == "0001-delete-command.md"
    assert "Delete command" in upd.previous

    # An update naming a spec that doesn't exist becomes a new spec instead of failing.
    assert specwriter.parse_reply("ACTION: update 0099-nope.md\n" + GOOD, None).action == "new"
    # A pinned spec always wins over what the model chose.
    pinned = specwriter.parse_reply("ACTION: new\n" + GOOD, "0001-delete-command.md")
    assert pinned.action == "update" and pinned.file == "0001-delete-command.md"


def test_queue_numbers_new_specs_and_runs_them_in_order(spec_dir, monkeypatch):
    calls = []
    monkeypatch.setattr(jobs.subprocess, "run", lambda cmd, **kw: (
        calls.append(cmd[-1]) or subprocess.CompletedProcess(cmd, 0)))
    monkeypatch.setattr(jobs.Jobs, "_wait_reason", lambda self, item: "")
    monkeypatch.setattr(jobs.Jobs, "_find_run", staticmethod(lambda since: {"id": "r1", "status": "ok", "merged": True}))
    q = jobs.Jobs(poll=0.01)
    first = q.enqueue("new", None, GOOD, run=True)
    second = q.enqueue("new", None, GOOD.replace("Search", "Sort"), run=False)
    assert first["file"] == "0002-search-command.md" and second["file"] == "0003-sort-command.md"

    deadline = time.time() + 5
    while time.time() < deadline and any(i["state"] in ("queued", "running") for i in q.snapshot()):
        time.sleep(0.02)
    states = {i["file"]: (i["state"], i["outcome"]) for i in q.snapshot()}
    assert states == {"0002-search-command.md": ("done", "merged"), "0003-sort-command.md": ("saved", None)}
    assert calls == ["0002-search-command.md"]  # the save-only item never started a run
    assert "Status: todo" in (spec_dir / "0002-search-command.md").read_text()
    assert (spec_dir / "0003-sort-command.md").exists()


def test_queued_item_can_be_canceled_and_update_needs_an_existing_spec(spec_dir, monkeypatch):
    monkeypatch.setattr(jobs.Jobs, "ensure_worker", lambda self: None)
    q = jobs.Jobs()
    item = q.enqueue("update", "0001-delete-command.md", GOOD, run=True)
    assert q.cancel(item["id"]) and not q.cancel(item["id"])
    assert q.snapshot()[0]["state"] == "canceled"
    with pytest.raises(ValueError):
        q.enqueue("update", "0042-missing.md", GOOD, run=True)


def test_failed_run_keeps_the_users_spec(tmp_path, monkeypatch):
    def sh(*args):
        subprocess.run(args, cwd=tmp_path, check=True, capture_output=True)

    sh("git", "init", "-q", "-b", "main")
    sh("git", "config", "user.email", "t@example.com")
    sh("git", "config", "user.name", "t")
    (tmp_path / "todo").mkdir()
    (tmp_path / "specs").mkdir()
    (tmp_path / "todo" / "core.py").write_text("x = 1\n")
    (tmp_path / "specs" / "0001-a.md").write_text("# A\nStatus: done\n")
    sh("git", "add", "-A")
    sh("git", "commit", "-qm", "init")
    monkeypatch.setattr(git_ops, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(factory_run, "REPO_ROOT", tmp_path)

    # The dashboard saved one new spec and edited an existing one; neither is committed.
    (tmp_path / "specs" / "0002-b.md").write_text("# B\nStatus: todo\n")
    (tmp_path / "specs" / "0001-a.md").write_text("# A\nStatus: todo\n")
    assert git_ops.is_clean()  # spec changes alone don't block a run

    sh("git", "checkout", "-qb", "factory/0002-b")
    (tmp_path / "todo" / "core.py").write_text("x = 2\n")  # the failed attempt
    (tmp_path / "todo" / "new.py").write_text("y = 1\n")
    factory_run.discard_branch("main", "factory/0002-b")

    assert (tmp_path / "specs" / "0002-b.md").read_text() == "# B\nStatus: todo\n"
    assert (tmp_path / "specs" / "0001-a.md").read_text() == "# A\nStatus: todo\n"
    assert (tmp_path / "todo" / "core.py").read_text() == "x = 1\n"
    assert not (tmp_path / "todo" / "new.py").exists()
    branches = subprocess.run(["git", "branch"], cwd=tmp_path, capture_output=True, text=True,
                              check=True).stdout
    assert "factory/0002-b" not in branches
    (tmp_path / "todo" / "core.py").write_text("dirty\n")
    assert not git_ops.is_clean()  # app changes still do


def test_dashboard_endpoints_draft_save_and_cancel(spec_dir, monkeypatch):
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from factory.ui import server

    monkeypatch.setenv("FACTORY_UI_DEMO", "1")
    monkeypatch.setattr(server, "_jobs", None)
    monkeypatch.setattr(jobs.Jobs, "ensure_worker", lambda self: None)  # keep items queued
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, body=None, header=True):
        headers = {"X-Factory-UI": "1"} if header else {}
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers=headers, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        assert call("/api/specs/draft", {"prompt": "add search"}, header=False)[0] == 403
        assert call("/api/specs/draft", {"prompt": "  "})[0] == 400
        code, started = call("/api/specs/draft", {"prompt": "Add a search command"})
        assert code == 202
        deadline = time.time() + 10
        while True:
            _, res = call("/api/specs/draft/" + started["id"])
            if res["status"] != "running" or time.time() > deadline:
                break
            time.sleep(0.1)
        assert res["status"] == "done" and res["draft"]["action"] == "new"

        code, item = call("/api/specs/save", {"action": "new", "text": res["draft"]["text"], "run": True})
        assert code == 202 and item["file"] == "0002-add-a-search-command.md" and item["state"] == "queued"
        assert call("/api/specs/save", {"action": "new", "text": "not a spec", "run": True})[0] == 400
        assert call("/api/queue/" + item["id"] + "/cancel", {})[1] == {"canceled": True}
        assert call("/api/queue/" + item["id"] + "/cancel", {})[0] == 409
    finally:
        httpd.shutdown()


def test_draft_spec_sends_context_and_never_honours_the_pause(spec_dir, monkeypatch):
    seen = {}

    class FakeLLM:
        def chat(self, system, user, label="llm", honor_pause=True, role=None):
            seen.update(system=system, user=user, honor_pause=honor_pause)
            return "ACTION: new\n" + GOOD

    monkeypatch.setattr(specwriter.agents, "repo_snapshot", lambda paths=(): "=== FILE: todo/core.py")
    draft = specwriter.draft_spec(FakeLLM(), "Add search")
    assert draft.action == "new" and draft.title == "Search command"
    assert "0001-delete-command.md" in seen["user"] and "Add search" in seen["user"]
    assert seen["honor_pause"] is False  # drafting a spec is fine while the factory is paused
