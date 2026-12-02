from factory import agents
from factory.config import Config


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def chat(self, system, user, label="llm", **kw):
        self.prompts.append(user)
        return self.replies.pop(0)


def setup(tmp_path, monkeypatch):
    (tmp_path / "todo").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "todo" / "core.py").write_text("X = 1\n")
    monkeypatch.setattr(agents, "REPO_ROOT", tmp_path)
    spec = type("S", (), {"path": type("P", (), {"name": "0001-a.md"})(), "text": "# A"})()
    return spec, Config(checks=("python -c pass",), max_attempts=3)


REVIEW = "Code review requested changes:\nAdd a test for the empty list."


def test_review_feedback_survives_a_reply_without_file_blocks(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    good = "=== FILE: tests/test_a.py\ndef test_a():\n    assert True\n=== END FILE"
    llm = FakeLLM("Looks fine to me, no change is needed.", good)
    result = agents.implementer(llm, cfg, spec, feedback=REVIEW, review_round=1)
    assert result.ok and result.attempts == 2
    retry = llm.prompts[1]
    assert "Add a test for the empty list." in retry           # the review is not lost
    assert "no change is needed" in retry                      # it sees what it said
    assert "ONLY the complete changed files" in retry


def test_failing_checks_keep_the_review_feedback_too(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    cfg.checks = ("python -c 'raise SystemExit(1)'",)
    cfg.max_attempts = 2
    bad = "=== FILE: tests/test_a.py\ndef test_a():\n    assert False\n=== END FILE"
    llm = FakeLLM(bad, bad)
    result = agents.implementer(llm, cfg, spec, feedback=REVIEW, review_round=1)
    assert not result.ok
    assert "Add a test for the empty list." in llm.prompts[1] and "pytest output" in llm.prompts[1]


REMOVAL = "# A\nStatus: todo\nRejects: 0012-colors.md\n"
REPLY = ("=== FILE: todo/core.py\nX = 2\n=== END FILE\n=== DELETE: tests/test_colors.py\n"
         "=== DELETE: todo/core.py\n=== DELETE: tests/../todo/core.py\n")


def test_a_removal_spec_can_delete_the_removed_features_tests(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    old = tmp_path / "tests" / "test_colors.py"
    old.write_text("def test_red():\n    assert False\n")
    spec.text = REMOVAL
    monkeypatch.setattr(agents, "on_base", lambda rel, cfg: True)
    result = agents.implementer(FakeLLM(REPLY), cfg, spec)
    assert result.ok and not old.exists() and "tests/test_colors.py" in result.files
    assert (tmp_path / "todo" / "core.py").read_text() == "X = 2\n"   # only test files can go


def test_other_specs_cannot_delete_tests(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    old = tmp_path / "tests" / "test_colors.py"
    old.write_text("def test_red():\n    pass\n")
    assert agents.implementer(FakeLLM(REPLY), cfg, spec).ok
    assert old.exists()


def test_a_file_cut_off_by_the_output_limit_is_not_written(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    cfg.checks = ("python -c 'import sys; sys.exit(open(\"todo/core.py\").read() != \"X = 3\\n\")'",)
    cut = "=== FILE: todo/core.py\nX = 2\n=== END FILE\n=== FILE: tests/test_a.py\ndef test"
    llm = FakeLLM(cut, "=== FILE: todo/core.py\nX = 3\n")
    chat = llm.chat

    def chat_and_flag(*args, **kw):
        reply = chat(*args, **kw)
        llm.truncated = reply == cut
        return reply

    llm.chat = chat_and_flag
    result = agents.implementer(llm, cfg, spec)
    assert result.ok and result.attempts == 2
    assert not (tmp_path / "tests" / "test_a.py").exists()
    assert "hit the output limit" in llm.prompts[1]
    assert "change that test too" in llm.prompts[1]


def test_llm_notices_a_reply_cut_off_by_the_output_limit(monkeypatch):
    import io
    import json

    from factory.llm import LLM, Budget

    def reply(reason):
        chunk = {"choices": [{"delta": {"content": "x"}, "finish_reason": reason}]}
        return io.BytesIO(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n".encode())

    reasons = ["length", "stop"]
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: reply(reasons.pop(0)))
    monkeypatch.setattr("factory.llm.paused", lambda cfg: False)
    llm = LLM(Config(stream=True), Budget(5, 1000))
    llm.chat("s", "u")
    assert llm.truncated
    llm.chat("s", "u")
    assert not llm.truncated


def test_a_run_cannot_delete_the_tests_it_wrote_itself(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    spec.text = REMOVAL
    monkeypatch.setattr(agents, "on_base", lambda rel, cfg: False)
    new = tmp_path / "tests" / "test_new.py"
    new.write_text("def test_new():\n    assert False\n")
    llm = FakeLLM("=== DELETE: tests/test_new.py", "=== FILE: todo/core.py\nX = 2\n=== END FILE")
    assert agents.implementer(llm, cfg, spec).ok
    assert new.exists() and "not deleted: tests/test_new.py" in llm.prompts[1]


def test_a_reply_without_files_does_not_lose_the_last_failure(tmp_path, monkeypatch):
    spec, cfg = setup(tmp_path, monkeypatch)
    cfg.checks = ("python -c 'raise SystemExit(\"boom-42\")'",)
    block = "=== FILE: todo/core.py\nX = 2\n=== END FILE"
    llm = FakeLLM(block, "I think it is fine.", block)
    agents.implementer(llm, cfg, spec)
    assert "no file blocks" in llm.prompts[2] and "boom-42" in llm.prompts[2]
