"""Entry point: python -m factory.run --once

One iteration: pick (or draft) a spec -> implement on a branch with tests -> open a PR ->
review the PR diff. With auto_merge on, squash-merges only when the reviewer approves
and CI is green; otherwise the PR stays open for a human.

Every step is recorded in .factory/runs/<run_id>.jsonl for the UI (python -m factory.ui).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

from factory import agents, events, git_ops
from factory.config import REPO_ROOT, load_config, paused
from factory.git_ops import git
from factory.llm import LLM, Budget, FactoryStop


def log(msg: str):
    print(f"[factory {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    events.log(msg)


def snapshot_specs() -> dict[str, str]:
    """Spec files changed but not committed: written by the dashboard or edited by hand."""
    kept = {}
    status = git_ops.run("git", "status", "--porcelain", "--untracked-files=all", "--", "specs")
    for line in status.stdout.splitlines():
        rel = line[3:].strip('"')
        path = REPO_ROOT / rel
        if path.is_file():
            kept[rel] = path.read_text()
    return kept


def discard_branch(base: str, branch: str):
    """Throw away a failed attempt, but never the spec the run was started for."""
    kept = snapshot_specs()
    git("reset", "--hard")
    git("clean", "-fd", "--", "todo", "tests")
    git("checkout", base)
    git("branch", "-D", branch, check=False)
    for rel, text in kept.items():
        (REPO_ROOT / rel).write_text(text)


def record_changes(base: str):
    """Per-file line counts of the branch so far, for the UI."""
    files = []
    for line in git("diff", "--numstat", f"{base}...HEAD").splitlines():
        added, deleted, path = line.split("\t", 2)
        files.append({"path": path, "added": int(added or 0), "deleted": int(deleted or 0)})
    events.emit("changes", files=files)


def review(llm: LLM, spec, base: str, round_: int, previous=None):
    events.stage("review", "running", round=round_)
    result = agents.reviewer(llm, spec, git_ops.diff(base), previous=previous)
    status = "ok" if result.verdict == "approve" else "warn"
    events.stage("review", status, round=round_, verdict=result.verdict,
                 summary=result.summary, comments=result.comments,
                 notes=getattr(result, "notes", []))
    log(f"reviewer verdict: {result.verdict}")
    print(result.markdown(llm.model_for("reviewer")))
    return result


def maybe_merge(cfg, pr: str, verdict: str):
    """Merge only when the reviewer approved and CI passed; otherwise leave the PR open."""
    if not cfg.auto_merge:
        log("auto_merge is off; leaving the PR for a human")
        events.stage("ci", "skipped", reason="auto_merge is off")
        events.stage("merge", "skipped", reason="auto_merge is off")
        return
    if verdict != "approve":
        log("reviewer did not approve; leaving the PR open")
        events.stage("ci", "skipped", reason="reviewer did not approve")
        events.stage("merge", "skipped", reason="Reviewer did not approve; PR left open.")
        return
    if paused(cfg):
        log("kill switch is on; not merging")
        events.stage("merge", "skipped", reason="kill switch is on")
        return
    log(f"waiting up to {cfg.ci_timeout}s for CI")
    events.stage("ci", "running", timeout=cfg.ci_timeout)
    status = git_ops.wait_for_checks(pr, cfg.ci_timeout)
    events.stage("ci", "ok" if status == "pass" else "fail", result=status)
    if status != "pass":
        log(f"CI status is '{status}'; not merging")
        events.stage("merge", "skipped", reason=f"CI status was {status}")
        git_ops.run("gh", "pr", "comment", pr, "--body",
                    f"Factory did not auto-merge: CI status was `{status}`.", check=False)
        return
    events.stage("merge", "running")
    merged = git_ops.run("gh", "pr", "merge", pr, "--squash", "--delete-branch", check=False)
    if merged.returncode == 0:
        log("CI green and reviewer approved: merged")
        events.stage("merge", "ok", method="squash")
    else:
        err = (merged.stderr or merged.stdout).strip()[-300:]
        log(f"merge failed: {err}")
        events.stage("merge", "fail", error=err)


def update_and_maybe_reexec(cfg):
    """Check out and pull the base branch. If that changed the factory's own code,
    restart so this run uses the new code (same PID, so the run lock stays ours)."""
    git("checkout", cfg.base_branch)
    before = git("rev-parse", "HEAD")
    git("pull", "--ff-only", check=False)
    after = git("rev-parse", "HEAD")
    if before == after or os.environ.get("FACTORY_REEXEC"):
        return
    if git_ops.run("git", "diff", "--quiet", before, after, "--", "factory",
                   check=False).returncode != 0:
        log("factory code was updated by the pull; restarting with the new code")
        sys.stdout.flush()
        os.environ["FACTORY_REEXEC"] = "1"
        os.execv(sys.executable, [sys.executable, "-m", "factory.run", *sys.argv[1:]])


def run_once(push: bool = True, spec_file: str | None = None) -> int:
    cfg = load_config()
    if paused(cfg):
        log(f"kill switch is on ({cfg.kill_file} or FACTORY_PAUSED); doing nothing")
        return 0
    holder = events.acquire_lock()
    if holder is not None:
        log(f"another factory run is in progress (pid {holder}); refusing to start")
        return 4
    # Record the run before anything can fail, so the UI always shows why a run ended.
    events.start_run(base_url=cfg.base_url, base_branch=cfg.base_branch,
                     budget={"max_calls": cfg.max_calls, "max_tokens": cfg.max_tokens},
                     auto_merge=getattr(cfg, "auto_merge", False), push=push)
    if not git_ops.is_clean():
        log("working tree is not clean; refusing to run")
        events.end_run("fail", "The working tree has uncommitted changes.")
        return 2

    update_and_maybe_reexec(cfg)
    budget = Budget(cfg.max_calls, cfg.max_tokens)
    llm = LLM(cfg, budget)
    model = llm.resolve_model()
    roles = {r: llm.model_for(r) for r in ("spec", "implementer", "reviewer")}
    events.emit("model", model=model, roles=roles)
    log(f"server {cfg.base_url} is up; model {model}")
    if len(set(roles.values())) > 1:
        log("models per role: " + ", ".join(f"{r}={m}" for r, m in roles.items()))

    spec = agents.spec_agent(llm, spec_file)
    log(f"spec: {spec.path.name} ({spec.title})")
    if git_ops.has_gh():
        pending = git_ops.open_pr_for(spec.branch)
        if pending:
            log(f"spec already has an open PR ({pending}); nothing to do")
            events.end_run("noop", f"Spec already has an open PR: {pending}", pr=pending)
            return 0
        # Branches from merged/closed/reverted attempts don't block a new attempt.
        branch = git_ops.free_branch_name(spec.branch)
    elif git_ops.branch_exists(spec.branch):
        log(f"branch {spec.branch} already exists (PR pending?); nothing to do")
        events.end_run("noop", f"Branch {spec.branch} already exists.")
        return 0
    else:
        branch = spec.branch

    git("checkout", "-b", branch)
    events.emit("branch", branch=branch)
    try:
        result = agents.implementer(llm, cfg, spec)
    except BaseException:
        discard_branch(cfg.base_branch, branch)
        raise
    if not result.ok:
        log(f"implementer failed after {result.attempts} attempts; discarding branch")
        print(result.test_output[-2000:])
        discard_branch(cfg.base_branch, branch)
        events.end_run("fail", f"Checks still failing after {result.attempts} attempts.",
                       calls=budget.calls, tokens=budget.tokens)
        return 1

    spec.mark_done()
    git("add", "--", "todo", "tests", "specs")
    git("commit", "-m", f"{spec.title} (spec {spec.number:04d})\n\nImplemented by the factory "
        f"agent loop using {model} in {result.attempts} attempt(s).")
    record_changes(cfg.base_branch)
    log(f"committed on {branch}: {', '.join(result.files)}")

    verdict = review(llm, spec, cfg.base_branch, 0)

    # Give the implementer a chance to address the review before anything is pushed.
    for round_ in range(1, cfg.review_rounds + 1):
        if verdict.verdict == "approve":
            break
        log(f"addressing review (round {round_}/{cfg.review_rounds})")
        fix = agents.implementer(llm, cfg, spec, feedback=verdict.feedback(), review_round=round_)
        if not fix.ok:
            log("fix attempt did not pass tests; keeping the previous commit")
            git("reset", "--hard")
            git("clean", "-fd", "--", "todo", "tests")
            break
        git("add", "--", "todo", "tests", "specs")
        if git_ops.is_clean():
            break
        git("commit", "-m", f"Address review feedback (spec {spec.number:04d}, round {round_})")
        record_changes(cfg.base_branch)
        result.files = sorted(set(result.files) | set(fix.files))
        verdict = review(llm, spec, cfg.base_branch, round_, previous=verdict)

    pr = None
    if not push:
        log(f"--no-push: leaving branch {branch} local")
        events.stage("pr", "skipped", reason="--no-push")
    else:
        events.stage("pr", "running", branch=branch)
        git("push", "-u", "origin", branch)
        body = (f"Implements `{spec.path.name}`.\n\nFiles: {', '.join(result.files)}\n\n"
                f"Tests passed after {result.attempts} attempt(s). Budget used: {budget}.")
        if git_ops.has_gh():
            pr = git_ops.run("gh", "pr", "create", "--base", cfg.base_branch, "--head",
                             branch, "--title", spec.title, "--body", body).stdout.strip()
            log(f"opened PR {pr}")
            events.stage("pr", "ok", url=pr, branch=branch, title=spec.title)
            comment = verdict.markdown(llm.model_for("reviewer"))
            git_ops.run("gh", "pr", "comment", pr, "--body", comment, check=False)
            maybe_merge(cfg, pr, verdict.verdict)
        else:
            url = git_ops.remote_compare_url(branch, cfg.base_branch)
            log("gh not available/authenticated; open the PR here: " + url)
            events.stage("pr", "warn", compare_url=url, branch=branch,
                         reason="gh is not available; open the PR by hand.")

    git("checkout", cfg.base_branch)
    log(f"done. budget used: {budget}")
    events.end_run("ok", f"Review: {verdict.verdict}", pr=pr, verdict=verdict.verdict,
                   calls=budget.calls, tokens=budget.tokens)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    parser.add_argument("--once", action="store_true", help="run a single iteration")
    parser.add_argument("--check", action="store_true", help="only check the server and model")
    parser.add_argument("--no-push", action="store_true", help="commit locally, no push/PR")
    parser.add_argument("--spec", metavar="FILE",
                        help="implement this spec (a file name in specs/) instead of the next todo")
    args = parser.parse_args(argv)

    if not (args.once or args.check):
        parser.error("pass --once or --check (continuous mode is not implemented yet)")
    try:
        if args.check:
            cfg = load_config()
            llm = LLM(cfg, Budget(cfg.max_calls, cfg.max_tokens))
            log(f"models at {cfg.base_url}: {llm.list_models()}; using {llm.resolve_model()}")
            for role in ("spec", "implementer", "reviewer"):
                log(f"  {role}: {llm.model_for(role)}")
            return 0
        return run_once(push=not args.no_push, spec_file=args.spec)
    except FactoryStop as e:
        log(f"stopped: {e}")
        events.end_run("stopped", str(e))
        return 3
    except RuntimeError as e:
        log(f"error: {e}")
        events.end_run("fail", str(e))
        return 1
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or e.stdout or "").strip().splitlines()
        msg = f"`{' '.join(map(str, e.cmd))}` failed: {detail[-1] if detail else e.returncode}"
        log(f"error: {msg}")
        events.end_run("fail", msg)
        return 1
    except BaseException as e:
        events.end_run("fail", f"{type(e).__name__}: {e}")
        raise
    finally:
        events.release_lock()


if __name__ == "__main__":
    sys.exit(main())
