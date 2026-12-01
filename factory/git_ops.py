"""Thin wrappers around git and gh."""
from __future__ import annotations

import shutil
import subprocess

from factory.config import REPO_ROOT


def run(*cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=check)


def git(*args: str, check: bool = True) -> str:
    return run("git", *args, check=check).stdout.strip()


def is_clean() -> bool:
    return git("status", "--porcelain") == ""


def current_branch() -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD")


def branch_exists(name: str) -> bool:
    local = run("git", "rev-parse", "--verify", "--quiet", name, check=False).returncode == 0
    remote = git("ls-remote", "--heads", "origin", name, check=False) != ""
    return local or remote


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
