# dark_factory_python

A proof of concept for a "dark factory": agents that evolve a small Python
app (a CLI todo list in `todo/`) through spec-driven development.

- `todo/`: the app being built
- `specs/`: one markdown spec per change (see `specs/README.md`)
- `tests/`: pytest suite; the quality gate every change must pass
- `factory/`: the agent loop (`python -m factory.run --once`, see `factory/README.md`)

Run tests: `pip install pytest && pytest`

## Dashboard

A local web page that shows what the factory is doing, and lets you drive it without leaving the browser. It uses only the Python standard library and listens on 127.0.0.1.

```
python -m factory.ui            # http://127.0.0.1:8787
python -m factory.ui --open     # and open it in the browser
python -m factory.ui --port 9000
```

If your model server needs an API key, put it in `.env` (see `factory/README.md`) or export it in the shell you start the dashboard from, so the footer can show the model as connected. Stop the dashboard with Ctrl-C. To restart it after a `git pull`, stop it and start it again.

![A run in progress: the review step is reading the diff](docs/screenshots/dashboard-running.png)

### Reading the screen

- **Flow canvas (centre).** Each run is a flow. The Build row is Spec, Implement, Quality gate (ruff and pytest) and Review. The Ship row is Pull request, CI and Merge. A step shows its state (waiting, running, done, failed, skipped) and a one-line result. The two arcs above the Build row are the feedback loops: *Retry on failure* when the checks fail and the implementer tries again, and *Changes requested* when the reviewer sends the code back. An arc lights up, with a count, when it is used. Drag to pan, scroll or use the **+ / − / Fit** buttons to zoom.
- **Runs (left).** Every run, newest first, with its spec, status and duration: Running, Merged, PR open (the PR was opened but not merged), or Failed. Click one to open it.
- **Spec queue (left, below).** All specs with their status (To do, Done or Rejected; the first To do is tagged Next) and the items you queued from the UI.
- **Inspector (right).** Click any step to see its details: the spec text, each implementer attempt with the files it wrote, the quality gate output, the reviewer's verdict and comments, and the PR link.
- **Header.** The model, the branch, model calls used out of the limit, and tokens used out of the limit.
- **Activity (bottom).** The run log, live.
- **Footer (left).** The model server address and the model in use.

![A merged run: the reviewer asked for a change once, the implementer fixed it, then the PR was merged](docs/screenshots/dashboard-merged.png)

### What you can do from it

- **Run once** runs one iteration: it picks the next spec with `Status: todo` and takes it through to a PR, and merges it when the reviewer approves and CI is green. It is the same as `python -m factory.run --once`. If the run cannot start (for example the working tree has uncommitted changes), you get a red message that says why.
- **Pause / Resume** is the kill switch. While paused, no new run starts and a running one stops before its next model call. It creates or removes the `.factory-paused` file in the repo root.
- **New spec** turns a plain-English request into a spec (see below).
- **GitHub issues.** A bar asks before the factory works on an issue it understood; the **Needs input** tab has the ones that are unclear. Only allowed authors' issues are read (see `factory/README.md`).
- **Spec status.** The dropdown on each spec sets To do, Done or Rejected. The factory never runs a rejected spec or proposes it again. Nothing is committed right away: the change goes into the next run's PR. It is refused while a run is in progress.
- **Deep links.** `?run=<run id>&node=review` opens a specific run and step, so you can share a view. Run files are in `.factory/runs/`.

### New spec: describe a change, let the factory build it

1. Click **New spec** and describe the change, for example "Add a command to remove all completed items in one go". Leave **Apply to** on "Let the model decide": the model writes a new spec, or revises an existing one if your request refines it. Pick a spec in that list to force a revision of that spec.
2. Click **Draft spec**. When the model has written it, you can read and edit the spec. Nothing has been written to the repo yet.
3. Click **Save & run factory**. The spec is added to the queue and the factory runs it. Untick "Run the factory after saving" to only save the spec.

![Reviewing a drafted spec before it is saved and run](docs/screenshots/new-spec-review.png)

The queue runs one item at a time. It waits while another run is in progress or the factory is paused, and an item that failed shows its reason in the spec queue (the full output is in `.factory/runner.log`). The spec file is committed on the run's branch together with the code, so the PR shows the spec and its implementation together. A failed run never deletes your spec, so you can run it again.

![A failed run: the implementer used all three attempts without producing a working change](docs/screenshots/dashboard-failed.png)

### When something does not work

- **Nothing happens after Run once.** Look at `.factory/launcher.log`, which has the output of runs started from the page. Typical causes are uncommitted changes in the working tree, a failing `git pull`, another run holding `.factory/run.lock`, or a model server that is not running.
- **Queued run failed.** See `.factory/runner.log`.
- **Only one run at a time** can work in a checkout. A second run refuses to start while the first is alive.
- **Trying the page without a model:** `FACTORY_UI_DEMO=1 python -m factory.ui` fakes drafting and runs.

The screenshots above were taken from a real run of the factory against a scripted stand-in for the model, so the flow, the retry and the review loop are what the dashboard really draws.
