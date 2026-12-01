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
         "verdicts": [], "msg": "", "model": None, "gate_fails": 0, "drafted": False}
    for e in read_events(path):
        t, node = e.get("type"), e.get("node")
        if t == "run_start":
            r["started"], r["pid"] = e["ts"], e.get("pid")
        elif t == "model":
            r["model"] = e.get("model")
        elif t == "budget":
            r["calls"], r["tokens"] = e.get("calls", 0), e.get("tokens", 0)
        elif t == "stage":
            if node == "spec" and e.get("status") == "ok":
                r["spec"] = f"{e.get('number', 0):04d} {e.get('title', '')}"
                r["drafted"] = bool(e.get("drafted"))
            elif node == "checks" and e.get("status") == "fail":
                r["gate_fails"] += 1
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
    if r["status"] == "running" and events.lock_holder() != r.pop("pid", None):
        r["status"] = "interrupted"  # no live process owns this run any more
    r.pop("pid", None)
    r["outcome"] = outcome(r["status"], r["merged"], r["pr"])
    r["secs"] = (r["ended"] - r["started"]) if r["ended"] and r["started"] else None
    return r


def collect(last: int | None = None, runs_dir: Path | None = None) -> list[dict]:
    runs_dir = runs_dir or events.RUNS_DIR
    paths = sorted(runs_dir.glob("*.jsonl")) if runs_dir.exists() else []
    if last:
        paths = paths[-last:]
    return [analyse(p) for p in paths]


def _median(values: list[float]) -> float | None:
    values = sorted(values)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def insights(runs: list[dict]) -> dict:
    """Aggregates for the dashboard's Insights view."""
    finished = [r for r in runs if r["status"] not in ("running", "noop", "interrupted")]
    merged = [r for r in finished if r["merged"]]
    first_try = [r for r in merged if r["attempts"] <= 1 and "request_changes" not in r["verdicts"]]
    timed = [r for r in finished if r["secs"] is not None]
    outcomes: dict[str, int] = {}
    for r in runs:
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
    attempts = {"1": 0, "2": 0, "3+": 0}
    for r in finished:
        if r["attempts"]:
            attempts["1" if r["attempts"] == 1 else "2" if r["attempts"] == 2 else "3+"] += 1
    first_reviews = [r["verdicts"][0] for r in finished if r["verdicts"]]
    models: dict[str, dict] = {}
    for r in finished:
        if not r["model"]:
            continue  # failed before any model call
        m = models.setdefault(r["model"] or "unknown", {"runs": 0, "merged": 0, "secs": [],
                                                       "tokens": 0})
        m["runs"] += 1
        m["merged"] += r["merged"]
        m["tokens"] += r["tokens"]
        if r["secs"] is not None:
            m["secs"].append(r["secs"])
    return {
        "runs": len(runs),
        "finished": len(finished),
        "merged": len(merged),
        "merge_rate": len(merged) / len(finished) if finished else None,
        "first_try": len(first_try),
        "median_secs": _median([r["secs"] for r in timed]),
        "avg_tokens": sum(r["tokens"] for r in finished) / len(finished) if finished else None,
        "avg_calls": sum(r["calls"] for r in finished) / len(finished) if finished else None,
        "total_tokens": sum(r["tokens"] for r in runs),
        "gate_fails": sum(r["gate_fails"] for r in runs),
        "outcomes": outcomes,
        "attempts": attempts,
        "first_review": {"approve": first_reviews.count("approve"),
                         "request_changes": first_reviews.count("request_changes")},
        "models": [{"model": k, "runs": v["runs"], "merged": v["merged"],
                    "median_secs": _median(v["secs"]),
                    "avg_tokens": v["tokens"] / v["runs"]} for k, v in models.items()],
        "failures": [{"id": r["id"], "spec": r["spec"], "msg": r["msg"]}
                     for r in runs if r["status"] in ("fail", "stopped")][-8:][::-1],
    }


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
