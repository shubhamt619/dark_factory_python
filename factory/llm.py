"""Minimal OpenAI-compatible chat client (stdlib only) with a per-run budget."""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request

from factory import events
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
        self.role_models = {"spec": cfg.spec_model, "implementer": cfg.implementer_model,
                            "reviewer": cfg.reviewer_model}
        self.truncated = False   # the last reply hit max_output_tokens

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
        """Check the server is up and pick the model ('auto' = first listed). Role models
        that are set must be served too. Returns the default model."""
        models = self.list_models()
        if not models:
            raise RuntimeError("server returned no models")
        if self.model == "auto":
            self.model = models[0]
        elif self.model not in models:
            raise RuntimeError(f"model {self.model!r} not served; available: {models}")
        for role, name in self.role_models.items():
            if name and name not in models:
                raise RuntimeError(f"{role} model {name!r} not served; available: {models}")
        return self.model

    def model_for(self, role: str | None) -> str:
        return self.role_models.get(role or "") or self.model

    def chat(self, system: str, user: str, label: str = "llm",
             temperature: float | None = None, honor_pause: bool = True,
             role: str | None = None) -> str:
        if honor_pause and paused(self.cfg):
            raise FactoryStop("kill switch is on")
        self.budget.check()
        body = {
            "model": self.model_for(role),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "max_tokens": self.cfg.max_output_tokens,
        }
        thinking = self.cfg.thinking or (role == "reviewer" and self.cfg.reviewer_thinking)
        if not thinking:
            # Qwen3-style templates (oMLX, vLLM, mlx-lm): skip the hidden reasoning phase.
            body["chat_template_kwargs"] = {"enable_thinking": False}
        self.truncated = False
        if self.cfg.stream:
            text, usage = self._stream(body, label)
        else:
            resp = self._request("POST", "/chat/completions", body)
            text = resp["choices"][0]["message"].get("content") or ""
            self.truncated = resp["choices"][0].get("finish_reason") == "length"
            usage = resp.get("usage") or {}
        tokens = usage.get("total_tokens") or (len(system) + len(user) + len(text)) // 4
        self.budget.record(tokens)
        events.emit("budget", calls=self.budget.calls, tokens=self.budget.tokens,
                    max_calls=self.budget.max_calls, max_tokens=self.budget.max_tokens)
        # Reasoning models may inline their chain of thought.
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    def _stream(self, body: dict, label: str) -> tuple[str, dict]:
        """Stream the reply over SSE, printing a live progress line to stderr."""
        body = {**body, "stream": True, "stream_options": {"include_usage": True}}
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=json.dumps(body).encode(),
            headers=headers, method="POST",
        )
        parts: list[str] = []
        usage: dict = {}
        chars = thinking_chars = 0  # servers batch several tokens per chunk; estimate from text
        start = last = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.request_timeout) as resp:
                for raw in resp:
                    line = raw.decode(errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    usage = event.get("usage") or usage
                    for choice in event.get("choices") or []:
                        self.truncated |= choice.get("finish_reason") == "length"
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            parts.append(delta["content"])
                            chars += len(delta["content"])
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        if reasoning:
                            thinking_chars += len(reasoning)
                    now = time.monotonic()
                    if now - last >= 1:
                        last = now
                        self._progress(label, chars // 4, thinking_chars // 4, now - start)
                        events.llm_progress(label, (chars + thinking_chars) // 4, now - start,
                                            thinking=thinking_chars // 4)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            raise RuntimeError(f"POST /chat/completions -> HTTP {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"cannot reach {self.base_url}: {e.reason}") from None
        except TimeoutError:
            raise RuntimeError(f"no data from model for {self.cfg.request_timeout}s") from None
        secs = time.monotonic() - start
        self._progress(label, chars // 4, thinking_chars // 4, secs)
        sys.stderr.write("\n")
        events.llm_progress(label, (chars + thinking_chars) // 4, secs, done=True,
                            thinking=thinking_chars // 4)
        return "".join(parts), usage

    @staticmethod
    def _progress(label: str, tokens: int, thinking: int, secs: float):
        rate = (tokens + thinking) / secs if secs else 0
        extra = f", ~{thinking} thinking" if thinking else ""
        sys.stderr.write(f"\r    {label}: ~{tokens} tokens{extra}, {secs:.0f}s ({rate:.1f} tok/s)  ")
        sys.stderr.flush()
