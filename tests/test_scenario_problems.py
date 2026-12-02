import sys

import pytest

from factory import agents, specs, specwriter, verify
from factory.config import Config

HEAD = "# Colors\nStatus: todo\n\n## Goal\nColor the list.\n\n## Acceptance criteria\n- It works.\n\n"
BAD = HEAD + """## Scenarios

### List completed items in green
$ todo add "Buy milk"
> Added #1
$ todo done 1
$ todo list
> \\033[32m[x] 1. Buy milk\\033[0m

### Second scenario carries ids over
$ todo add "Urgent task"
> Added #2
$ todo priority 2

### Search expects an item nobody added
$ todo search "Urgent"
> \\033[31m[ ] 2. Urgent task\\033[0m
"""
GOOD = HEAD + """## Scenarios

### Own items
$ todo add a
> Added #1
$ todo add a
> Error: Duplicate item
exit 1
$ todo add b
> Added #2
$ todo delete 9
> No item #9
exit 1
$ todo clear
$ todo add c
> Added #1
"""


def test_items_the_scenario_never_added_are_reported():
    problems = verify.scenario_problems(BAD)
    assert len(problems) == 2
    assert "carries ids over" in problems[0] and "#2" in problems[0] and "1 item(s)" in problems[0]
    assert "Search expects" in problems[1] and "0 item(s)" in problems[1]


def test_good_scenarios_error_cases_and_unknown_commands_are_not_reported():
    assert verify.scenario_problems(GOOD) == []
    imports = "## Scenarios\n### Import\n$ todo import x.txt\n$ todo done 3\n"
    assert verify.scenario_problems(imports) == []     # the new command may create items
    assert verify.scenario_problems("# No scenarios\n") == []


@pytest.mark.parametrize("spec", specs.all_specs(), ids=lambda s: s.path.name)
def test_specs_already_in_the_repo_are_accepted(spec):
    if spec.status == "done":
        assert verify.scenario_problems(spec.text) == []


class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def chat(self, system, user, label="llm", **kw):
        self.prompts.append(user)
        return self.replies.pop(0)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "SPECS_DIR", tmp_path)
    monkeypatch.setattr(agents, "repo_snapshot", lambda paths=(): "")
    return tmp_path


def test_a_run_stops_before_implementing_an_impossible_spec(folder):
    (folder / "0012-colors.md").write_text(BAD)
    with pytest.raises(RuntimeError, match="0012-colors.md has scenarios that cannot pass"):
        agents.spec_agent(FakeLLM(), "0012-colors.md")
    with pytest.raises(RuntimeError, match="cannot pass"):
        agents.spec_agent(FakeLLM())


def test_spec_agent_asks_again_for_a_corrected_draft(folder):
    llm = FakeLLM(BAD, GOOD)
    assert agents.spec_agent(llm).text == GOOD
    assert "starts from an empty list" in llm.prompts[1]
    (folder / "0001-colors.md").unlink()
    with pytest.raises(RuntimeError, match="cannot pass"):
        agents.spec_agent(FakeLLM(BAD, BAD))
    assert list(folder.glob("*.md")) == []


def test_dashboard_draft_is_corrected_and_saving_is_refused(folder):
    llm = FakeLLM("ACTION: new\n" + BAD, "ACTION: new\n" + GOOD)
    assert specwriter.draft_spec(llm, "color the list").text == GOOD
    assert "was rejected" in llm.prompts[1]
    with pytest.raises(ValueError, match="empty list"):
        specwriter.validate(BAD)


def test_missing_check_tools_stop_the_run_with_the_fix():
    agents.check_tools(Config(checks=("python -m pytest -q", "echo skipped")))
    with pytest.raises(RuntimeError) as e:
        agents.check_tools(Config(checks=("python -m no_such_tool check",)))
    assert "no_such_tool" in str(e.value) and sys.executable in str(e.value)


def test_guessed_argparse_messages_are_shortened():
    text = specwriter.validate(HEAD + "## Scenarios\n### Gone\n$ todo clear\n"
                               "> error: invalid choice: 'clear' (choose from 'add', 'done')\nexit 2\n")
    assert "\n> invalid choice: 'clear'\nexit 2\n" in text and "choose from" not in text
    assert "argparse" in agents.SPEC_SYSTEM and "argparse" in specwriter.SYSTEM
