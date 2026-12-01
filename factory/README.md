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
   is left, it asks the model to draft a small new spec.
2. **Implementer**: on branch `factory/NNNN-slug`, the model returns whole files
   (`=== FILE: path` ... `=== END FILE`). Only `.py` files under `todo/` and `tests/` are
   written. Then the quality gate runs (`checks` in config.toml: `ruff check --fix`, then
   pytest, the same as CI). On failure the output goes back to the model, up to
   `max_attempts` times. If every attempt fails, the branch is discarded.
3. On green tests the spec is set to `Status: done` and the change is committed and pushed.
   A PR is opened with `gh` when gh is installed and authenticated. Otherwise the compare
   URL is printed.
4. **Reviewer**: reads the PR diff and returns `approve` or `request_changes`. The verdict is
   posted as a PR comment. It merges only when `auto_merge` is on, the reviewer approves, and CI is green; otherwise the PR stays open.

The loop refuses to run on a dirty working tree. It starts from `base_branch` and returns
there when it finishes.

## Dashboard

```
python -m factory.ui           # http://localhost:8787
python -m factory.ui --demo    # preview with simulated runs, no model needed
```

Every run appends events to `.factory/events.jsonl` (gitignored, override with
`FACTORY_EVENTS_FILE`). The dashboard reads that file and shows each run as a flow: spec,
implement, checks, review, pull request, CI, merge. Click a node to filter the activity log
to that stage. The Pause button creates or removes the `.factory-paused` kill switch.

The server is stdlib only, listens on 127.0.0.1, and rejects requests whose Host or Origin
is not local. The code is in `factory/ui/` (no build step, no CDN).

## Configuration

Settings come from the defaults in `config.py`, then `factory/config.toml`, then env vars:

| env var | meaning |
| --- | --- |
| `FACTORY_BASE_URL` | OpenAI-compatible base URL |
| `FACTORY_MODEL` | model id, or `auto` for the first one from `GET /v1/models` |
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

Exit codes: 0 ok or nothing to do, 1 error or implementation failed, 2 dirty tree, 3 stopped.
