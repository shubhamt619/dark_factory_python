"""Keep factory branches mergeable.

* merge_base: bring the checked-out branch up to date with origin/<base>. A clean merge is
  just committed; conflicts go to the model, and the quality gate has the last word.
* sync_base: make the local base branch match origin (never losing local-only commits).
* sync_open_prs: after you merge a PR, bring the other open factory PRs up to date too, so
  the next merge does not conflict or overwrite anything.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from factory import agents, events, git_ops
from factory.config import Config
from factory.git_ops import git, run
from factory.llm import LLM


@dataclass
class SyncResult:
    status: str   # current | merged | resolved | failed
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.status != "failed"


def log(msg: str):
    print(f"[factory sync] {msg}", flush=True)
    events.log(msg)


def conflicted_files() -> list[str]:
    return run("git", "diff", "--name-only", "--diff-filter=U").stdout.split()


def sync_base(base: str) -> str:
    """Make the local base branch equal origin/<base>. Returns offline | current | ahead |
    fast-forwarded | reset. A diverged local base is reset to origin, after its own commits
    were saved on a factory-backup/ branch."""
    if not git_ops.fetch(base):
        return "offline"
    remote = f"origin/{base}"
    git("checkout", base)
    if git("rev-parse", "HEAD") == git("rev-parse", remote):
        return "current"
    if git_ops.is_ancestor(remote):
        return "ahead"          # unpushed local commits: leave them alone
    if git_ops.is_ancestor("HEAD", remote):
        git("merge", "--ff-only", remote)
        return "fast-forwarded"
    backup = f"factory-backup/{base}-{time.strftime('%Y%m%d-%H%M%S')}"
    git("branch", backup, "HEAD")
    kept = git_ops.snapshot_specs()
    git("reset", "--hard", remote)
    git_ops.restore_specs(kept)
    log(f"local {base} had diverged from origin; its commits are saved on {backup}")
    return "reset"


def _abort_merge():
    run("git", "merge", "--abort", check=False)
    run("git", "reset", "--hard", check=False)


def merge_base(llm: LLM, cfg: Config, context: str = "") -> SyncResult:
    """Merge origin/<base> into the checked-out branch and make sure the checks still pass."""
    base = cfg.base_branch
    if not git_ops.fetch(base):
        return SyncResult("current", "offline: could not fetch")
    remote = f"origin/{base}"
    if git_ops.is_ancestor(remote):
        return SyncResult("current")
    before = git("rev-parse", "HEAD")
    events.emit("sync", status="running", base=base)
    log(f"{base} moved on; merging {remote} into the branch")
    merged = run("git", "merge", "--no-edit", "-m", f"Merge {remote} into {git_ops.current_branch()}",
                 remote, check=False)
    status = "merged"
    if merged.returncode != 0:
        files = conflicted_files()
        if not files:
            _abort_merge()
            return _fail(f"git merge failed: {(merged.stderr or merged.stdout).strip()[-300:]}")
        log(f"conflicts in {', '.join(files)}")
        problem = _resolve(llm, cfg, files, context)
        if problem:
            _abort_merge()
            return _fail(problem)
        git("add", "--", *files)
        git("commit", "--no-edit")
        status = "resolved"

    ok, output = agents.run_tests(cfg)
    if not ok:
        log("checks fail after merging; asking the implementer to fix it")
        pseudo = SimpleNamespace(
            path=Path("merge"), number=0, text=(
                f"{context}\n\nThe branch was merged with the latest {base}. Make the code and tests work "
                f"together again: keep what {base} added AND this branch's feature. Fix the failing checks."))
        fix = agents.implementer(llm, cfg, pseudo, feedback=f"Checks after merging {base}:\n{output}")
        if not fix.ok:
            run("git", "reset", "--hard", before, check=False)
            return _fail("the checks still fail after merging; needs a human")
    if not git_ops.is_clean():
        git("add", "--", "todo", "tests")
        git("commit", "-m", f"Fix up after merging {remote}")
    events.emit("sync", status="ok", result=status)
    return SyncResult(status, "conflicts resolved by the model" if status == "resolved" else "")


def _fail(note: str) -> SyncResult:
    log(note)
    events.emit("sync", status="fail", note=note)
    return SyncResult("failed", note)


def _resolve(llm: LLM, cfg: Config, files: list[str], context: str) -> str:
    """Resolve conflicts; returns "" on success or why it could not."""
    code = [f for f in files if f.startswith(tuple(cfg.writable_paths)) and f.endswith(".py")]
    for rel in files:
        if rel in code:
            continue
        if rel.startswith("specs/"):
            run("git", "checkout", "--ours", "--", rel)   # the branch's own spec wins
            continue
        return f"conflict in {rel}, which the factory does not edit; needs a human"
    if code and not agents.resolve_conflicts(llm, cfg, code, context):
        return "the model could not resolve the conflicts in " + ", ".join(code)
    return ""


# ------------------------------------------------------------------ open PRs

def open_factory_prs() -> list[dict]:
    out = run("gh", "pr", "list", "--state", "open", "--json", "number,url,headRefName",
              check=False).stdout
    return [p for p in json.loads(out or "[]") if p["headRefName"].startswith("factory/")]


def comment(pr: dict, body: str):
    run("gh", "pr", "comment", str(pr["number"]), "--body", body, check=False)


def sync_open_prs(llm: LLM, cfg: Config) -> list[dict]:
    """Bring open factory PRs that fell behind the base branch up to date. Costs nothing
    (no model calls) when no PR is behind."""
    done = []
    base = cfg.base_branch
    if not git_ops.fetch(base):
        return done
    for pr in open_factory_prs():
        head = pr["headRefName"]
        if not git_ops.fetch(head):
            continue
        if git_ops.is_ancestor(f"origin/{base}", f"origin/{head}"):
            continue
        log(f"PR #{pr['number']} ({head}) is behind {base}; bringing it up to date")
        tmp = f"factory-sync/{pr['number']}"
        git("checkout", "-B", tmp, f"origin/{head}")
        try:
            result = merge_base(llm, cfg, context=f"Pull request: {head}")
            if result.ok and result.status != "current":
                git("push", "origin", f"HEAD:{head}")
                comment(pr, f"Factory brought this branch up to date with `{base}` ({result.status}"
                            f"{'; ' + result.note if result.note else ''}). The checks pass.")
            elif not result.ok:
                comment(pr, f"Factory could not bring this branch up to date with `{base}` "
                            f"automatically: {result.note}")
            done.append({"pr": pr["number"], "result": result.status})
        finally:
            run("git", "reset", "--hard", check=False)
            git("checkout", base)
            run("git", "branch", "-D", tmp, check=False)
    return done
