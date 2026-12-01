import json

import pytest

from factory import config, events, report
from factory.ui import settings


@pytest.fixture
def runs_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "LOCK_FILE", tmp_path / "run.lock")
    d = tmp_path / "runs"
    d.mkdir()
    return d


def write_run(d, name, evs):
    (d / f"{name}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))


def run(ts, model="m", attempts=1, verdicts=("approve",), merged=True, status="ok", gate_fails=0):
    evs = [{"ts": ts, "type": "run_start", "pid": 1}, {"ts": ts, "type": "model", "model": model},
           {"ts": ts, "type": "stage", "node": "spec", "status": "ok", "number": 1, "title": "X"}]
    evs += [{"ts": ts, "type": "stage", "node": "implement", "status": "running"}] * attempts
    evs += [{"ts": ts, "type": "stage", "node": "checks", "status": "fail"}] * gate_fails
    evs += [{"ts": ts, "type": "stage", "node": "review", "status": "ok", "verdict": v} for v in verdicts]
    evs.append({"ts": ts, "type": "budget", "calls": 2, "tokens": 1000})
    if merged:
        evs.append({"ts": ts, "type": "stage", "node": "merge", "status": "ok"})
    evs.append({"ts": ts + 100, "type": "run_end", "status": status, "msg": "boom" if status == "fail" else ""})
    return evs


def test_insights_aggregates(runs_dir):
    write_run(runs_dir, "20260101-000001", run(1))
    write_run(runs_dir, "20260101-000002", run(2, attempts=2, verdicts=("request_changes", "approve")))
    write_run(runs_dir, "20260101-000003", run(3, merged=False, status="fail", gate_fails=3, attempts=3,
                                               verdicts=()))
    write_run(runs_dir, "20260101-000004", [{"ts": 4, "type": "run_start", "pid": 999999999}])
    d = report.insights(report.collect(runs_dir=runs_dir))
    assert (d["runs"], d["finished"], d["merged"]) == (4, 3, 2)
    assert d["merge_rate"] == pytest.approx(2 / 3)
    assert d["first_try"] == 1
    assert d["attempts"] == {"1": 1, "2": 1, "3+": 1}
    assert d["first_review"] == {"approve": 1, "request_changes": 1}
    assert d["gate_fails"] == 3
    assert d["outcomes"]["interrupted"] == 1  # no live process owns the last run
    assert d["failures"][0]["msg"] == "boom"
    assert d["models"][0]["model"] == "m" and d["models"][0]["runs"] == 3


@pytest.fixture
def cfg_files(tmp_path, monkeypatch):
    shared = tmp_path / "config.toml"
    shared.write_text("max_attempts = 3\n")
    local = tmp_path / ".factory" / "config.local.toml"
    monkeypatch.setattr(config, "CONFIG_FILE", shared)
    monkeypatch.setattr(config, "LOCAL_CONFIG_FILE", local)
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    for env in config.ENV_MAP:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda *a, **k: None)
    return local


def test_settings_save_overrides_and_reset(cfg_files):
    served = ["a", "b"]
    out = settings.save({"max_attempts": 5, "reviewer_model": "b", "auto_merge": False}, served)
    fields = {f["name"]: f for f in out["fields"]}
    assert fields["max_attempts"]["value"] == 5 and fields["max_attempts"]["source"] == "dashboard"
    assert config.load_config().reviewer_model == "b"
    assert "auto_merge = false" in cfg_files.read_text()
    settings.save({"max_attempts": None}, served)
    assert config.load_config().max_attempts == 3  # back to config.toml
    settings.save({"reviewer_model": None, "auto_merge": None}, served)
    assert not cfg_files.exists()


def test_env_var_wins_and_is_reported(cfg_files, monkeypatch):
    monkeypatch.setenv("FACTORY_MAX_ATTEMPTS", "7")
    settings.save({"max_attempts": 5}, [])
    f = {x["name"]: x for x in settings.get_settings([])["fields"]}["max_attempts"]
    assert f["value"] == 7 and f["env"] == "FACTORY_MAX_ATTEMPTS"


@pytest.mark.parametrize("changes", [{"nope": 1}, {"max_attempts": 0}, {"max_attempts": "3"},
                                     {"auto_merge": "yes"}, {"model": "not-served"}])
def test_settings_validation(cfg_files, changes):
    with pytest.raises(ValueError):
        settings.save(changes, ["a"])
