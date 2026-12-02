"""Entry point: python -m factory.run --once

One iteration: pick (or draft) a spec -> implement on a branch with tests -> open a PR ->
review the PR diff. With auto_merge on, squash-merges only when the reviewer approves
and CI is green; otherwise the PR stays open for a human.

Every step is recorded in .factory/runs/<run_id>.jsonl for the UI (python -m factory.ui).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time

from factory import agents, events, git_ops, issues, sync, verify
from factory.config import REPO_ROOT, load_config, paused
from factory.git_ops import git
from factory.llm import LLM, Budget, FactoryStop


def log(msg: str):
    print(f"[factory {time.strftime('%H:%M:%S')}] {msg}", flush=True)
    events.log(msg)


def discard_branch(base: str, branch: str):
    """Throw away a failed attempt, but never the spec the run was started for."""
    kept = git_ops.snapshot_specs()
    git("reset", "--hard")
    git("clean", "-fd", "--", "todo", "tests")
    git("checkout", base)
    git("branch", "-D", branch, check=False)
    git_ops.restore_specs(kept)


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


def maybe_merge(cfg, pr: str, verdict: str, hold: str | None = None, branch: str | None = None,
                refresh=None):
    """Merge only when the reviewer approved and CI passed; otherwise leave the PR open.
    `hold` is a reason not to merge; `refresh()` brings the branch up to date with the base
    branch and returns a SyncResult, used when another PR was merged while CI was running."""
    if not cfg.auto_merge:
        log("auto_merge is off; leaving the PR for a human")
        events.stage("ci", "skipped", reason="auto_merge is off")
        events.stage("merge", "skipped", reason="auto_merge is off")
        return
    if hold:
        log(f"not merging: {hold}")
        events.stage("ci", "skipped", reason=hold)
        events.stage("merge", "skipped", reason=hold)
        git_ops.run("gh", "pr", "comment", pr, "--body", f"Factory did not auto-merge: {hold}",
                    check=False)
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
    status = "none"
    for round_ in range(3):
        log(f"waiting up to {cfg.ci_timeout}s for CI")
        events.stage("ci", "running", timeout=cfg.ci_timeout)
        status = git_ops.wait_for_checks(pr, cfg.ci_timeout)
        events.stage("ci", "ok" if status == "pass" else "fail", result=status)
        if status != "pass" or refresh is None or not branch or not git_ops.fetch(cfg.base_branch):
            break
        if git_ops.is_ancestor(f"origin/{cfg.base_branch}", f"origin/{branch}"):
            break
        log(f"{cfg.base_branch} moved while CI ran; bringing the branch up to date first")
        result = refresh()
        if not result.ok:
            hold = f"{cfg.base_branch} moved on and the branch could not be updated: {result.note}"
            events.stage("merge", "skipped", reason=hold)
            git_ops.run("gh", "pr", "comment", pr, "--body", f"Factory did not auto-merge: {hold}",
                        check=False)
            return
        status = "refreshed"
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


def capture_evidence(spec, push: bool) -> dict | None:
    """Run the scenarios on the final code, screenshot each one and commit the screenshots to
    evidence/<spec>/ on the branch (only when pushing). Returns a summary for the PR body."""
    results = verify.run_all(spec.text)
    if not results:
        return None
    events.stage("verify", "running", final=True, count=len(results))
    folder = REPO_ROOT / "evidence" / f"{spec.number:04d}-{spec.slug}"
    files = verify.capture_evidence(f"{spec.number:04d} {spec.title}", results, folder)
    run_folder = events.run_dir()
    if run_folder:
        for f in files:
            shutil.copy2(f, run_folder / f.name)
    ok = all(r.ok for r in results)
    events.stage("verify", "ok" if ok else "fail", final=True, scenarios=verify.as_dicts(results),
                 screenshots=[f.name for f in files])
    log(f"scenarios on the final code: {sum(r.ok for r in results)}/{len(results)} passed; "
        f"{len(files)} screenshot(s)")
    sha = None
    if files and push:
        git("add", "--", "evidence")
        git("commit", "-q", "-m", f"Evidence: end-to-end scenarios for spec {spec.number:04d}")
        sha = git("rev-parse", "HEAD")
    elif files:
        shutil.rmtree(folder, ignore_errors=True)
    return {"ok": ok, "results": results, "files": files, "sha": sha}


def evidence_markdown(evidence: dict) -> str:
    rows = ["## End-to-end scenarios", "",
            "Run for real against the `todo` CLI in a fresh folder, on the final code of this PR.", "",
            "| Scenario | Result |", "|---|---|"]
    rows += [f"| {r.name} | {'✅ pass' if r.ok else '❌ fail'} |" for r in evidence["results"]]
    slug, sha = git_ops.repo_slug(), evidence["sha"]
    if evidence["files"] and slug and sha:
        rows += ["", "<details open><summary>Screenshots</summary>", ""]
        for f in evidence["files"]:
            rel = f.relative_to(REPO_ROOT).as_posix()
            rows.append(f"![{f.stem}](https://github.com/{slug}/blob/{sha}/{rel}?raw=true)")
        rows += ["", "</details>"]
    return "\n".join(rows)


def refresh_branch(llm, cfg, spec, branch: str):
    """Merge the latest base into this run's branch and push it (another PR was merged)."""
    git("checkout", branch)
    result = sync.merge_base(llm, cfg, context=f"Feature branch for spec {spec.path.name}:\n{spec.text}")
    if result.ok and result.status != "current":
        git("push", "origin", branch)
    git("checkout", cfg.base_branch)
    return result


def update_and_maybe_reexec(cfg):
    """Check out and pull the base branch. If that changed the factory's own code,
    restart so this run uses the new code (same PID, so the run lock stays ours)."""
    with git_ops.specs_set_aside():
        git("checkout", cfg.base_branch)
        before = git("rev-parse", "HEAD")
        sync.sync_base(cfg.base_branch)
    after = git("rev-parse", "HEAD")
    if before == after or os.environ.get("FACTORY_REEXEC"):
        return
    if git_ops.run("git", "diff", "--quiet", before, after, "--", "factory",
                   check=False).returncode != 0:
        log("factory code was updated by the pull; restarting with the new code")
        sys.stdout.flush()
        os.environ["FACTORY_REEXEC"] = "1"
        os.execv(sys.executable, [sys.executable, "-m", "factory.run", *sys.argv[1:]])


def run_sync() -> int:
    """Only bring open factory PRs up to date with the base branch (no new spec, no new PR)."""
    cfg = load_config()
    holder = events.acquire_lock()
    if holder is not None:
        log(f"another factory run is in progress (pid {holder}); refusing to start")
        return 4
    if not git_ops.is_clean():
        log("working tree is not clean; refusing to run")
        return 2
    with git_ops.specs_set_aside():
        sync.sync_base(cfg.base_branch)
        llm = LLM(cfg, Budget(cfg.max_calls, cfg.max_tokens))
        llm.resolve_model()
        done = sync.sync_open_prs(llm, cfg)
    log(f"synced {len(done)} open PR(s)" if done else "no open factory PR is behind; nothing to do")
    return 0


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
    agents.check_tools(cfg)
    budget = Budget(cfg.max_calls, cfg.max_tokens)
    llm = LLM(cfg, budget)
    model = llm.resolve_model()
    roles = {r: llm.model_for(r) for r in ("spec", "implementer", "reviewer")}
    events.emit("model", model=model, roles=roles)
    log(f"server {cfg.base_url} is up; model {model}")
    if len(set(roles.values())) > 1:
        log("models per role: " + ", ".join(f"{r}={m}" for r, m in roles.items()))

    with git_ops.specs_set_aside():
        try:
            sync.sync_open_prs(llm, cfg)
        except FactoryStop:
            raise
        except Exception as e:  # noqa: BLE001 - housekeeping must never stop the real run
            log(f"could not sync open PRs: {e}")
            git_ops.run("git", "reset", "--hard", check=False)
            git("checkout", cfg.base_branch, check=False)

    try:
        spec = agents.spec_agent(llm, spec_file)
    except agents.NoNewSpec as e:
        log(str(e))
        events.end_run("noop", str(e))
        return 0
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

    # Other specs edited locally (a status, say) go into this PR; keep them on the base too until it merges.
    edits = {rel: t for rel, t in git_ops.edited_specs().items() if not rel.endswith("/" + spec.path.name)}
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

    hold = None
    if push:
        merged_in = sync.merge_base(llm, cfg, context=f"Feature branch for spec {spec.path.name}:\n{spec.text}")
        if not merged_in.ok:
            hold = f"{cfg.base_branch} moved on and the branch could not be updated: {merged_in.note}"
            log(hold)

    # Final end-to-end check on exactly what will be pushed (after main was merged in), with
    # screenshots committed as evidence for the PR.
    evidence = capture_evidence(spec, push)
    if evidence and not evidence["ok"] and not hold:
        hold = "end-to-end scenarios fail on the final code"
        log(hold)

    pr = None
    if not push:
        log(f"--no-push: leaving branch {branch} local")
        events.stage("pr", "skipped", reason="--no-push")
    else:
        events.stage("pr", "running", branch=branch)
        git("push", "-u", "origin", branch)
        body = (f"Implements `{spec.path.name}`.\n\nFiles: {', '.join(result.files)}\n\n"
                f"Tests passed after {result.attempts} attempt(s). Budget used: {budget}.")
        issue = issues.issue_of(spec.text)
        if issue:
            body += f"\n\nCloses #{issue}"
        if evidence:
            body += "\n\n" + evidence_markdown(evidence)
        if git_ops.has_gh():
            pr = git_ops.run("gh", "pr", "create", "--base", cfg.base_branch, "--head",
                             branch, "--title", spec.title, "--body", body).stdout.strip()
            log(f"opened PR {pr}")
            events.stage("pr", "ok", url=pr, branch=branch, title=spec.title)
            comment = verdict.markdown(llm.model_for("reviewer"))
            git_ops.run("gh", "pr", "comment", pr, "--body", comment, check=False)
            maybe_merge(cfg, pr, verdict.verdict, hold=hold, branch=branch,
                        refresh=lambda: refresh_branch(llm, cfg, spec, branch))
        else:
            url = git_ops.remote_compare_url(branch, cfg.base_branch)
            log("gh not available/authenticated; open the PR here: " + url)
            events.stage("pr", "warn", compare_url=url, branch=branch,
                         reason="gh is not available; open the PR by hand.")

    git("checkout", cfg.base_branch)
    git_ops.restore_specs(edits)
    log(f"done. budget used: {budget}")
    events.end_run("ok", f"Review: {verdict.verdict}", pr=pr, verdict=verdict.verdict,
                   calls=budget.calls, tokens=budget.tokens)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    parser.add_argument("--once", action="store_true", help="run a single iteration")
    parser.add_argument("--check", action="store_true", help="only check the server and model")
    parser.add_argument("--sync", action="store_true",
                        help="only bring open factory PRs up to date with the base branch")
    parser.add_argument("--no-push", action="store_true", help="commit locally, no push/PR")
    parser.add_argument("--spec", metavar="FILE",
                        help="implement this spec (a file name in specs/) instead of the next todo")
    args = parser.parse_args(argv)

    if not (args.once or args.check or args.sync):
        parser.error("pass --once, --check or --sync (continuous mode is not implemented yet)")
    try:
        if args.check:
            cfg = load_config()
            llm = LLM(cfg, Budget(cfg.max_calls, cfg.max_tokens))
            log(f"models at {cfg.base_url}: {llm.list_models()}; using {llm.resolve_model()}")
            for role in ("spec", "implementer", "reviewer"):
                log(f"  {role}: {llm.model_for(role)}")
            return 0
        if args.sync:
            return run_sync()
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
