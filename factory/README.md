# factory: the agent loop

A small, stdlib-only agent loop that evolves the todo app through specs. It talks to any
OpenAI-compatible server. By default that is a local oMLX server at `http://localhost:8000/v1`.

```
python -m factory.run --check      # is the server up? which model will be used?
python -m factory.run --once       # one iteration: spec -> implement -> PR -> review
python -m factory.run --once --no-push   # same, but keep the branch local
```

## One iteration

1. **Spec agent**: picks the lowest-numbered `specs/NNNN-*.md` with `Status: todo`. If none
   is left, it asks the model to draft a small new spec. A spec whose scenarios use items they
   never added (every scenario starts empty, ids from #1) stops the run here. The run also stops
   before any model call when ruff or pytest does not start.
2. **Implementer**: on branch `factory/NNNN-slug`, the model returns whole files
   (`=== FILE: path` ... `=== END FILE`). Only `.py` files under `todo/` and `tests/` are
   written. For a spec that undoes another one (`Rejects:`), it can also delete
   `tests/test_*.py` files with `=== DELETE: path`. A file can only be deleted if it is on the base branch. Then the quality gate runs (`checks` in config.toml: `ruff check --fix`, then
   pytest, the same as CI). On failure the output goes back to the model, up to
   `max_attempts` times. If every attempt fails, the branch is discarded.
3. On green tests the spec is set to `Status: done` and the change is committed and pushed.
   A PR is opened with `gh` when gh is installed and authenticated. Otherwise the compare
   URL is printed.
4. **Reviewer**: reads the PR diff and returns `approve` or `request_changes`. The verdict is
   posted as a PR comment. It merges only when `auto_merge` is on, the reviewer approves, and CI is green; otherwise the PR stays open.

The loop refuses to run on a dirty working tree. It starts from `base_branch` and returns
there when it finishes.

## Staying mergeable

The factory keeps its pull requests from conflicting with each other:

- Every run starts from the latest `origin/main`. If your local `main` has drifted (it has
  commits GitHub doesn't), those commits are saved on a `factory-backup/main-<time>` branch
  and `main` is reset to match GitHub.
- At the start of every run, any open `factory/*` PR that has fallen behind `main` (for example
  because you merged another PR) is brought up to date: `main` is merged into its branch, and
  if that conflicts, the model resolves the conflicts. The quality gate then has the last word:
  the branch is pushed only if the checks pass. The PR gets a comment either way.
- Before opening its own PR, a run merges the latest `main` into its branch the same way. If
  `main` moves while CI runs, it merges again before merging the PR.
- If it cannot be done safely (conflicts in files the factory does not edit, the model cannot
  resolve them, or the checks still fail), nothing is half-merged: the branch stays as it was,
  the PR is left open with a comment, and it is not auto-merged.

`python -m factory.run --sync` does only the second step, without starting a new spec.

## Configuration

Settings come from the defaults in `config.py`, then `factory/config.toml`, then env vars:

| env var | meaning |
| --- | --- |
| `FACTORY_BASE_URL` | OpenAI-compatible base URL |
| `FACTORY_MODEL` | model id, or `auto` for the first one from `GET /v1/models` |
| `FACTORY_SPEC_MODEL`, `FACTORY_IMPLEMENTER_MODEL`, `FACTORY_REVIEWER_MODEL` | a different model per role (default: `FACTORY_MODEL`). Each must be served, or the run stops at startup |
| `FACTORY_REVIEWER_THINKING` | let the reviewer think before answering, even when `FACTORY_THINKING` is off |
| `FACTORY_API_KEY_ENV` | name of the env var holding the key (default `OMLX_API_KEY`) |
| `FACTORY_MAX_CALLS`, `FACTORY_MAX_TOKENS` | per-run budget cap |
| `FACTORY_MAX_ATTEMPTS` | implementer retries |
| `FACTORY_BASE_BRANCH` | git base branch |
| `FACTORY_STREAM` | stream replies with a live token counter (default on) |
| `FACTORY_THINKING` | allow Qwen-style hidden reasoning (default off, which is faster) |

The API key never goes in the config file. Put it in a `.env` file in the repo root
(gitignored), as a line like `OMLX_API_KEY=your-key`, or export it in your shell. A variable
already set in the environment takes precedence over `.env`. To use another model later (such as Sonnet behind an
OpenAI-compatible endpoint), change `base_url`, `model` and `api_key_env`.

## Safety

- **Kill switch**: `touch .factory-paused` in the repo root, or set `FACTORY_PAUSED=1`.
  It is checked at startup and before every LLM call.
- **Budget**: a run stops with exit code 3 when it reaches `max_calls` or `max_tokens`.
  Uncommitted work on the branch is discarded.

Exit codes: 0 ok or nothing to do, 1 error or implementation failed, 2 dirty tree, 3 stopped,
4 another run holds the lock.

## Measuring runs

```
python -m factory.report            # every run: merged / failed, time, model calls, tokens
python -m factory.report --last 5   # only the newest 5
```

Prints one line per run (outcome, duration, calls, tokens, implementer attempts, the reviewer's
verdicts) and totals. To run several cycles unattended: `for i in 1 2 3 4 5; do python -m factory.run --once || break; done`.
When no spec is left to do, the spec agent drafts a new one each cycle.

## Web UI

```
python -m factory.ui            # http://127.0.0.1:8787
python -m factory.ui --open     # and open it in the browser
```

A live view of the factory. Each run is drawn as a flow: spec, implement, quality gate and
review on the Build row; pull request, CI and merge on the Ship row. The two feedback loops
(retry on failing checks, changes requested by the reviewer) are drawn as arcs and light up
when they are used. Click a step to see its details: the spec text, each implementer
attempt with the files it wrote, the gate output, the reviewer's verdict and comments, and the
PR. The header shows the model, branch and budget use, and the Activity panel shows the run
log. The sidebar lists past runs and the spec queue.

From the UI you can start a run (**Run once**) and flip the kill switch (**Pause** /
**Resume**). Links like `?run=<id>&node=review` open a specific run and step.

How it works: every run appends events to `.factory/runs/<run_id>.jsonl` (see
`factory/events.py`), and the UI polls them once a second. The server uses only the
standard library, listens on 127.0.0.1 only, and rejects cross-site requests to its actions.

Only one run can work in a checkout at a time: a run takes `.factory/run.lock`, and a second
run refuses to start while the first is alive. If a run's `git pull` brings in new factory
code, the run restarts itself so it uses that code.

### New spec

**New spec** in the top bar turns a plain-English request into a spec without leaving the UI:

1. Describe the change. Leave **Apply to** on "Let the model decide" and the model either writes
   a new spec or revises an existing one. Pick a spec there to force a revision of that one.
2. Review the drafted spec (markdown) and edit it. Nothing has been written yet.
3. **Save & run factory** puts it in the queue (shown above the spec list in the sidebar).
   Untick "Run the factory after saving" to only save it.

The queue runs one item at a time, and waits while another run holds the lock or the factory is
paused. For each item it writes the spec into `specs/` (a revised spec goes back to
`Status: todo`) and starts `python -m factory.run --once --spec <file>`. The spec file is
committed on the run's branch together with the code, so the PR shows the spec and its
implementation together. Changes under `specs/` don't count as a dirty working tree, and a failed
run never deletes the spec, so you can run it again. `.factory/runner.log` has the output of
queued runs, and `FACTORY_UI_DEMO=1` fakes drafting and runs for trying the dialog without a model.

## Evidence images

Scenario evidence is drawn with Pillow from the captured output (colors included). Nothing is
launched, no browser, Terminal or screen capture is used, and scenarios run with a minimal
environment (no tokens or keys, `HOME` is a temp folder). Install Pillow with
`pip install pillow pyte` (pyte lays the output out like a terminal); without it, scenarios still run and the PR simply has no images.

### GitHub issues

While the dashboard runs, it checks the repository's open issues every `issue_poll` seconds
(default 120, 0 = off) through GitHub's public API, without a login. So the repository must be
public. Only issues by `issue_authors` are read (`shubhamt619` in `config.toml`; an empty list means the repository owner).

1. An intent agent reads each new issue against the specs and the code.
2. Understood: a bar asks "Should the factory work on issue #N?". **Yes** writes a spec, lets the
   model check its scenarios against the current app once, and queues the run. **No** dismisses it.
3. Not clear: the **Needs input** tab shows the questions. Your answer is read with the issue.

Nothing is written or run before a Yes. Issue text is treated as untrusted data. The spec carries
`Issue: #N`, and the PR says `Closes #N`, so merging it closes the issue. The agent waits while the
factory is paused or running.

At each step the factory comments on the issue: picked up, needs input, waiting for a go-ahead,
approved, queued, work started, pull request open, merged, failed, canceled or dismissed. The texts
are fixed; model output and local errors are never posted. Comments are posted by `gh`, as the
account it is signed in with. Set `issue_comments = false` to turn them off.
