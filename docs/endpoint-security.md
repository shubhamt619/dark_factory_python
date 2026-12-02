# Endpoint security guardrails (read before adding automation)

Managed-endpoint security (behavioral AI/EDR) can block developer tools on a managed machine. No
single action is the problem. The *combination* looks like an infostealer:
automated screenshots, process and system scanning, reads of credential folders (Keychain, SSH
keys), AppleScript/shell UI automation, and HTTPS uploads. Exclusions are not available for those behaviours, so we avoid them instead.

## Never do this (agents and humans)
- No screenshots or screen capture of the real desktop or a real Terminal window
  (`screencapture`, `pyautogui`, `ImageGrab`, `mss`, headless browsers pointed at the desktop).
- No UI automation: `osascript`, AppleScript, `tell application`, System Events, hiding, moving
  or driving Terminal.app or any other app.
- No reading credential stores or key material: Keychain (`security find-*`), `~/.ssh`,
  `~/.aws`, `~/.config/gh`, browser profiles, other apps' settings files (for example
  `~/.omlx/settings.json`). Use the environment variables the user already set in `.env`.
- No scanning of the machine: `ps`/`pgrep`/`lsof`/`system_profiler` sweeps, listing other
  processes, or compiling hardware/config reports. Checking the factory's own run-lock PID is fine.
- No uploading files anywhere except the PR's own evidence images, pushed with normal `git push`.
- Do not paste secrets (keys, tokens) into logs, PRs or chat. Do not send them to a model.

## Do this instead
- Evidence images are drawn from captured command output: `pyte` lays the text out, Pillow
  draws it (`factory/verify.py`). Nothing is launched and no screen is captured.
- Scenarios run with a minimal environment (`verify.scenario_env`): no tokens, `HOME` is a temp
  folder. The checks (ruff, pytest) run with `agents.without_secrets`: no secret-looking variables,
  but still as the current user, so they are not sandboxed.
- Run `git`/`gh` normally. If one of them is flagged, ask IT; do not work around the tool.
- Ask the user before running anything that drives the desktop, even once, even "just a test".

## Enforcement
`tests/test_guardrails.py` fails when banned automation appears in `factory/` or `todo/`.
If a line there is a real false positive, change the code rather than weakening the test.
`CLAUDE.md` points agents at this file.
