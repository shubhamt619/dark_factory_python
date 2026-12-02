import pytest

from factory import verify

SPEC = """# Clear command
Status: todo

## Goal
Clear the list.

## Acceptance criteria
- something

## Scenarios

### Add then list
$ todo add milk
> Added #1
$ todo list
> milk
>! eggs

### Unknown command
$ todo frobnicate
exit 2
> invalid choice

## Notes
not part of the scenarios
$ todo add ignored
"""


def test_parse():
    s = verify.parse(SPEC)
    assert [x.name for x in s] == ["Add then list", "Unknown command"]
    first = s[0].steps
    assert first[0].command == "todo add milk" and first[0].expect == ["Added #1"]
    assert first[1].expect == ["milk"] and first[1].reject == ["eggs"] and first[1].exit == 0
    assert s[1].steps[0].exit == 2
    assert verify.parse("# No scenarios\nStatus: todo\n") == []


def test_scenarios_pass_against_the_real_cli():
    results = verify.run_all(SPEC)
    assert [r.ok for r in results] == [True, True], verify.feedback(results)
    assert "Added #1" in results[0].steps[0].output


def test_failures_are_reported_with_reasons():
    spec = """## Scenarios
### Wrong expectations
$ todo add milk
> Added #7
>! Added
exit 3
$ ls
"""
    [r] = verify.run_all(spec)
    assert not r.ok
    problems = r.steps[0].problems
    assert any("Added #7" in p for p in problems)
    assert any("NOT to contain 'Added'" in p for p in problems)
    assert any("exit code 3, got 0" in p for p in problems)
    assert "must start with `todo`" in r.steps[1].problems[0]  # no arbitrary shell commands
    text = verify.feedback([r])
    assert "Wrong expectations" in text and "Added #7" in text


def test_each_scenario_runs_in_its_own_fresh_folder():
    spec = "## Scenarios\n### One\n$ todo add a\n### Two\n$ todo list\n>! a\n"
    assert all(r.ok for r in verify.run_all(spec))


def test_terminal_screenshot_is_drawn_without_a_browser(tmp_path):
    pytest.importorskip("PIL")
    [r] = verify.run_all("## Scenarios\n### Add\n$ todo add milk\n> Added #1\n")
    [shot] = verify.capture_evidence("0001 Spec", [r], tmp_path)
    assert shot.name == "01-add.png" and r.screenshot == "01-add.png"
    assert shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"



def test_evidence_markdown_embeds_screenshots(monkeypatch, tmp_path):
    from factory import run as factory_run

    monkeypatch.setattr(factory_run, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(factory_run.git_ops, "repo_slug", lambda: "o/r")
    shot = tmp_path / "evidence" / "0012-count" / "01-count.png"
    ok = verify.ScenarioResult("Count", [verify.StepResult("todo count", "0 items", 0, [])])
    bad = verify.ScenarioResult("Broken", [verify.StepResult("todo x", "", 2, ["boom"])])
    md = factory_run.evidence_markdown({"results": [ok, bad], "files": [shot], "sha": "abc123"})
    assert "| Count | ✅ pass |" in md and "| Broken | ❌ fail |" in md
    assert "https://github.com/o/r/blob/abc123/evidence/0012-count/01-count.png?raw=true" in md


def test_escape_codes_in_expectations_are_decoded():
    out = "\x1b[32m[x] 1. Buy milk\x1b[0m"
    plain = verify.strip_ansi(out)
    assert verify.matches(r"\033[32m[x] 1. Buy milk\033[0m", out, plain)
    assert verify.matches(r"\e[32m[x]", out, plain)
    assert verify.matches("[x] 1. Buy milk", out, plain)       # plain text matches colored output
    assert not verify.matches(r"\033[31m[x]", out, plain)      # wrong color does not


def test_evidence_never_uses_a_browser_or_captures_the_screen(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    r = verify.ScenarioResult("Colored", [verify.StepResult("todo list", "\x1b[32m[x] 1. milk\x1b[0m", 0, [])])

    def no_processes(*args, **kwargs):
        raise AssertionError(f"drawing evidence must not start a process: {args}")

    monkeypatch.setattr(verify.subprocess, "run", no_processes)
    monkeypatch.setattr(verify.subprocess, "Popen", no_processes)
    [shot] = verify.capture_evidence("0001 Spec", [r], tmp_path)
    assert shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
