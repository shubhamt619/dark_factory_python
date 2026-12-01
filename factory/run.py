"""Entry point: python -m factory.run --once

One iteration: pick (or draft) a spec -> implement on a branch with tests -> open a PR ->
review the PR diff. With auto_merge on, squash-merges only when the reviewer approves
and CI is green; otherwise the PR stays open for a human.
"""
from __future__ import annotations

import argparse
import sys
import time

from factory import agents, events, git_ops
from factory.config import load_config, paused
from factory.git_ops import git
from factory.llm import LLM, Budget, FactoryStop


def log(msg: str):
    print(f"[factory {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    events.log(msg)


def discard_branch(base: str, branch: str):
    git("reset", "--hard")
    git("clean", "-fd", "--", "todo", "tests", "specs")
    git("checkout", base)
    git("branch", "-D", branch, check=False)


def review_stage(llm, spec, cfg, model, budget, previous=None):
    events.stage("review", "running", detail=f"{model} reviewing the diff")
    review = agents.reviewer(llm, spec, git_ops.diff(cfg.base_branch), previous=previous)
    log(f"reviewer verdict: {review.verdict}")
    print(review.markdown(model))
    events.stage("review", "ok" if review.verdict == "approve" else "fail",
                 detail="approved" if review.verdict == "approve" else "changes requested",
                 verdict=review.verdict, summary=review.summary, comments=review.comments,
                 notes=getattr(review, "notes", []),
                 model=model, budget=events.budget_dict(budget))
    return review


def maybe_merge(cfg, pr: str, verdict: str):
    """Merge only when the reviewer approved and CI passed; otherwise leave the PR open."""
    if not cfg.auto_merge:
        log("auto_merge is off; leaving the PR for a human")
        events.stage("ci", "skipped", detail="auto-merge off")
        events.stage("merge", "skipped", detail="left for a human")
        return
    if verdict != "approve":
        log("reviewer did not approve; leaving the PR open")
        events.stage("ci", "skipped", detail="not approved")
        events.stage("merge", "skipped", detail="reviewer did not approve")
        return
    if paused(cfg):
        log("kill switch is on; not merging")
        events.stage("ci", "skipped", detail="paused")
        events.stage("merge", "skipped", detail="kill switch on")
        return
    log(f"waiting up to {cfg.ci_timeout}s for CI")
    events.stage("ci", "running", detail=f"waiting up to {cfg.ci_timeout}s")
    status = git_ops.wait_for_checks(pr, cfg.ci_timeout)
    if status != "pass":
        log(f"CI status is '{status}'; not merging")
        events.stage("ci", "fail", detail=status)
        events.stage("merge", "skipped", detail="CI was not green")
        git_ops.run("gh", "pr", "comment", pr, "--body",
                    f"Factory did not auto-merge: CI status was `{status}`.", check=False)
        return
    events.stage("ci", "ok", detail="all checks passed")
    events.stage("merge", "running", detail="squash merge")
    merged = git_ops.run("gh", "pr", "merge", pr, "--squash", "--delete-branch", check=False)
    if merged.returncode == 0:
        log("CI green and reviewer approved: merged")
        events.stage("merge", "ok", detail="squash merged")
        events.set_outcome("merged")
    else:
        log(f"merge failed: {(merged.stderr or merged.stdout).strip()[-300:]}")
        events.stage("merge", "fail", detail="merge command failed")


def run_once(push: bool = True) -> int:
    """Run one iteration and record it in the event log for the dashboard."""
    cfg = load_config()
    events.begin_run(base_branch=cfg.base_branch, model=cfg.model, push=push)
    rc, default = 1, "error"
    try:
        rc = _run_once(cfg, push)
        default = {0: "done", 1: "failed", 2: "blocked"}.get(rc, "done")
        return rc
    except FactoryStop as e:
        default = "stopped"
        events.log(f"stopped: {e}", level="error")
        raise
    except BaseException as e:
        events.log(f"{type(e).__name__}: {e}", level="error")
        raise
    finally:
        events.end_run(default, rc=rc)


def _run_once(cfg, push: bool) -> int:
    if paused(cfg):
        log(f"kill switch is on ({cfg.kill_file} or FACTORY_PAUSED); doing nothing")
        events.set_outcome("paused")
        return 0
    if not git_ops.is_clean():
        log("working tree is not clean; refusing to run")
        return 2

    git("checkout", cfg.base_branch)
    git("pull", "--ff-only", check=False)

    budget = Budget(cfg.max_calls, cfg.max_tokens)
    llm = LLM(cfg, budget)
    model = llm.resolve_model()
    log(f"server {cfg.base_url} is up; model {model}")
    events.meta(model=model, base_url=cfg.base_url)

    events.stage("spec", "running", detail="picking the next spec")
    spec = agents.spec_agent(llm)
    log(f"spec: {spec.path.name} ({spec.title})")
    events.meta(spec={"file": spec.path.name, "number": spec.number, "title": spec.title})
    events.stage("spec", "ok", detail=spec.title, budget=events.budget_dict(budget))
    if git_ops.has_gh():
        pending = git_ops.open_pr_for(spec.branch)
        if pending:
            log(f"spec already has an open PR ({pending}); nothing to do")
            events.set_outcome("no_op")
            return 0
        # Branches from merged/closed/reverted attempts don't block a new attempt.
        branch = git_ops.free_branch_name(spec.branch)
    elif git_ops.branch_exists(spec.branch):
        log(f"branch {spec.branch} already exists (PR pending?); nothing to do")
        events.set_outcome("no_op")
        return 0
    else:
        branch = spec.branch

    git("checkout", "-b", branch)
    events.meta(branch=branch)
    events.stage("implement", "running", detail=f"{model} writing code and tests")
    try:
        result = agents.implementer(llm, cfg, spec)
    except BaseException:
        events.stage("implement", "fail", detail="stopped", budget=events.budget_dict(budget))
        discard_branch(cfg.base_branch, branch)
        raise
    if not result.ok:
        events.stage("implement", "fail", detail=f"checks failed after {result.attempts} attempts",
                     budget=events.budget_dict(budget))
        events.set_outcome("failed")
        log(f"implementer failed after {result.attempts} attempts; discarding branch")
        print(result.test_output[-2000:])
        discard_branch(cfg.base_branch, branch)
        return 1

    spec.mark_done()
    git("add", "--", "todo", "tests", "specs")
    git("commit", "-m", f"{spec.title} (spec {spec.number:04d})\n\nImplemented by the factory "
        f"agent loop using {model} in {result.attempts} attempt(s).")
    log(f"committed on {branch}: {', '.join(result.files)}")
    events.stage("implement", "ok", detail=f"{len(result.files)} files, {result.attempts} attempt(s)",
                 files=result.files, budget=events.budget_dict(budget))

    review = review_stage(llm, spec, cfg, model, budget)

    # Give the implementer a chance to address the review before anything is pushed.
    for round_ in range(1, cfg.review_rounds + 1):
        if review.verdict == "approve":
            break
        log(f"addressing review (round {round_}/{cfg.review_rounds})")
        events.stage("implement", "running", detail=f"revising (round {round_})")
        fix = agents.implementer(llm, cfg, spec, feedback=review.feedback())
        if not fix.ok:
            events.stage("implement", "ok", detail="revision failed checks; kept first version")
            log("fix attempt did not pass tests; keeping the previous commit")
            git("reset", "--hard")
            git("clean", "-fd", "--", "todo", "tests", "specs")
            break
        git("add", "--", "todo", "tests", "specs")
        if git_ops.is_clean():
            break
        git("commit", "-m", f"Address review feedback (spec {spec.number:04d}, round {round_})")
        result.files = sorted(set(result.files) | set(fix.files))
        events.stage("implement", "ok", detail=f"revision {round_} done",
                     budget=events.budget_dict(budget))
        review = review_stage(llm, spec, cfg, model, budget, previous=review)

    if not push:
        log(f"--no-push: leaving branch {branch} local")
        events.set_outcome("local")
        for name in ("pr", "ci", "merge"):
            events.stage(name, "skipped", detail="--no-push")
    else:
        events.stage("pr", "running", detail="pushing branch")
        git("push", "-u", "origin", branch)
        body = (f"Implements `{spec.path.name}`.\n\nFiles: {', '.join(result.files)}\n\n"
                f"Tests passed after {result.attempts} attempt(s). Budget used: {budget}.")
        if git_ops.has_gh():
            pr = git_ops.run("gh", "pr", "create", "--base", cfg.base_branch, "--head",
                             branch, "--title", spec.title, "--body", body).stdout.strip()
            log(f"opened PR {pr}")
            events.meta(pr=pr)
            events.stage("pr", "ok", detail="PR opened")
            git_ops.run("gh", "pr", "comment", pr, "--body", review.markdown(model), check=False)
            events.set_outcome("pr_open")
            maybe_merge(cfg, pr, review.verdict)
        else:
            url = git_ops.remote_compare_url(branch, cfg.base_branch)
            log("gh not available/authenticated; open the PR here: " + url)
            events.meta(pr=url)
            events.stage("pr", "skipped", detail="open it by hand")
            events.set_outcome("pushed")
            for name in ("ci", "merge"):
                events.stage(name, "skipped", detail="no PR")

    git("checkout", cfg.base_branch)
    log(f"done. budget used: {budget}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    parser.add_argument("--once", action="store_true", help="run a single iteration")
    parser.add_argument("--check", action="store_true", help="only check the server and model")
    parser.add_argument("--no-push", action="store_true", help="commit locally, no push/PR")
    args = parser.parse_args(argv)

    if not (args.once or args.check):
        parser.error("pass --once or --check (continuous mode is not implemented yet)")
    try:
        if args.check:
            cfg = load_config()
            llm = LLM(cfg, Budget(cfg.max_calls, cfg.max_tokens))
            log(f"models at {cfg.base_url}: {llm.list_models()}; using {llm.resolve_model()}")
            return 0
        return run_once(push=not args.no_push)
    except FactoryStop as e:
        log(f"stopped: {e}")
        return 3
    except RuntimeError as e:
        log(f"error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
