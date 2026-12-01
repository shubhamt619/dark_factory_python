import pytest

from factory import agents, specs, specwriter


def spec_text(title, goal, status="done"):
    return (f"# {title}\nStatus: {status}\n\n## Goal\n{goal}\n\n## Acceptance criteria\n"
            "- It works.\n")


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "SPECS_DIR", tmp_path)
    (tmp_path / "0008-clear-command.md").write_text(spec_text(
        "Clear command", "Let users remove every completed item in one command."))
    (tmp_path / "0002-list-filters.md").write_text(spec_text(
        "List filters", "Let users show only pending or only completed items."))
    return tmp_path


def test_same_title_is_a_duplicate(folder):
    dup = specs.find_duplicate(spec_text("Clear command", "Remove done things.", "todo"))
    assert dup and dup.path.name == "0008-clear-command.md"


def test_similar_title_and_goal_is_a_duplicate(folder):
    text = spec_text("Clear completed items", "Let users remove every completed item at once.", "todo")
    assert specs.find_duplicate(text).path.name == "0008-clear-command.md"


def test_a_different_feature_is_not(folder):
    assert specs.find_duplicate(spec_text("Sort command", "Let users sort the list.", "todo")) is None
    # shares the word "list" and "completed" with an old spec, but asks for something else
    assert specs.find_duplicate(spec_text("Export completed items", "Write them to a file.", "todo")) is None


def test_the_spec_itself_is_ignored(folder):
    text = (folder / "0008-clear-command.md").read_text()
    assert specs.find_duplicate(text, ignore="0008-clear-command.md") is None


class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def chat(self, system, user, label="llm", **kw):
        self.prompts.append(user)
        return self.replies.pop(0)


def patch_agent(monkeypatch):
    monkeypatch.setattr(agents, "repo_snapshot", lambda paths=(): "")
    monkeypatch.setattr(agents.git_ops, "claimed_spec_numbers", list)


def test_spec_agent_asks_again_after_a_duplicate(folder, monkeypatch):
    patch_agent(monkeypatch)
    llm = FakeLLM(spec_text("Clear command", "Remove done.", "todo"),
                  spec_text("Sort command", "Let users sort the list.", "todo"))
    spec = agents.spec_agent(llm)
    assert spec.title == "Sort command" and spec.number == 9
    assert "repeats the existing spec 0008-clear-command.md" in llm.prompts[1]


def test_spec_agent_gives_up_cleanly_when_it_only_repeats_itself(folder, monkeypatch):
    patch_agent(monkeypatch)
    dup = spec_text("Clear command", "Remove done.", "todo")
    with pytest.raises(agents.NoNewSpec):
        agents.spec_agent(FakeLLM(dup, dup))
    assert sorted(p.name for p in folder.glob("*.md")) == [
        "0002-list-filters.md", "0008-clear-command.md"]   # nothing was written


def test_dashboard_draft_of_a_duplicate_becomes_a_revision(folder):
    reply = "ACTION: new\n" + spec_text("Clear command", "Remove completed items.", "todo")
    draft = specwriter.parse_reply(reply, None)
    assert draft.action == "update" and draft.file == "0008-clear-command.md"
    assert draft.previous and "Let users remove every completed item" in draft.previous
