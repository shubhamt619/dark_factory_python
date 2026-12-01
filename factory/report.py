"""Summarise factory runs: how many merged or failed, how long they took, what they cost.

    python -m factory.report            # every run in .factory/runs
    python -m factory.report --last 5   # only the newest 5
"""
from __future__ import annotations

import argparse
from pathlib import Path

from factory import events
from factory.ui.server import read_events


def outcome(status: str, merged: bool, pr: str | None) -> str:
    if merged:
        return "merged"
    if status == "ok":
        return "pr open" if pr else "no pr"
    return {"fail": "failed", "stopped": "stopped", "noop": "nothing to do"}.get(status, status)


def analyse(path: Path) -> dict:
    r = {"id": path.stem, "spec": "-", "status": "running", "merged": False, "pr": None,
         "started": None, "ended": None, "calls": 0, "tokens": 0, "attempts": 0,
         "verdicts": [], "msg": ""}
    for e in read_events(path):
        t, node = e.get("type"), e.get("node")
        if t == "run_start":
            r["started"] = e["ts"]
        elif t == "budget":
            r["calls"], r["tokens"] = e.get("calls", 0), e.get("tokens", 0)
        elif t == "stage":
            if node == "spec" and e.get("status") == "ok":
                r["spec"] = f"{e.get('number', 0):04d} {e.get('title', '')}"
            elif node == "implement" and e.get("status") == "running":
                r["attempts"] += 1
            elif node == "review" and e.get("verdict"):
                r["verdicts"].append(e["verdict"])
            elif node == "pr" and e.get("url"):
                r["pr"] = e["url"]
            elif node == "merge" and e.get("status") == "ok":
                r["merged"] = True
        elif t == "run_end":
            r["status"], r["ended"], r["msg"] = e.get("status"), e["ts"], e.get("msg", "")
    r["outcome"] = outcome(r["status"], r["merged"], r["pr"])
    r["secs"] = (r["ended"] - r["started"]) if r["ended"] and r["started"] else None
    return r


def collect(last: int | None = None, runs_dir: Path | None = None) -> list[dict]:
    runs_dir = runs_dir or events.RUNS_DIR
    paths = sorted(runs_dir.glob("*.jsonl")) if runs_dir.exists() else []
    if last:
        paths = paths[-last:]
    return [analyse(p) for p in paths]


def render(runs: list[dict]) -> str:
    if not runs:
        return "No runs yet."
    head = f"{'run':<16} {'outcome':<13} {'time':>6} {'calls':>5} {'tokens':>8} {'impl':>4}  reviews / spec"
    lines = [head, "-" * 90]
    for r in runs:
        secs = f"{r['secs']:.0f}s" if r["secs"] is not None else "-"
        reviews = ",".join(v.replace("request_changes", "changes") for v in r["verdicts"]) or "-"
        lines.append(f"{r['id']:<16} {r['outcome']:<13} {secs:>6} {r['calls']:>5} "
                     f"{r['tokens']:>8} {r['attempts']:>4}  {reviews} / {r['spec']}")
    done = [r for r in runs if r["secs"] is not None]
    count = {}
    for r in runs:
        count[r["outcome"]] = count.get(r["outcome"], 0) + 1
    lines += ["-" * 90, f"{len(runs)} runs: " + ", ".join(f"{n} {k}" for k, n in sorted(count.items()))]
    if done:
        lines.append(f"average per finished run: {sum(r['secs'] for r in done) / len(done):.0f}s, "
                     f"{sum(r['tokens'] for r in done) // len(done)} tokens, "
                     f"{sum(r['calls'] for r in done) / len(done):.1f} model calls")
    lines.append(f"total tokens: {sum(r['tokens'] for r in runs)}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory.report")
    parser.add_argument("--last", type=int, help="only the newest N runs")
    args = parser.parse_args(argv)
    print(render(collect(args.last)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
