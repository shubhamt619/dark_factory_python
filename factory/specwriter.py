"""Turn a plain-English request into a spec: a new one, or a revision of an existing one."""
from __future__ import annotations

import re
from dataclasses import dataclass

from factory import agents, specs, verify
from factory.llm import LLM

SYSTEM = """You write small, testable specs for a Python CLI todo app. The user describes a
feature or change in plain English.

Decide: if the request refines, corrects or extends an existing spec that covers the same
feature, REVISE that spec and return it in full. Otherwise write a NEW spec. If the user pinned
a spec, always revise that one.

Reply in exactly this format, with nothing before or after it:

ACTION: new
(or: ACTION: update <filename of the existing spec>)
# <Short title>
Status: todo

## Goal
One or two sentences.

## Acceptance criteria
- 2 to 6 bullet points. Each must be checkable by a pytest test and use concrete inputs and
  outputs: command names, flags, messages, exit codes.

## Scenarios

### <short name of a user-visible situation>
$ todo <command and arguments>
> <text the output must contain>
exit <expected exit code, only when it is not 0>

Write 2 to 4 end-to-end scenarios a user would actually try, including at least one error
case. They are run for real against the `todo` CLI in a fresh empty folder, one command after
another, so set up the data each scenario needs with `todo add` first. Use `>! text` for text
that must NOT appear. Keep the existing scenarios when revising a spec, and adjust them only if
the change requires it.
EVERY scenario starts from an EMPTY list in a fresh folder: nothing carries over from another
scenario, and item ids restart at #1. Add the items each scenario needs inside that scenario.
An unknown command or a missing argument makes the app exit 2 with argparse's own message. Expect
only `> invalid choice` or `> the following arguments are required`, never the rest of that text.
Write terminal escape codes as `\\033[32m` (they are decoded before matching); text without
escape codes also matches colored output.

Do not revise a spec with `Status: rejected` unless the user asks for that feature again.
Keep it to one small feature. Do not write code. Do not contradict existing behaviour unless
the user asks for that."""

# argparse's wording around this differs ("argument cmd: ...", the list of choices), so a guess at
# the whole line can never match.
CHOICE_RE = re.compile(r"^> .*(invalid choice: '[^']*').*$", re.MULTILINE)


ACTION_RE = re.compile(r"^\s*ACTION:\s*(new|update)\b[ \t]*(\S+)?", re.IGNORECASE | re.MULTILINE)


@dataclass
class Draft:
    action: str          # "new" | "update"
    file: str | None     # existing filename for updates; None for new specs (named on save)
    title: str
    text: str
    previous: str | None = None

    def as_dict(self) -> dict:
        return {"action": self.action, "file": self.file, "title": self.title,
                "text": self.text, "previous": self.previous}


def validate(text: str) -> str:
    """Return the spec text normalised (Status: todo, trailing newline) or raise ValueError."""
    text = text.strip()
    if not text.startswith("# ") or len(text.splitlines()[0].strip()) < 3:
        raise ValueError("A spec must start with a '# Title' line.")
    if "## Acceptance criteria" not in text:
        raise ValueError("A spec needs an '## Acceptance criteria' section.")
    after = text.split("## Acceptance criteria", 1)[1]
    if not re.search(r"^\s*[-*] \S", after, re.MULTILINE):
        raise ValueError("Add at least one acceptance criterion as a '- ' bullet.")
    if len(text) > 20_000:
        raise ValueError("The spec is too long (20,000 characters at most).")
    text = CHOICE_RE.sub(r"> \1", text)
    problems = verify.scenario_problems(text)
    if problems:
        raise ValueError("\n".join(problems))
    if specs.STATUS_RE.search(text):
        text = specs.STATUS_RE.sub("Status: todo", text, count=1)
    else:
        first, _, rest = text.partition("\n")
        text = f"{first}\nStatus: todo\n{rest}"
    return text + "\n"


def parse_reply(reply: str, pinned: str | None) -> Draft:
    reply = re.sub(r"^```\w*\s*\n|\n```\s*$", "", reply.strip())
    m = ACTION_RE.search(reply)
    action, target = ("new", None)
    body = reply
    if m:
        action = m.group(1).lower()
        target = m.group(2)
        body = reply[m.end():]
    body = body[body.find("# "):] if "# " in body else body
    existing = {s.path.name: s for s in specs.all_specs()}
    if pinned:
        action, target = "update", pinned
    if action == "update" and target not in existing:
        action, target = "new", None
    text = validate(body)
    title = text.splitlines()[0].lstrip("# ").strip()
    if action == "new":
        dup = specs.find_duplicate(text)
        if dup:  # the app already has this: show it as a revision, never as a second copy
            action, target = "update", dup.path.name
    previous = existing[target].text if action == "update" else None
    return Draft(action, target, title, text, previous)


def draft_spec(llm: LLM, request: str, pinned: str | None = None) -> Draft:
    all_specs = specs.all_specs()
    listing = "\n\n".join(f"--- {s.path.name}\n{s.text.strip()}" for s in all_specs) or "(none yet)"
    listing += agents.in_flight_note()
    prompt = (f"Existing specs:\n\n{listing}\n\nCurrent code:\n\n{agents.repo_snapshot(('todo',))}\n\n"
              f"Request from the user:\n{request.strip()}\n")
    if pinned:
        prompt += f"\nThe user pinned this spec for revision: {pinned}\n"
    reply = llm.chat(SYSTEM, prompt, label="spec writer", role="spec", honor_pause=False)
    try:
        return parse_reply(reply, pinned)
    except ValueError as e:
        prompt += (f"\nYour previous reply was:\n{reply.strip()}\n\nIt was rejected:\n{e}\n"
                   "Reply again in the same format, corrected.\n")
        reply = llm.chat(SYSTEM, prompt, label="spec writer", role="spec", honor_pause=False)
        return parse_reply(reply, pinned)
