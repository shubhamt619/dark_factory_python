from factory import events, report


def test_report_counts_outcomes(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "STATE_DIR", tmp_path)
    monkeypatch.setattr(events, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(events, "LOCK_FILE", tmp_path / "run.lock")

    events.start_run()
    events.stage("spec", "ok", number=3, title="Search")
    events.stage("implement", "running")
    events.stage("implement", "running")
    events.stage("review", "warn", verdict="request_changes")
    events.stage("review", "ok", verdict="approve")
    events.stage("pr", "ok", url="https://github.com/o/r/pull/1")
    events.stage("merge", "ok")
    events.emit("budget", calls=4, tokens=1000, max_calls=12, max_tokens=9)
    first = events._path
    events.end_run("ok", "Review: approve")
    first.rename(first.with_name("20000101-000000.jsonl"))  # run ids are per second
    events._path = None

    events.start_run()
    events.stage("spec", "ok", number=4, title="Stats")
    events.end_run("fail", "Checks still failing")
    events._path = None

    runs = report.collect()
    assert [r["outcome"] for r in runs] == ["merged", "failed"]
    assert runs[0]["attempts"] == 2 and runs[0]["verdicts"] == ["request_changes", "approve"]
    text = report.render(runs)
    assert "1 failed, 1 merged" in text and "total tokens: 1000" in text
    assert report.render([]) == "No runs yet."
