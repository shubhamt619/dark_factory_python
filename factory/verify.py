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

Each scenario can be rendered as a terminal screenshot (headless Chrome) for evidence.
"""
from __future__ import annotations

import html
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from factory.config import REPO_ROOT

SECTION_RE = re.compile(r"^## Scenarios[ \t]*$(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/opt/pw-browsers/chromium",
    "google-chrome", "chromium", "chromium-browser", "chrome",
]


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

def find_browser() -> str | None:
    configured = os.environ.get("FACTORY_BROWSER")
    for candidate in ([configured] if configured else []) + CHROME_CANDIDATES:
        path = candidate if os.path.isabs(candidate) else shutil.which(candidate)
        if path and os.path.exists(path):
            return path
    return None


def transcript_html(spec_title: str, result: ScenarioResult) -> str:
    rows = []
    for s in result.steps:
        cls = "ok" if s.ok else "bad"
        rows.append(f'<div class="cmd"><span class="ps">$</span> {html.escape(s.command)}'
                    f'<span class="code {cls}">exit {s.exit}</span></div>')
        if s.output:
            rows.append(f'<pre class="out">{html.escape(s.output)}</pre>')
        rows += [f'<div class="problem">✗ {html.escape(p)}</div>' for p in s.problems]
    badge = '<span class="badge pass">PASS</span>' if result.ok else '<span class="badge fail">FAIL</span>'
    return f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;background:#0b0c0f;font:14px/1.5 -apple-system,"Segoe UI",sans-serif;color:#e7e9ee}}
.win{{margin:20px;border:1px solid #2c313b;border-radius:10px;overflow:hidden;background:#111318}}
.bar{{display:flex;align-items:center;gap:10px;padding:10px 14px;border-bottom:1px solid #20242c;background:#161920}}
.dots i{{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:6px;background:#2c313b}}
.title{{font-weight:600}} .sub{{color:#9198a4;font-size:12px;margin-left:auto}}
.body{{padding:14px 18px 18px;font:13px/1.55 ui-monospace,"SF Mono",Menlo,monospace}}
.cmd{{color:#e7e9ee;margin-top:8px}} .ps{{color:#5b8def}}
.code{{float:right;font-size:11px;color:#5d6470}} .code.bad{{color:#f0585c}}
pre.out{{margin:2px 0 0;color:#c3c8d1;white-space:pre-wrap}}
.problem{{color:#f0585c;margin-top:2px}}
.badge{{font:600 11px -apple-system,sans-serif;padding:2px 8px;border-radius:10px}}
.pass{{color:#3cc47c;background:rgba(60,196,124,.14)}} .fail{{color:#f0585c;background:rgba(240,88,92,.14)}}
</style><div class="win"><div class="bar"><span class="dots"><i></i><i></i><i></i></span>
<span class="title">{html.escape(result.name)}</span>{badge}<span class="sub">{html.escape(spec_title)}</span></div>
<div class="body">{"".join(rows)}</div></div>"""


def screenshot(spec_title: str, result: ScenarioResult, out: Path, browser: str) -> bool:
    lines = sum(1 + len(s.output.splitlines()) + len(s.problems) for s in result.steps)
    height = min(2600, 150 + lines * 24)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="factory-shot-") as tmp:
        page = Path(tmp) / "scenario.html"
        page.write_text(transcript_html(spec_title, result))
        cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
               "--no-default-browser-check", f"--user-data-dir={tmp}/profile",
               "--force-device-scale-factor=2", f"--window-size=900,{height}",
               f"--screenshot={out}", page.as_uri()]
        if sys.platform.startswith("linux"):
            cmd.insert(1, "--no-sandbox")
        try:
            subprocess.run(cmd, capture_output=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
    return out.exists() and out.stat().st_size > 0


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "scenario"


def capture_evidence(spec_title: str, results: list[ScenarioResult], folder: Path) -> list[Path]:
    """Screenshot each scenario into `folder`. Returns the files written (empty without a
    browser; verification itself does not need one)."""
    browser = find_browser()
    if not browser:
        return []
    written = []
    for i, r in enumerate(results, 1):
        path = folder / f"{i:02d}-{slug(r.name)}.png"
        if screenshot(spec_title, r, path, browser):
            r.screenshot = path.name
            written.append(path)
    return written
