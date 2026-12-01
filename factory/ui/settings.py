"""Settings the dashboard can change, stored in the gitignored .factory/config.local.toml.

Precedence (lowest to highest): defaults, factory/config.toml, config.local.toml, env vars.
The page shows where each effective value comes from, so an env var that overrides a saved
setting is never a surprise.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import fields

from factory import config as config_mod
from factory.config import ENV_MAP, Config

# (field, label, kind, help). kind: model | model_or_same | bool | int
FIELDS = [
    ("model", "Model", "model", "Used for every role unless a role sets its own."),
    ("spec_model", "Spec writer model", "model_or_same", "Drafts specs from a prompt."),
    ("implementer_model", "Implementer model", "model_or_same", "Writes the code and tests."),
    ("reviewer_model", "Reviewer model", "model_or_same",
     "A second opinion from another model. On 48 GB, oMLX swaps models at each switch."),
    ("thinking", "Thinking (all roles)", "bool", "Hidden reasoning before answering. Slower."),
    ("reviewer_thinking", "Reviewer thinking", "bool",
     "Reasons before answering. Finds the real cause of bugs; ~45s per review."),
    ("max_attempts", "Implementer attempts", "int", "Tries per run when the checks fail."),
    ("review_rounds", "Review rounds", "int", "Revisions after the reviewer requests changes."),
    ("max_calls", "Model calls per run", "int", "Budget cap. The run stops when it is reached."),
    ("max_tokens", "Tokens per run", "int", "Budget cap. The run stops when it is reached."),
    ("auto_merge", "Auto-merge", "bool", "Squash-merge when the reviewer approves and CI is green."),
    ("ci_timeout", "CI timeout (seconds)", "int", "How long to wait for CI before leaving the PR open."),
]
NAMES = {f[0] for f in FIELDS}
ENV_FOR = {field: env for env, field in ENV_MAP.items()}
LIMITS = {"max_attempts": (1, 10), "review_rounds": (0, 5), "max_calls": (1, 200),
          "max_tokens": (1000, 5_000_000), "ci_timeout": (30, 7200)}


def _read(path) -> dict:
    try:
        return tomllib.loads(path.read_text()) if path.exists() else {}
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def get_settings(served_models: list[str]) -> dict:
    defaults = Config()
    shared = _read(config_mod.CONFIG_FILE)
    local = _read(config_mod.LOCAL_CONFIG_FILE)
    effective = config_mod.load_config()
    out = []
    for name, label, kind, help_ in FIELDS:
        env = ENV_FOR.get(name)
        if env and env in os.environ:
            source = f"env {env}"
        elif name in local:
            source = "dashboard"
        elif name in shared:
            source = "config.toml"
        else:
            source = "default"
        out.append({"name": name, "label": label, "kind": kind, "help": help_,
                    "value": getattr(effective, name), "source": source,
                    "saved": local.get(name), "shared": shared.get(name, getattr(defaults, name)),
                    "env": env if env and env in os.environ else None,
                    "min": LIMITS.get(name, (None, None))[0],
                    "max": LIMITS.get(name, (None, None))[1]})
    return {"fields": out, "models": served_models,
            "file": str(config_mod.LOCAL_CONFIG_FILE.relative_to(config_mod.REPO_ROOT))}


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def validate(changes: dict, served_models: list[str]) -> dict:
    """Return clean {field: value}; a value of None removes the dashboard override."""
    kinds = {f[0]: f[2] for f in FIELDS}
    clean = {}
    for name, value in changes.items():
        if name not in NAMES:
            raise ValueError(f"unknown setting {name!r}")
        if value is None:
            clean[name] = None
            continue
        kind = kinds[name]
        if kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{name} must be true or false")
        elif kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be a whole number")
            lo, hi = LIMITS[name]
            if not lo <= value <= hi:
                raise ValueError(f"{name} must be between {lo} and {hi}")
        else:
            value = str(value)
            allowed = set(served_models) | ({"auto"} if kind == "model" else {""})
            if value not in allowed:
                raise ValueError(f"{name}: {value!r} is not served by the model server")
        clean[name] = value
    return clean


def save(changes: dict, served_models: list[str]) -> dict:
    clean = validate(changes, served_models)
    current = _read(config_mod.LOCAL_CONFIG_FILE)
    for name, value in clean.items():
        if value is None:
            current.pop(name, None)
        else:
            current[name] = value
    order = [f.name for f in fields(Config) if f.name in current]
    path = config_mod.LOCAL_CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if order:
        body = "# Written by the factory dashboard (Settings). Overrides factory/config.toml.\n"
        body += "".join(f"{k} = {_toml_value(current[k])}\n" for k in order)
        path.write_text(body)
    else:
        path.unlink(missing_ok=True)
    return get_settings(served_models)
