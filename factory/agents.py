"""The three roles: spec agent, implementer, reviewer."""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass

from factory import events, specs
from factory.config import REPO_ROOT, Config
from factory.llm import LLM

FILE_BLOCK_RE = re.compile(r"^=== FILE: (\S+)\s*\n(.*?)^=== END FILE\s*$", re.MULTILINE | re.DOTALL)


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

The change must be small (one feature, a few dozen lines) and must not duplicate an existing spec."""


def spec_agent(llm: LLM) -> specs.Spec:
    """Return the lowest-numbered todo spec, drafting a new one if none is left."""
    spec = specs.next_todo()
    if spec:
        return spec
    existing = "\n\n".join(s.text for s in specs.all_specs())
    text = llm.chat(
        SPEC_SYSTEM,
        f"Current code:\n\n{repo_snapshot()}\n\nExisting specs:\n\n{existing}\n\n"
        "Write the next spec.",
        label="spec agent",
    )
    text = re.sub(r"^```\w*\n|```\s*$", "", text.strip(), flags=re.MULTILINE).strip() + "\n"
    if not specs.STATUS_RE.search(text):
        raise RuntimeError(f"drafted spec has no Status line:\n{text}")
    title = text.splitlines()[0].lstrip("# ").strip()
    number = specs.next_number()
    path = specs.SPECS_DIR / f"{number:04d}-{specs.slugify(title)}.md"
    path.write_text(text)
    return specs.Spec(path, number, specs.slugify(title), text)


# --------------------------------------------------------------------------- implementer

IMPL_SYSTEM = """You are a careful Python developer implementing a spec in a small codebase.
Write the code AND pytest tests that cover every acceptance criterion.

Output every file you change or create, in FULL (not a diff), using exactly this format:

=== FILE: path/relative/to/repo.py
<entire file content>
=== END FILE

Only write files under: {writable}. Do not wrap the blocks in markdown fences.
Keep existing behaviour and existing tests working. Write nothing else besides the file blocks
and at most two lines of explanation before them."""


@dataclass
class ImplResult:
    ok: bool
    attempts: int
    files: list[str]
    test_output: str


def run_tests(cfg: Config) -> tuple[bool, str]:
    """Run each quality check in order (same gate as CI); stop at the first failure."""
    events.stage("checks", "running")
    for command in cfg.checks:
        cmd = shlex.split(command)
        if cmd and cmd[0] in ("python", "python3"):
            cmd[0] = sys.executable
        proc = subprocess.run(
            cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, check=False
        )
        if proc.returncode != 0:
            events.stage("checks", "fail", detail=command)
            return False, f"$ {command}\n{proc.stdout}{proc.stderr}"[-6000:]
    events.stage("checks", "ok", detail=f"{len(cfg.checks)} checks passed")
    return True, ""


def apply_files(reply: str, cfg: Config) -> list[str]:
    written = []
    for rel, content in FILE_BLOCK_RE.findall(reply):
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


def implementer(llm: LLM, cfg: Config, spec: specs.Spec, feedback: str = "") -> ImplResult:
    """Write code + tests until pytest passes. `feedback` seeds the first attempt (e.g. a review)."""
    system = IMPL_SYSTEM.format(writable=", ".join(cfg.writable_paths))
    touched: set[str] = set()
    output = ""
    for attempt in range(1, cfg.max_attempts + 1):
        print(f"  implementer attempt {attempt}/{cfg.max_attempts}")
        events.log(f"implementer attempt {attempt}/{cfg.max_attempts}")
        prompt = f"Spec ({spec.path.name}):\n\n{spec.text}\n\nCurrent code:\n\n{repo_snapshot()}"
        if feedback:
            prompt += f"\n\nYour previous attempt was rejected. Fix it.\n{feedback}"
        reply = llm.chat(system, prompt, label="implementer")
        files = apply_files(reply, cfg)
        touched.update(files)
        if not files:
            feedback = "Your reply contained no valid === FILE: blocks."
            output = reply[-2000:]
            continue
        ok, output = run_tests(cfg)
        print(f"  wrote {files}; tests {'passed' if ok else 'FAILED'}")
        if ok:
            return ImplResult(True, attempt, sorted(touched), output)
        feedback = f"pytest output:\n{output}"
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

Request changes if any criterion is wrong in some case, or if an edge case that matters is
untested. Also request changes for unrelated edits. Approve only if you could not find a
failing case.

Reply with ONLY a JSON object:
{"verdict": "approve" | "request_changes",
 "summary": "one paragraph",
 "comments": ["each problem: the input/sequence that breaks it and what to change"]}"""


@dataclass
class Review:
    verdict: str
    summary: str
    comments: list[str]

    def feedback(self) -> str:
        return "Code review requested changes:\n" + self.summary + "\n" + "\n".join(
            f"- {c}" for c in self.comments)

    def markdown(self, model: str) -> str:
        lines = [f"**Factory reviewer ({model}): {self.verdict.upper()}**", "", self.summary]
        lines += [f"- {c}" for c in self.comments]
        return "\n".join(lines)


def reviewer(llm: LLM, spec: specs.Spec, diff: str) -> Review:
    reply = llm.chat(
        REVIEW_SYSTEM, f"Spec:\n\n{spec.text}\n\nDiff:\n\n{diff[:60000]}",
        label="reviewer",
    )
    m = re.search(r"\{.*\}", reply, re.DOTALL)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = {}
    verdict = str(data.get("verdict", "")).lower()
    if verdict not in ("approve", "request_changes"):
        return Review("request_changes", "Reviewer reply was not valid JSON.", [reply[:500]])
    return Review(verdict, str(data.get("summary", "")), [str(c) for c in data.get("comments", [])])
