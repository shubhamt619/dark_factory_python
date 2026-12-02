"""End-to-end verification: run a spec's scenarios against the real `todo` CLI.

Scenarios live in the spec, in a `## Scenarios` section:

    ## Scenarios

    ### Clear a list with items
    $ todo add milk
    > Added #1
    $ todo add eggs
    $ todo clear
    > Cleared #2 items
    $ todo list
    >! milk

    ### Clear an empty list
    $ todo clear
    > No items to clear

Each `$` line is a command. `todo` runs the app's real entry point (`python -m todo.cli`) as a
separate process, in a fresh temporary folder, so the scenario sees exactly what a user would.
Under a command:
  `> text`   the output (stdout + stderr) must contain this text
  `>! text`  the output must NOT contain this text
  `exit N`   the exit code must be N (default 0)
Commands in one scenario share the folder, so state carries over from step to step.

For evidence, each scenario's real output is drawn as a terminal-style PNG with Pillow. Nothing is
captured from the screen and no browser or Terminal is opened.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from factory.config import REPO_ROOT

SECTION_RE = re.compile(r"^## Scenarios[ \t]*$(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)


@dataclass
class Step:
    command: str
    expect: list[str] = field(default_factory=list)
    reject: list[str] = field(default_factory=list)
    exit: int = 0


@dataclass
class Scenario:
    name: str
    steps: list[Step] = field(default_factory=list)


@dataclass
class StepResult:
    command: str
    output: str
    exit: int
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass
class ScenarioResult:
    name: str
    steps: list[StepResult]
    screenshot: str | None = None

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.steps)


ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
ESCAPES = {r"\033": "\x1b", r"\x1b": "\x1b", r"\x1B": "\x1b", r"\e": "\x1b", r"\n": "\n",
           r"\t": "\t"}


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def decode(expected: str) -> str:
    """Specs write escape codes as text (`\\033[32m`); turn them into the real characters."""
    return re.sub(r"\\(033|x1[bB]|e|n|t)", lambda m: ESCAPES[m.group(0)], expected)


def matches(expected: str, output: str, plain: str) -> bool:
    """An expectation with escape codes must match the raw output exactly; one without them also
    matches the output with colors stripped, so `> [x] 1. milk` passes for colored output."""
    wanted = decode(expected)
    if "\x1b" in wanted:
        return wanted in output
    return wanted in output or wanted in plain


def parse(spec_text: str) -> list[Scenario]:
    m = SECTION_RE.search(spec_text)
    if not m:
        return []
    scenarios: list[Scenario] = []
    for raw in m.group(1).splitlines():
        line = raw.rstrip()
        if line.startswith("### "):
            scenarios.append(Scenario(line[4:].strip()))
        elif line.startswith("$ "):
            if not scenarios:
                scenarios.append(Scenario("Scenario"))
            scenarios[-1].steps.append(Step(line[2:].strip()))
        elif scenarios and scenarios[-1].steps:
            step = scenarios[-1].steps[-1]
            if line.startswith(">! "):
                step.reject.append(line[3:].strip())
            elif line.startswith("> "):
                step.expect.append(line[2:].strip())
            elif re.match(r"^exit\s+-?\d+$", line.strip()):
                step.exit = int(line.split()[1])
    return [s for s in scenarios if s.steps]


def _argv(command: str) -> list[str]:
    args = shlex.split(command)
    if not args or args[0] != "todo":
        raise ValueError(f"scenario commands must start with `todo`: {command!r}")
    return [sys.executable, "-m", "todo.cli", *args[1:]]


def run_scenario(scenario: Scenario, timeout: int = 20) -> ScenarioResult:
    results = []
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    with tempfile.TemporaryDirectory(prefix="factory-verify-") as tmp:
        for step in scenario.steps:
            try:
                proc = subprocess.run(_argv(step.command), cwd=tmp, env=env, capture_output=True,
                                      text=True, timeout=timeout, check=False)
                output, code = (proc.stdout + proc.stderr).rstrip("\n"), proc.returncode
            except ValueError as e:
                results.append(StepResult(step.command, "", -1, [str(e)]))
                continue
            except subprocess.TimeoutExpired:
                results.append(StepResult(step.command, "", -1, [f"timed out after {timeout}s"]))
                continue
            plain = strip_ansi(output)
            problems = [f"expected output to contain {e!r}" for e in step.expect
                        if not matches(e, output, plain)]
            problems += [f"expected output NOT to contain {r!r}" for r in step.reject
                         if matches(r, output, plain)]
            if code != step.exit:
                problems.append(f"expected exit code {step.exit}, got {code}")
            results.append(StepResult(step.command, output, code, problems))
    return ScenarioResult(scenario.name, results)


def run_all(spec_text: str) -> list[ScenarioResult]:
    return [run_scenario(s) for s in parse(spec_text)]


def feedback(results: list[ScenarioResult]) -> str:
    """Failing scenarios as text the implementer can act on."""
    lines = ["End-to-end scenarios failed (the real `todo` CLI, run in a fresh folder):"]
    for r in results:
        if r.ok:
            continue
        lines.append(f"\nScenario: {r.name}")
        for s in r.steps:
            lines.append(f"$ {s.command}   (exit {s.exit})")
            lines += [f"  | {ln}" for ln in s.output.splitlines()[:15]]
            lines += [f"  !! {p}" for p in s.problems]
    return "\n".join(lines)


def as_dicts(results: list[ScenarioResult]) -> list[dict]:
    return [{"name": r.name, "ok": r.ok, "screenshot": r.screenshot,
             "steps": [{"command": s.command, "output": s.output[-2000:], "exit": s.exit,
                        "problems": s.problems} for s in r.steps]} for r in results]


# --------------------------------------------------------------------------- screenshots

FONT_CANDIDATES = [
    "/System/Library/Fonts/Menlo.ttc", "/System/Library/Fonts/Monaco.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
]
COLORS = {"bg": "#0b0c0f", "win": "#111318", "bar": "#161920", "border": "#2c313b",
          "text": "#e7e9ee", "out": "#c3c8d1", "dim": "#5d6470", "prompt": "#5b8def",
          "bad": "#f0585c", "good": "#3cc47c", "dot": "#2c313b"}


def _font(size: int):
    from PIL import ImageFont

    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _wrap(text: str, width: int) -> list[str]:
    out = []
    for line in text.splitlines() or [""]:
        while len(line) > width:
            out.append(line[:width])
            line = line[width:]
        out.append(line)
    return out


def render_png(spec_title: str, result: ScenarioResult, out: Path) -> bool:
    """Draw the scenario as a terminal window (title bar, commands, output, exit codes, any
    failed expectations) straight to a PNG with Pillow. No browser involved."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return False
    k = 2                                    # draw at 2x for crisp text
    mono, title_font = _font(13 * k), _font(14 * k)
    cols, line_h, pad = 104, 20 * k, 18 * k
    rows: list[tuple[str, str, str]] = []    # (text, colour, right-aligned note)
    for s in result.steps:
        rows.append(("$ " + s.command, "cmd", f"exit {s.exit}"))
        rows += [(ln, "out", "") for ln in _wrap(strip_ansi(s.output), cols)] if s.output else []
        rows += [("✗ " + p, "bad", "") for p in s.problems]
        rows.append(("", "out", ""))
    rows = rows[:-1] if rows and rows[-1][0] == "" else rows
    width = 900 * k
    bar_h = 42 * k
    height = bar_h + pad + len(rows) * line_h + pad
    margin = 16 * k
    img = Image.new("RGB", (width + 2 * margin, height + 2 * margin), COLORS["bg"])
    d = ImageDraw.Draw(img)
    x0, y0 = margin, margin
    d.rounded_rectangle([x0, y0, x0 + width, y0 + height], radius=10 * k, fill=COLORS["win"],
                        outline=COLORS["border"], width=k)
    d.rounded_rectangle([x0 + k, y0 + k, x0 + width - k, y0 + bar_h], radius=9 * k, fill=COLORS["bar"])
    d.rectangle([x0 + k, y0 + bar_h - 10 * k, x0 + width - k, y0 + bar_h], fill=COLORS["bar"])
    d.line([x0, y0 + bar_h, x0 + width, y0 + bar_h], fill=COLORS["border"], width=k)
    for i in range(3):
        cx, cy = x0 + (18 + i * 17) * k, y0 + bar_h // 2
        d.ellipse([cx - 5 * k, cy - 5 * k, cx + 5 * k, cy + 5 * k], fill=COLORS["dot"])
    tx = x0 + 78 * k
    ty = y0 + (bar_h - 16 * k) // 2
    d.text((tx, ty), result.name, font=title_font, fill=COLORS["text"])
    bx = tx + d.textlength(result.name, font=title_font) + 12 * k
    badge = "PASS" if result.ok else "FAIL"
    colour = COLORS["good"] if result.ok else COLORS["bad"]
    bw = d.textlength(badge, font=mono) + 14 * k
    d.rounded_rectangle([bx, ty - 2 * k, bx + bw, ty + 18 * k], radius=9 * k, outline=colour, width=k)
    d.text((bx + 7 * k, ty), badge, font=mono, fill=colour)
    note = spec_title
    d.text((x0 + width - 16 * k - d.textlength(note, font=mono), ty), note, font=mono,
           fill=COLORS["dim"])
    y = y0 + bar_h + pad
    for text, kind, right in rows:
        x = x0 + pad
        if kind == "cmd":
            d.text((x, y), "$", font=mono, fill=COLORS["prompt"])
            d.text((x + d.textlength("$ ", font=mono), y), text[2:], font=mono, fill=COLORS["text"])
        else:
            d.text((x, y), text, font=mono, fill=COLORS["bad"] if kind == "bad" else COLORS["out"])
        if right:
            bad = right != "exit 0" and any(not s.ok for s in result.steps)
            d.text((x0 + width - pad - d.textlength(right, font=mono), y), right, font=mono,
                   fill=COLORS["bad"] if bad else COLORS["dim"])
        y += line_h
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, optimize=True)
    return out.exists() and out.stat().st_size > 0


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "scenario"


def capture_evidence(spec_title: str, results: list[ScenarioResult], folder: Path) -> list[Path]:
    """Screenshot each scenario's terminal transcript into `folder`. Returns the files written
    (empty when Pillow is not installed; verification itself does not need it)."""
    written = []
    for i, r in enumerate(results, 1):
        path = folder / f"{i:02d}-{slug(r.name)}.png"
        if render_png(spec_title, r, path):
            r.screenshot = path.name
            written.append(path)
    return written
