"""Minimal OpenAI-compatible chat client (stdlib only) with a per-run budget."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from factory.config import Config, paused


class FactoryStop(Exception):
    """Raised to stop the run cleanly (kill switch or budget exhausted)."""


class Budget:
    def __init__(self, max_calls: int, max_tokens: int):
        self.max_calls = max_calls
        self.max_tokens = max_tokens
        self.calls = 0
        self.tokens = 0

    def check(self):
        if self.calls >= self.max_calls:
            raise FactoryStop(f"call budget exhausted ({self.calls}/{self.max_calls})")
        if self.tokens >= self.max_tokens:
            raise FactoryStop(f"token budget exhausted ({self.tokens}/{self.max_tokens})")

    def record(self, tokens: int):
        self.calls += 1
        self.tokens += tokens

    def __str__(self):
        return f"{self.calls}/{self.max_calls} calls, {self.tokens}/{self.max_tokens} tokens"


class LLM:
    def __init__(self, cfg: Config, budget: Budget):
        self.cfg = cfg
        self.budget = budget
        self.base_url = cfg.base_url.rstrip("/")
        self.model = cfg.model

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.request_timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            hint = ""
            if e.code == 401:
                hint = f" (set the API key in ${self.cfg.api_key_env})"
            raise RuntimeError(f"{method} {path} -> HTTP {e.code}{hint}: {detail}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"cannot reach {self.base_url}: {e.reason}") from None

    def list_models(self) -> list[str]:
        return [m["id"] for m in self._request("GET", "/models").get("data", [])]

    def resolve_model(self) -> str:
        """Check the server is up and pick the model ('auto' = first listed)."""
        models = self.list_models()
        if not models:
            raise RuntimeError("server returned no models")
        if self.model == "auto":
            self.model = models[0]
        elif self.model not in models:
            raise RuntimeError(f"model {self.model!r} not served; available: {models}")
        return self.model

    def chat(self, system: str, user: str) -> str:
        if paused(self.cfg):
            raise FactoryStop("kill switch is on")
        self.budget.check()
        resp = self._request(
            "POST",
            "/chat/completions",
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": self.cfg.temperature,
                "max_tokens": self.cfg.max_output_tokens,
            },
        )
        text = resp["choices"][0]["message"].get("content") or ""
        usage = resp.get("usage") or {}
        tokens = usage.get("total_tokens") or (len(system) + len(user) + len(text)) // 4
        self.budget.record(tokens)
        # Reasoning models may inline their chain of thought.
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
