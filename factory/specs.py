"""Read, pick and update specs in specs/NNNN-title.md."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from factory.config import REPO_ROOT

SPECS_DIR = REPO_ROOT / "specs"
SPEC_RE = re.compile(r"^(\d{4})-([a-z0-9-]+)\.md$")
STATUS_RE = re.compile(r"^Status:[ \t]*(\S+)[ \t]*$", re.MULTILINE)


@dataclass
class Spec:
    path: Path
    number: int
    slug: str
    text: str

    @property
    def status(self) -> str | None:
        m = STATUS_RE.search(self.text)
        return m.group(1).lower() if m else None

    @property
    def branch(self) -> str:
        return f"factory/{self.number:04d}-{self.slug}"

    @property
    def title(self) -> str:
        first = self.text.splitlines()[0] if self.text else ""
        return first.lstrip("# ").strip() or self.slug

    def mark_done(self):
        self.text = STATUS_RE.sub("Status: done", self.text, count=1)
        self.path.write_text(self.text)


def all_specs() -> list[Spec]:
    specs = []
    for p in sorted(SPECS_DIR.glob("*.md")):
        m = SPEC_RE.match(p.name)
        if m:
            specs.append(Spec(p, int(m.group(1)), m.group(2), p.read_text()))
    return sorted(specs, key=lambda s: s.number)


def get(name: str) -> Spec | None:
    return next((s for s in all_specs() if s.path.name == name), None)


def next_todo() -> Spec | None:
    return next((s for s in all_specs() if s.status == "todo"), None)


def next_number(taken: tuple[int, ...] | list[int] = ()) -> int:
    """Next free spec number, skipping numbers already claimed elsewhere (open PR branches)."""
    return max([s.number for s in all_specs()] + list(taken), default=0) + 1


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug[:40].strip("-") or "change"
