import json
import subprocess

import pytest

from factory import agents, git_ops, issues, jobs, specs, specwriter
from factory.ui import server

BODY = "\n## Goal\nG.\n\n## Acceptance criteria\n- It works.\n"


def write(folder, name, status, extra=""):
    (folder / name).write_text(f"# {name[5:-3]}\nStatus: {status}\n{extra}{BODY}")


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "SPECS_DIR", tmp_path)
    monkeypatch.setattr(agents, "repo_snapshot", lambda paths=(): "")
    monkeypatch.setattr(server.events, "lock_holder", lambda: None)
    monkeypatch.setattr(jobs, "QUEUE_FILE", tmp_path / "q" / "queue.json")
    monkeypatch.setattr(server, "_jobs", jobs.Jobs())
    write(tmp_path, "0001-colors.md", "rejected")
    write(tmp_path, "0002-search.md", "todo")
    return tmp_path


def test_rejected_specs_are_never_run(folder):
    assert specs.next_todo().path.name == "0002-search.md"
    with pytest.raises(RuntimeError, match="is rejected"):
        agents.spec_agent(None, "0001-colors.md")


def test_the_dashboard_changes_a_status_both_ways(folder):
    for status in ("todo", "done", "rejected"):
        server.set_spec_status("0001-colors.md", status)
        assert specs.get("0001-colors.md").status == status
    for name, status in (("../x.md", "todo"), ("0001-colors.md", "maybe"), ("0009-no.md", "todo")):
        with pytest.raises(ValueError):
            server.set_spec_status(name, status)


def test_a_status_cannot_change_during_a_run_or_while_queued(folder, monkeypatch):
    monkeypatch.setattr(server.events, "lock_holder", lambda: 1)
    with pytest.raises(ValueError, match="in progress"):
        server.set_spec_status("0001-colors.md", "todo")
    monkeypatch.setattr(server.events, "lock_holder", lambda: None)
    server._jobs._items = [{"file": "0002-search.md", "state": "queued"}]
    with pytest.raises(ValueError, match="queue"):
        server.set_spec_status("0002-search.md", "rejected")


def test_a_removal_rejects_the_old_spec_when_it_is_done(folder):
    write(folder, "0001-colors.md", "done")
    write(folder, "0003-remove-colors.md", "todo", "Rejects: 0001-colors.md\nRejects: ../../etc\n")
    specs.get("0003-remove-colors.md").mark_done()
    assert specs.get("0003-remove-colors.md").status == "done"
    assert specs.get("0001-colors.md").status == "rejected" and specs.get("0002-search.md").status == "todo"


def intent(**kw):
    return issues.parse_intent(json.dumps({"clear": True, "kind": "remove", "summary": "s", **kw}))


def test_only_existing_specs_of_a_removal_are_accepted(folder):
    assert intent(specs=["0001-colors.md", "0009-no.md", 3])["specs"] == ["0001-colors.md"]
    assert intent(kind="change", specs=["0001-colors.md"])["specs"] == []
    assert intent(specs="0001-colors.md")["specs"] == []


def test_the_model_cannot_add_its_own_rejects_lines():
    text = issues.link_issue("# T\nStatus: todo\nRejects: 0002-search.md\n" + BODY, 7, ["0001-colors.md"])
    assert specs.REJECTS_RE.findall(text) == ["0001-colors.md"] and issues.issue_of(text) == 7
    assert specs.REJECTS_RE.findall(specwriter.validate(text)) == ["0001-colors.md"]


def test_an_approved_removal_is_a_new_spec_never_a_rewrite_of_the_old_one(folder, monkeypatch):
    monkeypatch.setattr(issues, "STATE_FILE", folder / "q" / "issues.json")
    monkeypatch.setattr(issues, "LLM", lambda *a: type("L", (), {"resolve_model": lambda self: "m"})())
    monkeypatch.setattr(specwriter, "draft_spec", lambda llm, req: specwriter.Draft(
        "update", "0001-colors.md", "Remove colors", "# Remove colors\nStatus: todo\n" + BODY))
    seen = []

    class Queue:
        def enqueue(self, *args):
            seen.append(args)
            return {"id": "q", "file": "0003-remove-colors.md"}

    item = {"number": 7, "title": "t", "body": "", "answers": [], "kind": "remove", "summary": "s",
            "specs": ["0001-colors.md"], "state": "drafting"}
    issues.Issues(Queue())._draft(item)
    [(action, file, text, run)] = seen
    assert (action, file, run) == ("new", None, True) and "Rejects: 0001-colors.md" in text
    assert item["state"] == "queued"


def test_local_status_edits_survive_a_branch_switch(tmp_path, monkeypatch):
    def g(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, check=True,
                       capture_output=True)

    monkeypatch.setattr(git_ops, "REPO_ROOT", tmp_path)
    (tmp_path / "specs").mkdir()
    write(tmp_path / "specs", "0001-a.md", "todo")
    g("init", "-q", "-b", "main")
    g("add", ".")
    g("commit", "-qm", "x")
    write(tmp_path / "specs", "0001-a.md", "rejected")
    with git_ops.specs_set_aside():
        assert "Status: todo" in (tmp_path / "specs" / "0001-a.md").read_text()
        g("reset", "--hard")
    assert "Status: rejected" in (tmp_path / "specs" / "0001-a.md").read_text()
