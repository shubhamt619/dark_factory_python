"""Factory configuration:
defaults < factory/config.toml < .factory/config.local.toml < environment variables.

config.local.toml is gitignored (it lives in .factory/) and is what the dashboard's Settings
page writes, so changing a setting never dirties the working tree.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = REPO_ROOT / "factory" / "config.toml"
LOCAL_CONFIG_FILE = REPO_ROOT / ".factory" / "config.local.toml"

# env var -> config field
ENV_MAP = {
    "FACTORY_BASE_URL": "base_url",
    "FACTORY_MODEL": "model",
    "FACTORY_SPEC_MODEL": "spec_model",
    "FACTORY_IMPLEMENTER_MODEL": "implementer_model",
    "FACTORY_REVIEWER_MODEL": "reviewer_model",
    "FACTORY_REVIEWER_THINKING": "reviewer_thinking",
    "FACTORY_API_KEY_ENV": "api_key_env",
    "FACTORY_MAX_CALLS": "max_calls",
    "FACTORY_MAX_TOKENS": "max_tokens",
    "FACTORY_MAX_ATTEMPTS": "max_attempts",
    "FACTORY_REVIEW_ROUNDS": "review_rounds",
    "FACTORY_BASE_BRANCH": "base_branch",
    "FACTORY_STREAM": "stream",
    "FACTORY_THINKING": "thinking",
    "FACTORY_AUTO_MERGE": "auto_merge",
}


@dataclass
class Config:
    # OpenAI-compatible endpoint. Default is a local oMLX server.
    base_url: str = "http://localhost:8000/v1"
    # "auto" = use the first model listed by GET /v1/models.
    model: str = "auto"
    # Per-role models. Empty = use `model`. Giving the reviewer a different model than the
    # implementer gives you an independent second opinion.
    spec_model: str = ""
    implementer_model: str = ""
    reviewer_model: str = ""
    # Let the reviewer think before answering even when `thinking` is off.
    reviewer_thinking: bool = False
    # Name of the env var holding the API key (key itself never goes in config).
    api_key_env: str = "OMLX_API_KEY"
    temperature: float = 0.2
    request_timeout: int = 600
    max_output_tokens: int = 16384
    # Stream replies and show live progress.
    stream: bool = True
    # False sends chat_template_kwargs.enable_thinking=false (Qwen3-style models on
    # oMLX/vLLM). Set true for providers that reject that field.
    thinking: bool = False
    # Per-run budget.
    max_calls: int = 12
    max_tokens: int = 200_000
    # Implementer retries when tests fail.
    max_attempts: int = 3
    # Times the implementer may revise after the reviewer requests changes.
    review_rounds: int = 1
    base_branch: str = "main"
    # Squash-merge the PR when the reviewer approves and CI is green.
    auto_merge: bool = True
    # Seconds to wait for CI checks to finish before giving up (PR stays open).
    ci_timeout: int = 600
    # Quality gate, run in order; mirrors CI (.github/workflows/ci.yml).
    # `ruff check --fix` auto-fixes what it can and fails only on what remains.
    checks: tuple = ("python -m ruff check --fix todo tests", "python -m pytest -q")
    # Files the implementer may write (path prefixes).
    writable_paths: tuple = ("todo/", "tests/")
    kill_file: str = ".factory-paused"
    # The dashboard checks GitHub for new issues this often (seconds, 0 = off). Anonymous
    # requests are limited to 60 an hour, so keep it at 60 or more.
    issue_poll: int = 120
    # Whose issues the factory reads. Empty = only the repository owner's.
    issue_authors: tuple = ()
    # Post a comment on the issue at each step (picked up, started, pull request open, ...).
    issue_comments: bool = True

    @property
    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) or None


def load_dotenv(path: Path = REPO_ROOT / ".env"):
    """Load KEY=value lines from the repo's .env (gitignored); real env vars win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, val = line.removeprefix("export ").split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip("'\""))


def load_config() -> Config:
    load_dotenv()
    cfg = Config()
    for path in (CONFIG_FILE, LOCAL_CONFIG_FILE):
        if not path.exists():
            continue
        data = tomllib.loads(path.read_text())
        for f in fields(cfg):
            if f.name in data:
                val = data[f.name]
                setattr(cfg, f.name, tuple(val) if isinstance(val, list) else val)
    for env, name in ENV_MAP.items():
        if env in os.environ:
            current = getattr(cfg, name)
            raw = os.environ[env]
            if isinstance(current, bool):
                setattr(cfg, name, raw.lower() in ("1", "true", "yes"))
            elif isinstance(current, int):
                setattr(cfg, name, int(raw))
            else:
                setattr(cfg, name, raw)
    return cfg


def paused(cfg: Config) -> bool:
    """Kill switch: a .factory-paused file in the repo root, or FACTORY_PAUSED=1."""
    if os.environ.get("FACTORY_PAUSED", "").lower() in ("1", "true", "yes"):
        return True
    return (REPO_ROOT / cfg.kill_file).exists()
