"""Keep out the automation that endpoint security (SentinelOne) treats like an infostealer.
See docs/endpoint-security.md."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BANNED = re.compile(
    r"osascript|screencapture|tell application|system events|find-generic-password|"
    r"find-internet-password|\.ssh\b|id_rsa|id_ed25519|\.aws\b|system_profiler|pgrep|lsof|"
    r"pyautogui|ImageGrab|\bmss\b|--screenshot|--headless|\.omlx",
    re.IGNORECASE)


def test_no_desktop_automation_or_credential_access_in_code():
    hits = []
    for folder in ("factory", "todo"):
        for path in (ROOT / folder).rglob("*.py"):
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if BANNED.search(line):
                    hits.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not hits, "see docs/endpoint-security.md:\n" + "\n".join(hits)


def test_guardrail_doc_exists_and_is_linked_for_agents():
    assert (ROOT / "docs" / "endpoint-security.md").exists()
    assert "docs/endpoint-security.md" in (ROOT / "CLAUDE.md").read_text()
