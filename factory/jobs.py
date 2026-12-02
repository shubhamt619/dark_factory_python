"""Background work behind the dashboard: drafting specs with the model, and a run queue.

Specs saved from the dashboard go into a queue. A single worker writes each spec into specs/ just
before its run (so a running factory never picks up a half-queued spec), then starts
`python -m factory.run --once --spec <file>` and records the outcome. Only one run happens at a
time, whether it came from the queue or from a terminal.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import uuid

from factory import events, git_ops, specs, specwriter
from factory.config import REPO_ROOT, load_config, paused
from factory.llm import LLM, Budget

STATE_DIR = REPO_ROOT / ".factory"
QUEUE_FILE = STATE_DIR / "queue.json"
RUNNER_LOG = STATE_DIR / "runner.log"
FILE_RE = specs.SPEC_RE
KEEP_FINISHED = 12


class Jobs:
    def __init__(self, demo: bool = False, poll: float = 1.0):
        self.demo, self.poll = demo, poll
        self._lock = threading.RLock()
        self._drafts: dict[str, dict] = {}
        self._items: list[dict] = self._load()
        self._worker: threading.Thread | None = None

    # ------------------------------------------------------------------ drafts
    def start_draft(self, request: str, pinned: str | None = None) -> str:
        request = request.strip()
        if not request:
            raise ValueError("Describe the feature or change you want.")
        if len(request) > 4000:
            raise ValueError("That request is too long (4,000 characters at most).")
        if pinned and (not FILE_RE.match(pinned) or specs.get(pinned) is None):
            raise ValueError("That spec does not exist.")
        draft_id = uuid.uuid4().hex[:10]
        with self._lock:
            self._drafts[draft_id] = {"status": "running", "started": time.time()}
        threading.Thread(target=self._draft, args=(draft_id, request, pinned), daemon=True).start()
        return draft_id

    def _draft(self, draft_id: str, request: str, pinned: str | None):
        try:
            if self.demo:
                time.sleep(2.5)
                result = _demo_draft(request, pinned)
            else:
                cfg = load_config()
                llm = LLM(cfg, Budget(3, cfg.max_tokens))
                llm.resolve_model()
                result = specwriter.draft_spec(llm, request, pinned)
            outcome = {"status": "done", "draft": result.as_dict()}
        except Exception as e:  # noqa: BLE001  (shown to the user in the dialog)
            outcome = {"status": "error", "error": str(e)[:600]}
        with self._lock:
            self._drafts[draft_id].update(outcome)

    def draft_status(self, draft_id: str) -> dict | None:
        with self._lock:
            d = self._drafts.get(draft_id)
            return dict(d, now=time.time()) if d else None

    # ------------------------------------------------------------------ queue
    def enqueue(self, action: str, file: str | None, text: str, run: bool) -> dict:
        text = specwriter.validate(text)
        title = text.splitlines()[0].lstrip("# ").strip()
        with self._lock:
            if action == "update":
                if not file or not FILE_RE.match(file) or not (
                        specs.get(file) or any(i["file"] == file for i in self._items)):
                    raise ValueError("That spec does not exist.")
            elif action == "new":
                file = f"{self._next_number():04d}-{specs.slugify(title)}.md"
            else:
                raise ValueError("Unknown action.")
            item = {"id": uuid.uuid4().hex[:10], "action": action, "file": file, "title": title,
                    "text": text, "run": bool(run), "state": "queued", "note": "",
                    "created": time.time(), "started": None, "ended": None, "run_id": None,
                    "outcome": None}
            self._items.append(item)
            self._save()
        self.ensure_worker()
        return self._public(item)

    def cancel(self, item_id: str) -> bool:
        with self._lock:
            for item in self._items:
                if item["id"] == item_id and item["state"] == "queued":
                    item.update(state="canceled", ended=time.time())
                    self._save()
                    return True
        return False

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [self._public(i) for i in self._items[-KEEP_FINISHED - 5:]]

    @staticmethod
    def _public(item: dict) -> dict:
        return {k: v for k, v in item.items() if k != "text"}

    def _next_number(self) -> int:
        taken = [s.number for s in specs.all_specs()] + git_ops.claimed_spec_numbers()
        for item in self._items:
            m = FILE_RE.match(item["file"])
            if m and item["state"] in ("queued", "running"):
                taken.append(int(m.group(1)))
        return max(taken, default=0) + 1

    # ------------------------------------------------------------------ worker
    def ensure_worker(self):
        with self._lock:
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._loop, daemon=True)
            self._worker.start()

    def _loop(self):
        while True:
            item = self._pick()
            if item is None:
                time.sleep(self.poll)
                if not self._has_queued():
                    return
                continue
            self._execute(item)

    def _has_queued(self) -> bool:
        with self._lock:
            return any(i["state"] == "queued" for i in self._items)

    def _pick(self) -> dict | None:
        """Next queued item, once nothing else is running. Sets a waiting note otherwise."""
        with self._lock:
            queued = [i for i in self._items if i["state"] == "queued"]
            if not queued:
                return None
            item = queued[0]
            wait = self._wait_reason(item)
            if wait:
                if item["note"] != wait:
                    item["note"] = wait
                    self._save()
                return None
            item.update(state="running", started=time.time(), note="")
            self._save()
            return item

    def _wait_reason(self, item: dict) -> str:
        if self.demo:
            return ""
        if item["run"] and paused(load_config()):
            return "Waiting: the factory is paused"
        if events.lock_holder():
            return "Waiting for the current run to finish"
        return ""

    def _execute(self, item: dict):
        try:
            if self.demo:
                time.sleep(4)
                self._finish(item, "done", "Demo: nothing was run", None)
                return
            (REPO_ROOT / "specs").mkdir(exist_ok=True)
            (REPO_ROOT / "specs" / item["file"]).write_text(item["text"])
            if not item["run"]:
                self._finish(item, "saved", "Saved to specs/. The next run will include it.", None)
                return
            STATE_DIR.mkdir(exist_ok=True)
            with open(RUNNER_LOG, "ab") as log:
                log.write(f"\n--- {time.strftime('%H:%M:%S')} {item['file']}\n".encode())
                proc = subprocess.run(
                    [sys.executable, "-m", "factory.run", "--once", "--spec", item["file"]],
                    cwd=REPO_ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
            run = self._find_run(item["started"])
            outcome = _outcome(run)
            if proc.returncode == 0:
                self._finish(item, "done", "", run, outcome)
            else:
                note = {2: "Blocked: the working tree has changes outside specs/",
                        3: "Stopped: a budget was hit or the kill switch is on",
                        4: "Another factory run was already in progress"}.get(
                    proc.returncode, f"The run failed (exit {proc.returncode}). See .factory/runner.log")
                self._finish(item, "failed", note, run, outcome)
        except Exception as e:  # noqa: BLE001  (recorded on the queue item)
            self._finish(item, "failed", f"{type(e).__name__}: {e}"[:300], None)

    @staticmethod
    def _find_run(since: float) -> dict | None:
        from factory.ui import server  # imported late: the server imports this module
        runs = [r for r in server.list_runs(limit=5) if (r.get("started") or 0) >= since - 2]
        return runs[0] if runs else None

    def _finish(self, item: dict, state: str, note: str, run: dict | None, outcome: str | None = None):
        with self._lock:
            item.update(state=state, note=note, ended=time.time(),
                        run_id=run["id"] if run else None, outcome=outcome,
                        pr=run.get("pr") if run else None)
            self._save()

    # ------------------------------------------------------------------ persistence
    def _load(self) -> list[dict]:
        try:
            items = json.loads(QUEUE_FILE.read_text())
        except (OSError, ValueError):
            return []
        for item in items:
            if item.get("state") == "running":  # the server stopped mid-run
                item.update(state="failed", note="Interrupted: the dashboard was restarted",
                            ended=time.time())
        return items[-(KEEP_FINISHED + 20):]

    def _save(self):
        try:
            STATE_DIR.mkdir(exist_ok=True)
            tmp = QUEUE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._items[-(KEEP_FINISHED + 20):]))
            tmp.replace(QUEUE_FILE)
        except OSError:
            pass


def _outcome(run: dict | None) -> str | None:
    """The dashboard's words for how a run ended."""
    if not run:
        return None
    if run.get("merged"):
        return "merged"
    return {"ok": "pr_open" if run.get("pr") else "done", "fail": "failed", "stopped": "stopped",
            "noop": "no_op", "interrupted": "failed"}.get(run["status"], run["status"])


def _demo_draft(request: str, pinned: str | None) -> specwriter.Draft:
    words = re.findall(r"[A-Za-z]+", request)
    title = " ".join(words[:4]).capitalize() or "New feature"
    text = (f"# {title}\nStatus: todo\n\n## Goal\n{request.strip()[:200]}\n\n"
            "## Acceptance criteria\n- The command prints the expected result and exits 0.\n"
            "- An unknown input prints a clear message and exits 1.\n"
            "- Existing commands behave exactly as before.\n")
    existing = specs.get(pinned) if pinned else None
    return specwriter.Draft("update" if existing else "new", pinned if existing else None,
                            title, text, existing.text if existing else None)
