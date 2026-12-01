"""Merge safety, against real git repositories in a temp dir."""
import subprocess

import pytest

from factory import agents, git_ops, sync
from factory.config import Config


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def chat(self, system, user, label="llm", **kw):
        self.prompts.append(user)
        return self.replies.pop(0)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    origin, work, other = tmp_path / "origin.git", tmp_path / "work", tmp_path / "other"
    sh(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(origin))
    sh(tmp_path, "git", "clone", "-q", str(origin), str(work))
    for repo in (work,):
        sh(repo, "git", "config", "user.email", "t@example.com")
        sh(repo, "git", "config", "user.name", "t")
    (work / "todo").mkdir()
    (work / "tests").mkdir()
    (work / "specs").mkdir()
    (work / "todo" / "cli.py").write_text("def main():\n    return 'base'\n")
    (work / "todo" / "util.py").write_text("X = 1\n")
    (work / "specs" / "0001-a.md").write_text("# A\nStatus: todo\n")
    sh(work, "git", "add", "-A")
    sh(work, "git", "commit", "-qm", "init")
    sh(work, "git", "push", "-q", "origin", "main")
    sh(tmp_path, "git", "clone", "-q", str(origin), str(other))
    sh(other, "git", "config", "user.email", "t@example.com")
    sh(other, "git", "config", "user.name", "t")
    monkeypatch.setattr(git_ops, "REPO_ROOT", work)
    monkeypatch.setattr(agents, "REPO_ROOT", work)
    return work, other


def cfg():
    return Config(checks=("python -c pass",), max_attempts=2)


def push_on_main(other, path, text, msg="main moves"):
    (other / path).write_text(text)
    sh(other, "git", "add", "-A")
    sh(other, "git", "commit", "-qm", msg)
    sh(other, "git", "push", "-q", "origin", "main")


def feature_branch(work, path, text):
    sh(work, "git", "checkout", "-qb", "factory/0002-x")
    (work / path).write_text(text)
    sh(work, "git", "add", "-A")
    sh(work, "git", "commit", "-qm", "feature")


def test_branch_already_current_is_left_alone(repos):
    work, _ = repos
    feature_branch(work, "todo/util.py", "X = 2\n")
    result = sync.merge_base(FakeLLM(), cfg())
    assert result.status == "current"


def test_clean_merge_needs_no_model(repos):
    work, other = repos
    feature_branch(work, "todo/util.py", "X = 2\n")
    push_on_main(other, "todo/cli.py", "def main():\n    return 'main changed'\n")
    llm = FakeLLM()
    result = sync.merge_base(llm, cfg())
    assert result.status == "merged" and llm.prompts == []
    assert "main changed" in (work / "todo" / "cli.py").read_text()
    assert (work / "todo" / "util.py").read_text() == "X = 2\n"
    assert git_ops.is_clean() and not git_ops.behind("main")


def test_conflict_is_resolved_by_the_model(repos):
    work, other = repos
    feature_branch(work, "todo/cli.py", "def main():\n    return 'feature'\n")
    push_on_main(other, "todo/cli.py", "def main():\n    return 'main'\n")
    merged = "=== FILE: todo/cli.py\ndef main():\n    return 'feature and main'\n=== END FILE"
    llm = FakeLLM(merged)
    result = sync.merge_base(llm, cfg(), context="spec text")
    assert result.status == "resolved"
    assert "<<<<<<<" in llm.prompts[0] and "spec text" in llm.prompts[0]
    assert (work / "todo" / "cli.py").read_text() == "def main():\n    return 'feature and main'\n"
    assert git_ops.is_clean() and not git_ops.behind("main")
    assert len(sh(work, "git", "log", "--merges", "--oneline").splitlines()) == 1


def test_resolution_with_markers_is_rejected_then_retried(repos):
    work, other = repos
    feature_branch(work, "todo/cli.py", "def main():\n    return 'feature'\n")
    push_on_main(other, "todo/cli.py", "def main():\n    return 'main'\n")
    bad = "=== FILE: todo/cli.py\n<<<<<<< HEAD\nx\n=======\ny\n>>>>>>> main\n=== END FILE"
    good = "=== FILE: todo/cli.py\ndef main():\n    return 'both'\n=== END FILE"
    llm = FakeLLM(bad, good)
    assert sync.merge_base(llm, cfg()).status == "resolved"
    assert "conflict markers left" in llm.prompts[1]


def test_unresolvable_conflict_leaves_the_branch_untouched(repos):
    work, other = repos
    feature_branch(work, "todo/cli.py", "def main():\n    return 'feature'\n")
    before = sh(work, "git", "rev-parse", "HEAD")
    push_on_main(other, "todo/cli.py", "def main():\n    return 'main'\n")
    result = sync.merge_base(FakeLLM("nope", "still nope"), cfg())
    assert result.status == "failed" and "could not resolve" in result.note
    assert sh(work, "git", "rev-parse", "HEAD") == before
    assert git_ops.is_clean() and not (work / ".git" / "MERGE_HEAD").exists()


def test_conflict_in_a_file_the_factory_does_not_edit_needs_a_human(repos):
    work, other = repos
    (work / "README.md").write_text("one\n")
    sh(work, "git", "add", "-A")
    sh(work, "git", "commit", "-qm", "readme")
    sh(work, "git", "push", "-q", "origin", "main")
    sh(other, "git", "pull", "-q")
    feature_branch(work, "README.md", "branch\n")
    push_on_main(other, "README.md", "main\n")
    result = sync.merge_base(FakeLLM(), cfg())
    assert result.status == "failed" and "README.md" in result.note


def test_failing_checks_after_a_merge_are_fixed_or_rolled_back(repos):
    work, other = repos
    feature_branch(work, "todo/util.py", "X = 2\n")
    push_on_main(other, "todo/cli.py", "def main():\n    return 'main changed'\n")
    before = sh(work, "git", "rev-parse", "HEAD")
    failing = Config(checks=("python -c 'raise SystemExit(1)'",), max_attempts=1)
    result = sync.merge_base(FakeLLM("no file blocks here"), failing)
    assert result.status == "failed"
    assert sh(work, "git", "rev-parse", "HEAD") == before  # merge rolled back


def test_sync_base_fast_forwards_and_never_loses_local_commits(repos):
    work, other = repos
    push_on_main(other, "todo/util.py", "X = 3\n")
    assert sync.sync_base("main") == "fast-forwarded"
    assert (work / "todo" / "util.py").read_text() == "X = 3\n"

    # A stray local commit on main, then main moves on origin: diverged.
    (work / "todo" / "cli.py").write_text("def main():\n    return 'local only'\n")
    sh(work, "git", "commit", "-qam", "local only")
    push_on_main(other, "todo/util.py", "X = 4\n")
    assert sync.sync_base("main") == "reset"
    assert (work / "todo" / "util.py").read_text() == "X = 4\n"
    backups = sh(work, "git", "branch", "--list", "factory-backup/*")
    assert "factory-backup/main-" in backups
    assert "local only" in sh(work, "git", "log", "-1", "--format=%s", backups.split()[-1])


def test_sync_open_prs_updates_only_branches_that_fell_behind(repos, monkeypatch):
    work, other = repos
    feature_branch(work, "todo/util.py", "X = 2\n")
    sh(work, "git", "push", "-q", "origin", "factory/0002-x")
    sh(work, "git", "checkout", "-q", "main")
    push_on_main(other, "todo/cli.py", "def main():\n    return 'main changed'\n")
    comments = []
    monkeypatch.setattr(sync, "open_factory_prs", lambda: [
        {"number": 7, "url": "u", "headRefName": "factory/0002-x"}])
    monkeypatch.setattr(sync, "comment", lambda pr, body: comments.append(body))

    done = sync.sync_open_prs(FakeLLM(), cfg())
    assert done == [{"pr": 7, "result": "merged"}]
    sh(work, "git", "fetch", "-q")
    assert git_ops.is_ancestor("origin/main", "origin/factory/0002-x")
    assert comments and "up to date" in comments[0]
    assert git_ops.current_branch() == "main" and git_ops.is_clean()

    # Nothing is behind any more: no second merge, no comment.
    assert sync.sync_open_prs(FakeLLM(), cfg()) == []


def test_new_specs_skip_numbers_claimed_by_open_branches(repos, monkeypatch):
    from factory import specs
    monkeypatch.setattr(specs, "SPECS_DIR", repos[0] / "specs")
    assert specs.next_number() == 2
    assert specs.next_number([2, 5]) == 6


@pytest.mark.real_remote
def test_claimed_numbers_come_from_remote_factory_branches(repos):
    work, _ = repos
    feature_branch(work, "todo/util.py", "X = 2\n")
    sh(work, "git", "push", "-q", "origin", "factory/0002-x")
    assert git_ops.claimed_spec_numbers() == [2]
