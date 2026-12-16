"""The three roles: spec agent, implementer, reviewer."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field

from factory import events, git_ops, specs, verify
from factory.config import REPO_ROOT, Config
from factory.llm import LLM

FILE_BLOCK_RE = re.compile(r"^=== FILE: (\S+)\s*\n(.*?)^=== END FILE\s*$", re.MULTILINE | re.DOTALL)
FILE_START_RE = re.compile(r"^=== FILE: (\S+)[ \t]*$", re.MULTILINE)
END_RE = re.compile(r"^=== END FILE[ \t]*$", re.MULTILINE)


def parse_file_blocks(reply: str) -> list[tuple[str, str]]:
    """(path, content) for each `=== FILE: path` block. Lenient about the end: a block ends at
    `=== END FILE`, at the next `=== FILE:` header, or at the end of the reply, because models
    regularly drop the final END marker. Markdown fences around a block are removed."""
    starts = list(FILE_START_RE.finditer(reply))
    blocks = []
    for i, m in enumerate(starts):
        stop = starts[i + 1].start() if i + 1 < len(starts) else len(reply)
        body = reply[m.end() + 1:stop]
        end = END_RE.search(body)
        if end:
            body = body[:end.start()]
        body = re.sub(r"\A```[\w-]*\n", "", body)
        body = re.sub(r"\n```\s*\Z", "\n", body.rstrip() + "\n")
        if body.strip():
            blocks.append((m.group(1), body))
    return blocks


def repo_snapshot(paths=("todo", "tests")) -> str:
    """All app + test source files, for the model's context."""
    parts = []
    for top in paths:
        for p in sorted((REPO_ROOT / top).rglob("*.py")):
            rel = p.relative_to(REPO_ROOT).as_posix()
            parts.append(f"=== FILE: {rel}\n{p.read_text()}=== END FILE")
    return "\n\n".join(parts)


# --------------------------------------------------------------------------- spec agent

SPEC_SYSTEM = """You write small, testable specs for a Python CLI todo app.
Reply with ONLY the spec markdown, in exactly this format:

# <Short title>
Status: todo

## Goal
One or two sentences.

## Acceptance criteria
- 2 to 4 testable bullet points.

## Scenarios

### <short name of a user-visible situation>
$ todo <command and arguments>
> <text the output must contain>
exit <expected exit code, only when it is not 0>

Write 2 to 4 scenarios that a user would actually try, including at least one error case.
Commands start with `todo` and run in a fresh empty folder, one after another, so set up the
data each scenario needs with `todo add` first. Use `>! text` for text that must NOT appear.
EVERY scenario starts from an EMPTY list in a fresh folder: nothing carries over from another
scenario, and item ids restart at #1. Add the items each scenario needs inside that scenario.
An unknown command or a missing argument makes the app exit 2 with argparse's own message. Expect
only `> invalid choice` or `> the following arguments are required`, never the rest of that text.
Write terminal escape codes as `\\033[32m` (they are decoded before matching); text without
escape codes also matches colored output.

The change must be small (one feature, a few dozen lines) and must not duplicate an existing spec.
Specs with `Status: rejected` are features nobody wants: never propose one again, even reworded."""


def in_flight_note() -> str:
    """Tell the spec writers about open PRs: that work is not merged yet but must not be repeated."""
    prs = git_ops.in_flight()
    if not prs:
        return ""
    return ("\n\nOpen pull requests (not merged yet; do NOT write a spec that repeats this work):\n"
            + "\n".join(f"- #{p['number']} {p['title']} ({p['branch']})" for p in prs))


class NoNewSpec(Exception):
    """The spec writer only came up with things the app already does."""


def spec_agent(llm: LLM, name: str | None = None) -> specs.Spec:
    """Return the spec named `name`, else the lowest-numbered todo spec, drafting a new one
    if none is left."""
    events.stage("spec", "running")
    if name:
        spec = specs.get(name)
        if spec is None:
            raise RuntimeError(f"spec {name} not found in specs/")
        if spec.status == "rejected":
            raise RuntimeError(f"spec {name} is rejected; set it to To do on the dashboard to run it")
        return _existing(spec)
    spec = specs.next_todo()
    if spec:
        return _existing(spec)
    existing = "\n\n".join(s.text for s in specs.all_specs()) + in_flight_note()
    prompt = (f"Current code:\n\n{repo_snapshot()}\n\nExisting specs:\n\n{existing}\n\n"
              "Write the next spec.")
    for attempt in (1, 2):
        text = llm.chat(SPEC_SYSTEM, prompt, label="spec agent", role="spec")
        text = re.sub(r"^```\w*\n|```\s*$", "", text.strip(), flags=re.MULTILINE).strip() + "\n"
        if not specs.STATUS_RE.search(text):
            raise RuntimeError(f"drafted spec has no Status line:\n{text}")
        dup = specs.find_duplicate(text)
        problems = verify.scenario_problems(text) if dup is None else []
        if problems:
            if attempt == 2:
                raise RuntimeError(_impossible("The drafted spec", problems))
            events.log("drafted spec has scenarios that cannot pass; asking for a corrected one")
            prompt += ("\n\nYour draft was:\n" + text + "\nIt was rejected. Write it again, corrected:\n"
                       + "\n".join(problems))
            continue
        if dup is None:
            break
        events.log(f"drafted spec duplicates {dup.path.name}; asking for a different one")
        if attempt == 2:
            raise NoNewSpec(f"The spec writer keeps proposing {dup.title!r}, which {dup.path.name} "
                            "already covers. Add a spec by hand with New spec.")
        prompt += (f"\n\nYour draft '{text.splitlines()[0].lstrip('# ').strip()}' repeats the existing "
                   f"spec {dup.path.name}. Write a DIFFERENT feature that no existing spec covers.")
    title = text.splitlines()[0].lstrip("# ").strip()
    number = specs.next_number(git_ops.claimed_spec_numbers())
    path = specs.SPECS_DIR / f"{number:04d}-{specs.slugify(title)}.md"
    path.write_text(text)
    spec = specs.Spec(path, number, specs.slugify(title), text)
    _spec_event(spec, drafted=True)
    return spec


def _impossible(what: str, problems: list[str]) -> str:
    return f"{what} has scenarios that cannot pass. " + " ".join(problems)


def _existing(spec: specs.Spec) -> specs.Spec:
    """Stop before the implementer spends its attempts on a spec that no code can satisfy."""
    _spec_event(spec, drafted=False)
    problems = verify.scenario_problems(spec.text)
    if problems:
        message = _impossible(spec.path.name, problems)
        events.stage("spec", "fail", error=message)
        raise RuntimeError(message)
    return spec


def _spec_event(spec: specs.Spec, drafted: bool):
    events.stage("spec", "ok", number=spec.number, title=spec.title, file=spec.path.name,
                 text=spec.text, drafted=drafted)


# --------------------------------------------------------------------------- implementer

IMPL_SYSTEM = """You are a careful Python developer implementing a spec in a small codebase.
Write the code AND pytest tests that cover every acceptance criterion.

Output every file you change or create, in FULL (not a diff), using exactly this format:

=== FILE: path/relative/to/repo.py
<entire file content>
=== END FILE

Only write files under: {writable}. Do not wrap the blocks in markdown fences.
Keep existing behaviour and existing tests working, except where the spec itself changes or
removes that behaviour: then change the old tests too, so none still expects what is gone.
Write nothing else besides the file blocks and at most two lines of explanation before them."""

IMPL_REMOVAL = """

This spec undoes an earlier one ({rejects}), so that feature's own tests must go. To delete a test
file that only tests the removed feature, write this line on its own, outside any file block:

=== DELETE: tests/test_name.py"""

DELETE_RE = re.compile(r"^=== DELETE: (\S+)[ \t]*$\n?", re.MULTILINE)


@dataclass
class ImplResult:
    ok: bool
    attempts: int
    files: list[str]
    test_output: str


SECRET_NAME_RE = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|SSH_AUTH_SOCK", re.IGNORECASE)


def without_secrets(env) -> dict[str, str]:
    """The environment for the checks: no secret-looking variables, because a model may have
    written the tests. (They still run as the current user; this is not a sandbox.)"""
    return {k: v for k, v in env.items() if not SECRET_NAME_RE.search(k)}


def check_tools(cfg: Config):
    """Make sure the tools behind the checks start, before any model call is spent: a missing
    ruff or pytest is not something the implementer can fix."""
    for command in cfg.checks:
        cmd = shlex.split(command)
        if cmd[:1] not in (["python"], ["python3"]) or cmd[1:2] != ["-m"] or len(cmd) < 3:
            continue
        proc = subprocess.run([sys.executable, "-m", cmd[2], "--version"], cwd=REPO_ROOT,
                              capture_output=True, text=True, timeout=60, check=False,
                              env=without_secrets(os.environ))
        if proc.returncode != 0:
            raise RuntimeError(f"`{cmd[2]}` does not run with {sys.executable}, so the checks cannot "
                               f"pass. Reinstall it: {sys.executable} -m pip install "
                               f"--force-reinstall {cmd[2]}")


def run_tests(cfg: Config) -> tuple[bool, str]:
    """Run each quality check in order (same gate as CI); stop at the first failure."""
    summary = []
    for command in cfg.checks:
        cmd = shlex.split(command)
        if cmd and cmd[0] in ("python", "python3"):
            cmd[0] = sys.executable
        proc = subprocess.run(
            cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, check=False,
            env=without_secrets(os.environ),
        )
        if proc.returncode != 0:
            return False, f"$ {command}\n{proc.stdout}{proc.stderr}"[-6000:]
        summary.append(f"$ {command}\n" + _last_line(proc.stdout + proc.stderr))
    return True, "\n".join(summary)


def _last_line(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1] if lines else "ok"


CUT_OFF = ("Your reply hit the output limit and was cut off, so its last, unfinished file was not "
           "written. Output only the files that still need a change, and keep them short.\n")


def complete_part(llm: LLM, reply: str) -> str:
    """The reply without a file that the output limit cut off half-way. (A missing END marker is
    fine when the model finished by itself; see parse_file_blocks.)"""
    if not getattr(llm, "truncated", False):
        return reply
    starts = list(FILE_START_RE.finditer(reply))
    if starts and not END_RE.search(reply, starts[-1].end()):
        return reply[:starts[-1].start()]
    return reply


def apply_files(reply: str, cfg: Config) -> list[str]:
    written = []
    for rel, content in parse_file_blocks(reply):
        rel = rel.strip().removeprefix("./")
        target = (REPO_ROOT / rel).resolve()
        inside = target.is_relative_to(REPO_ROOT)
        allowed = any(rel.startswith(p) for p in cfg.writable_paths)
        if not (inside and allowed and rel.endswith(".py")):
            print(f"  ! skipped disallowed path: {rel}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content if content.endswith("\n") else content + "\n")
        written.append(rel)
    return written


def on_base(rel: str, cfg: Config) -> bool:
    return git_ops.run("git", "cat-file", "-e", f"{cfg.base_branch}:{rel}", check=False).returncode == 0


def apply_deletes(reply: str, cfg: Config) -> tuple[str, list[str], list[str]]:
    """Delete the test files named in `=== DELETE:` lines. Only `tests/test_*.py` files that are on
    the base branch can go (never the tests this run wrote), and only for specs that undo another
    one (the caller checks). Returns the reply without those lines, what went and what was refused."""
    deleted, refused = [], []
    for rel in DELETE_RE.findall(reply):
        rel = rel.removeprefix("./")
        target = REPO_ROOT / rel
        if (not re.fullmatch(r"tests/test_\w+\.py", rel) or not target.is_file()
                or not on_base(rel, cfg)):
            print(f"  ! did not delete: {rel}")
            refused.append(rel)
            continue
        target.unlink()
        deleted.append(rel)
    return DELETE_RE.sub("", reply), deleted, refused


def _with(original: str, latest: str) -> str:
    return f"{original}\n\nThen your next attempt failed:\n{latest}" if original else latest


def verify_stage(spec: specs.Spec, meta: dict) -> tuple[bool, str]:
    """Run the spec's end-to-end scenarios against the real CLI (see factory/verify.py)."""
    scenarios = verify.parse(spec.text)
    if not scenarios:
        events.stage("verify", "skipped", **meta, reason="The spec has no ## Scenarios section.")
        return True, ""
    events.stage("verify", "running", **meta, count=len(scenarios))
    results = [verify.run_scenario(s) for s in scenarios]
    ok = all(r.ok for r in results)
    events.stage("verify", "ok" if ok else "fail", **meta, scenarios=verify.as_dicts(results))
    print(f"  scenarios: {sum(r.ok for r in results)}/{len(results)} passed")
    return ok, "" if ok else verify.feedback(results)


def implementer(
    llm: LLM, cfg: Config, spec: specs.Spec, feedback: str = "", review_round: int = 0
) -> ImplResult:
    """Write code + tests until pytest passes. `feedback` seeds the first attempt (e.g. a review)."""
    system = IMPL_SYSTEM.format(writable=", ".join(cfg.writable_paths))
    rejects = specs.REJECTS_RE.findall(spec.text)
    removal = IMPL_REMOVAL.format(rejects=", ".join(rejects)) if rejects else ""
    failure = ""           # what failed last: kept when the next reply writes nothing
    touched: set[str] = set()
    output = ""
    asked_for = feedback   # e.g. the review comments: kept for every retry, not replaced
    for attempt in range(1, cfg.max_attempts + 1):
        print(f"  implementer attempt {attempt}/{cfg.max_attempts}")
        prompt = f"Spec ({spec.path.name}):\n\n{spec.text}\n\nCurrent code:\n\n{repo_snapshot()}"
        if feedback:
            prompt += (f"\n\nYour previous attempt was rejected. Fix it. Reply with the full changed "
                       f"files in === FILE blocks, not with an explanation.\n{feedback}")
        meta = {"attempt": attempt, "max_attempts": cfg.max_attempts, "round": review_round}
        events.stage("implement", "running", **meta, feedback=feedback[-3000:])
        reply = llm.chat(system + removal, prompt, label="implementer", role="implementer")
        notes_back = CUT_OFF if getattr(llm, "truncated", False) else ""
        reply = complete_part(llm, reply)
        deleted = []
        if rejects:
            reply, deleted, refused = apply_deletes(reply, cfg)
            if refused:
                notes_back += (f"These were not deleted: {', '.join(refused)}. Only old test files can be "
                               "deleted; fix your own tests instead.\n")
            if deleted:
                removal = ""   # the old tests are gone: what fails now has to be fixed, not deleted
        files = apply_files(reply, cfg) + deleted
        touched.update(files)
        if not files:
            said = " ".join(reply.split())[:300]
            feedback = _with(asked_for, notes_back + (
                f"Your last reply contained no file blocks, so nothing was written (it said: {said!r}). "
                "Start every file with a line `=== FILE: path/to/file.py`, then the full file content, "
                "then a line `=== END FILE`. Reply with ONLY the complete changed files, even if you "
                "think the feedback is wrong. If the code is already right, output it unchanged "
                "together with a test that proves the case the feedback is about.")
                + (f"\n\nStill failing from before:\n{failure}" if failure else ""))
            output = reply[-2000:]
            events.stage("implement", "fail", **meta, error="Reply contained no file blocks.",
                         reply=reply[:1500])
            continue
        events.stage("implement", "ok", **meta, files=files)
        events.stage("checks", "running", **meta, commands=list(cfg.checks))
        ok, output = run_tests(cfg)
        events.stage("checks", "ok" if ok else "fail", **meta, output=output)
        print(f"  wrote {files}; tests {'passed' if ok else 'FAILED'}")
        if ok:
            ok, scenario_feedback = verify_stage(spec, meta)
            if ok:
                return ImplResult(True, attempt, sorted(touched), output)
            output = scenario_feedback
            failure = scenario_feedback
        else:
            failure = ("If an existing test fails because the spec changes what it expects, change that "
                       f"test too.\npytest output:\n{output}")
        feedback = _with(asked_for, notes_back + failure)
    return ImplResult(False, cfg.max_attempts, sorted(touched), output)


# --------------------------------------------------------------------------- reviewer

REVIEW_SYSTEM = """You are a strict, skeptical code reviewer. Your job is to find bugs the
author missed, not to confirm the code matches the spec's wording.

Work through each acceptance criterion in turn:
1. Is it implemented correctly in ALL cases, not just the obvious one? Think about edge cases
   concretely: empty list, first item, LAST/newest item, unknown ids, repeated calls, state
   after reloading from disk. Trace the code by hand for at least one edge case per criterion.
2. Is there a test that would FAIL if that edge case were broken? A test that only covers the
   easy path does not count.

What blocks a merge (put these in "comments" and request changes):
- an acceptance criterion that fails for some input, or
- an acceptance criterion, or an edge case of one, that no test would catch.

What does NOT block (put these in "notes" and still approve):
- tests for code paths that no acceptance criterion asks about,
- style, naming, refactoring ideas, or "could be more robust" suggestions.

Scope: any change needed to satisfy an acceptance criterion is in scope, including changing
a data or file format and keeping old files readable. Only flag edits that no criterion needs.

Approve when you could not find a blocking problem.

Reply with ONLY a JSON object, no markdown fences. Use single quotes inside strings if you need
to quote code, so the JSON stays valid:
{"verdict": "approve" | "request_changes",
 "summary": "one paragraph",
 "comments": ["each blocking problem: the input/sequence that breaks it and what to change"],
 "notes": ["optional non-blocking suggestions"]}"""

FOLLOW_UP = """This is a follow-up review. Your previous review requested these changes:

{previous}

The author revised the code; the diff below is the full change so far. For each previous
comment, decide whether it is now addressed. Request changes only if a previous comment is
still unaddressed, or if you find a NEW problem that makes an acceptance criterion fail.
Do not raise new test-coverage or scope objections in a follow-up round; put them in "notes"."""

REPAIR = """Your reply was not valid JSON. Reply again with ONLY the JSON object
({"verdict": ..., "summary": ..., "comments": [...], "notes": [...]}) carrying the same verdict
and content. No markdown fences; use single quotes inside strings."""


@dataclass
class Review:
    verdict: str
    summary: str
    comments: list[str]
    notes: list[str] = field(default_factory=list)

    def feedback(self) -> str:
        return "Code review requested changes:\n" + self.summary + "\n" + "\n".join(
            f"- {c}" for c in self.comments)

    def markdown(self, model: str) -> str:
        lines = [f"**Factory reviewer ({model}): {self.verdict.upper()}**", "", self.summary]
        lines += [f"- {c}" for c in self.comments]
        if self.notes:
            lines += ["", "Non-blocking notes:"] + [f"- {n}" for n in self.notes]
        return "\n".join(lines)


def parse_review(reply: str) -> Review | None:
    """Parse the reviewer's JSON. Falls back to pulling the fields out with regexes when the
    model produced almost-JSON (most often: unescaped double quotes inside a string)."""
    text = re.sub(r"^```\w*\s*|\s*```\s*$", "", reply.strip())
    m = re.search(r"\{.*\}", text, re.DOTALL)
    data = None
    if m:
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            data = None
    if isinstance(data, dict):
        verdict = str(data.get("verdict", "")).lower()
        if verdict in ("approve", "request_changes"):
            return Review(verdict, str(data.get("summary", "")),
                          [str(c) for c in data.get("comments") or []],
                          [str(n) for n in data.get("notes") or []])
    v = re.search(r'"verdict"\s*:\s*"(approve|request_changes)"', text)
    if not v:
        return None
    summary = re.search(r'"summary"\s*:\s*"(.*?)"\s*,\s*"(?:comments|notes)"', text, re.DOTALL)
    comments = re.search(r'"comments"\s*:\s*\[(.*?)\]\s*(?:,\s*"notes"|\})', text, re.DOTALL)
    items = re.findall(r'"((?:[^"\\]|\\.)*)"\s*(?:,|$)', comments.group(1).strip()) if comments else []
    return Review(v.group(1), summary.group(1) if summary else "", items)


def reviewer(llm: LLM, spec: specs.Spec, diff: str, previous: Review | None = None) -> Review:
    """Review the diff. Temperature 0 so the same diff gets the same verdict; on follow-up
    rounds the reviewer checks its previous comments instead of starting from scratch."""
    prompt = f"Spec:\n\n{spec.text}\n\nDiff:\n\n{diff[:60000]}"
    if previous is not None:
        listed = "\n".join(f"- {c}" for c in previous.comments) or previous.summary
        prompt = FOLLOW_UP.format(previous=listed) + "\n\n" + prompt
    reply = llm.chat(REVIEW_SYSTEM, prompt, label="reviewer", role="reviewer", temperature=0.0)
    review = parse_review(reply)
    if review is None:
        # One repair attempt before giving up; the verdict must never be guessed.
        reply = llm.chat(REVIEW_SYSTEM, f"{prompt}\n\nYour reply was:\n{reply[:4000]}\n\n{REPAIR}",
                         label="reviewer", role="reviewer", temperature=0.0)
        review = parse_review(reply)
    if review is None:
        return Review("request_changes", "Reviewer reply was not valid JSON.", [reply[:500]])
    return review


# --------------------------------------------------------------------------- conflict resolver

RESOLVE_SYSTEM = """You resolve git merge conflicts in a small Python project.
Main moved on while a feature branch was being built, and the two now conflict. Each conflicted
file below contains conflict markers: the part between <<<<<<< and ======= is the branch's
version, the part between ======= and >>>>>>> is main's.

Merge both sides so that BOTH keep working: everything main added must stay, and so must the
branch's feature. Do not drop either side's code or tests, and do not duplicate functions.
Output every conflicted file in FULL, with no conflict markers left, using exactly this format:

=== FILE: path/relative/to/repo.py
<entire file content>
=== END FILE

Write nothing else. Do not wrap the blocks in markdown fences."""

MARKER_RE = re.compile(r"^(<{7}|={7}|>{7})( |$)", re.MULTILINE)


def has_conflict_markers(text: str) -> bool:
    return bool(MARKER_RE.search(text))


def resolve_conflicts(llm: LLM, cfg: Config, files: list[str], context: str = "") -> bool:
    """Ask the model to merge the conflicted files. Writes them to disk; True when every file
    came back without conflict markers. The caller still runs the quality gate."""
    problem = ""
    for attempt in (1, 2):
        parts = [f"=== FILE: {rel}\n{(REPO_ROOT / rel).read_text()}=== END FILE" for rel in files]
        prompt = (context + "\n\n" if context else "") + "Conflicted files:\n\n" + "\n\n".join(parts)
        if problem:
            prompt += f"\n\nYour previous reply was rejected: {problem}"
        reply = complete_part(llm, llm.chat(RESOLVE_SYSTEM, prompt, label="conflict resolver",
                                            role="implementer"))
        written = apply_files(reply, cfg)
        missing = [f for f in files if f not in written]
        marked = [f for f in written if has_conflict_markers((REPO_ROOT / f).read_text())]
        if not missing and not marked:
            return True
        problem = (f"missing files: {missing}. " if missing else "") + (
            f"conflict markers left in: {marked}." if marked else "")
        events.log(f"conflict resolver attempt {attempt} rejected: {problem}")
    return False
