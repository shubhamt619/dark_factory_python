import json

import pytest

from factory.config import Config
from factory.llm import LLM, Budget


def make_llm(monkeypatch, served=("coder", "judge"), **cfg_kw):
    cfg = Config(stream=False, **cfg_kw)
    llm = LLM(cfg, Budget(10, 10_000))
    sent = []

    def fake_request(method, path, body=None):
        if method == "GET":
            return {"data": [{"id": m} for m in served]}
        sent.append(body)
        return {"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 5}}

    monkeypatch.setattr(llm, "_request", fake_request)
    return llm, sent


def test_roles_default_to_the_main_model(monkeypatch):
    llm, sent = make_llm(monkeypatch, model="coder")
    llm.resolve_model()
    llm.chat("s", "u", role="reviewer")
    llm.chat("s", "u")
    assert [b["model"] for b in sent] == ["coder", "coder"]


def test_each_role_uses_its_own_model(monkeypatch):
    llm, sent = make_llm(monkeypatch, model="coder", reviewer_model="judge")
    llm.resolve_model()
    llm.chat("s", "u", role="implementer")
    llm.chat("s", "u", role="reviewer")
    assert [b["model"] for b in sent] == ["coder", "judge"]
    assert llm.model_for("reviewer") == "judge" and llm.model_for("spec") == "coder"


def test_a_role_model_that_is_not_served_fails_early(monkeypatch):
    llm, _ = make_llm(monkeypatch, model="coder", reviewer_model="missing")
    with pytest.raises(RuntimeError, match="reviewer model 'missing' not served"):
        llm.resolve_model()


def test_reviewer_thinking_only_applies_to_the_reviewer(monkeypatch):
    llm, sent = make_llm(monkeypatch, model="coder", reviewer_thinking=True)
    llm.chat("s", "u", role="implementer")
    llm.chat("s", "u", role="reviewer")
    assert sent[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "chat_template_kwargs" not in sent[1]
    json.dumps(sent)


def test_env_sets_role_models(monkeypatch):
    from factory import config
    monkeypatch.setattr(config, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("FACTORY_REVIEWER_MODEL", "judge")
    monkeypatch.setenv("FACTORY_REVIEWER_THINKING", "1")
    cfg = config.load_config()
    assert cfg.reviewer_model == "judge" and cfg.reviewer_thinking is True
