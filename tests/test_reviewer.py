from pathlib import Path

from factory import agents, specs

SPEC = specs.Spec(Path("specs/0001-x.md"), 1, "x", "# X\nStatus: todo\n")


class FakeLLM:
    """Returns canned replies in order and records the prompts it was given."""

    model = "fake"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []
        self.temperatures = []

    def chat(self, system, user, label="llm", temperature=None, role=None):
        self.prompts.append(user)
        self.temperatures.append(temperature)
        return self.replies.pop(0)


def test_parses_clean_json():
    r = agents.parse_review('{"verdict": "approve", "summary": "ok", "comments": [], "notes": ["n"]}')
    assert (r.verdict, r.summary, r.notes) == ("approve", "ok", ["n"])


def test_parses_fenced_json():
    r = agents.parse_review('```json\n{"verdict": "request_changes", "summary": "s", "comments": ["c"]}\n```')
    assert r.verdict == "request_changes"
    assert r.comments == ["c"]


def test_recovers_from_unescaped_quotes():
    # The shape Qwen produced in a real run: raw double quotes inside the summary.
    reply = ('{"verdict": "request_changes",\n "summary": "_save now writes a {"items": ..., '
             '"next_id": ...} dict instead of a list.",\n "comments": ["add a legacy-file test"]}')
    r = agents.parse_review(reply)
    assert r.verdict == "request_changes"
    assert "next_id" in r.summary
    assert r.comments == ["add a legacy-file test"]


def test_unparseable_reply_returns_none():
    assert agents.parse_review("Looks fine to me!") is None


def test_reviewer_repairs_once_then_succeeds():
    llm = FakeLLM("I approve this.", '{"verdict": "approve", "summary": "ok", "comments": []}')
    r = agents.reviewer(llm, SPEC, "diff")
    assert r.verdict == "approve"
    assert len(llm.prompts) == 2
    assert llm.temperatures == [0.0, 0.0]


def test_reviewer_never_guesses_approval():
    llm = FakeLLM("I approve this.", "Still approve, trust me.")
    r = agents.reviewer(llm, SPEC, "diff")
    assert r.verdict == "request_changes"


def test_follow_up_round_carries_previous_comments():
    previous = agents.Review("request_changes", "s", ["persist next_id on delete"])
    llm = FakeLLM('{"verdict": "approve", "summary": "addressed", "comments": []}')
    agents.reviewer(llm, SPEC, "diff", previous=previous)
    assert "follow-up review" in llm.prompts[0]
    assert "persist next_id on delete" in llm.prompts[0]


def test_notes_appear_in_markdown_but_do_not_block():
    r = agents.Review("approve", "ok", [], ["consider a gap test"])
    assert "Non-blocking notes" in r.markdown("m")
    assert r.verdict == "approve"
