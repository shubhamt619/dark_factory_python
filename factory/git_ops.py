"""Thin wrappers around git and gh."""
from __future__ import annotations

import json
import shutil
import subprocess
import time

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
