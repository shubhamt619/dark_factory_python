"""Thin wrappers around git and gh."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from contextlib import contextmanager

from factory.config import REPO_ROOT


def run(*cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=check)


def git(*args: str, check: bool = True) -> str:
    return run("git", *args, check=check).stdout.strip()


def is_clean(ignore: tuple[str, ...] = ("specs/",)) -> bool:
    """True if nothing but the ignored paths changed. Specs are inputs (the dashboard writes them
    before a run), so spec changes don't count as a dirty tree."""
    # Not git(): its .strip() would eat the leading space of the first status line.
    for line in run("git", "status", "--porcelain", "--untracked-files=all").stdout.splitlines():
        path = line[3:].split(" -> ")[-1].strip('"')
        if not path.startswith(ignore):
            return False
    return True


def snapshot_specs() -> dict[str, str]:
    """Spec files changed but not committed: written by the dashboard or edited by hand."""
    kept = {}
    status = run("git", "status", "--porcelain", "--untracked-files=all", "--", "specs")
    for line in status.stdout.splitlines():
        rel = line[3:].strip('"')
        path = REPO_ROOT / rel
        if path.is_file():
            kept[rel] = path.read_text()
    return kept


def edited_specs() -> dict[str, str]:
    """Committed specs with local edits (such as a status set on the dashboard)."""
    return {rel: text for rel, text in snapshot_specs().items()
            if run("git", "ls-files", "--error-unmatch", "--", rel, check=False).returncode == 0}


@contextmanager
def specs_set_aside():
    """Put local edits of committed specs aside while branches are pulled and switched."""
    kept = edited_specs()
    if kept:
        git("checkout", "--", *kept)
    try:
        yield
    finally:
        restore_specs(kept)


def restore_specs(kept: dict[str, str]):
    for rel, text in kept.items():
        (REPO_ROOT / rel).write_text(text)


def is_ancestor(ancestor: str, descendant: str = "HEAD") -> bool:
    return run("git", "merge-base", "--is-ancestor", ancestor, descendant,
               check=False).returncode == 0


def fetch(*refs: str) -> bool:
    return run("git", "fetch", "-q", "origin", *refs, check=False).returncode == 0


def behind(base: str) -> bool:
    """True if origin/<base> has commits the current branch lacks (after a fetch)."""
    return fetch(base) and not is_ancestor(f"origin/{base}")


def current_branch() -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD")


def branch_exists(name: str) -> bool:
    local = run("git", "rev-parse", "--verify", "--quiet", name, check=False).returncode == 0
    remote = git("ls-remote", "--heads", "origin", name, check=False) != ""
    return local or remote


def open_pr_for(branch_prefix: str) -> str | None:
    """URL of an open PR whose head branch is `branch_prefix` or `branch_prefix-N`."""
    out = run("gh", "pr", "list", "--state", "open", "--json", "url,headRefName",
              check=False).stdout
    for pr in json.loads(out or "[]"):
        head = pr["headRefName"]
        if head == branch_prefix or head.startswith(branch_prefix + "-"):
            return pr["url"]
    return None


def free_branch_name(base_name: str) -> str:
    """base_name, or base_name-2, -3, ... if earlier attempts left branches behind."""
    name, n = base_name, 1
    while branch_exists(name):
        n += 1
        name = f"{base_name}-{n}"
    return name


def has_gh() -> bool:
    return shutil.which("gh") is not None and run("gh", "auth", "status", check=False).returncode == 0


def diff(base: str) -> str:
    return git("diff", f"{base}...HEAD")


def repo_slug() -> str | None:
    """owner/name of a GitHub origin, else None."""
    url = git("remote", "get-url", "origin", check=False).removesuffix(".git")
    if "github.com" not in url:
        return None
    return url.split("github.com", 1)[1].lstrip(":/") or None


def remote_compare_url(branch: str, base: str) -> str:
    url = git("remote", "get-url", "origin", check=False)
    url = url.removesuffix(".git")
    if url.startswith("git@github.com:"):
        url = "https://github.com/" + url.split(":", 1)[1]
    return f"{url}/compare/{base}...{branch}?expand=1"


def wait_for_checks(pr: str, timeout: int) -> str:
    """Wait for the PR's CI checks. Returns "pass", "fail", "none" or "timeout"."""
    deadline = time.time() + timeout
    seen = False
    while time.time() < deadline:
        proc = run("gh", "pr", "checks", pr, "--json", "bucket", "--jq",
                   "[.[].bucket] | join(\",\")", check=False)
        buckets = [b for b in proc.stdout.strip().split(",") if b]
        if buckets:
            seen = True
            if any(b in ("fail", "cancel") for b in buckets):
                return "fail"
            if all(b in ("pass", "skipping") for b in buckets):
                return "pass"
        elif seen or time.time() > deadline - timeout + 60:
            # Checks vanished, or none were registered within a minute of opening the PR.
            return "none"
        time.sleep(10)
    return "timeout"


def in_flight() -> list[dict]:
    """Open factory PRs: work that is not on the base branch yet. [{number, title, branch}]."""
    out = run("gh", "pr", "list", "--state", "open", "--json", "number,title,headRefName",
              check=False).stdout
    try:
        prs = json.loads(out or "[]")
    except json.JSONDecodeError:
        return []
    return [{"number": p["number"], "title": p["title"], "branch": p["headRefName"]}
            for p in prs if p["headRefName"].startswith("factory/")]


def claimed_spec_numbers() -> list[int]:
    """Spec numbers already used by factory branches on the remote (open or unmerged), so
    that two runs never both create spec 0004."""
    out = git("ls-remote", "--heads", "origin", "factory/*", check=False)
    numbers = []
    for line in out.splitlines():
        ref = line.split("\t")[-1].removeprefix("refs/heads/factory/")
        if ref[:4].isdigit():
            numbers.append(int(ref[:4]))
    return numbers
