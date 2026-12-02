"""Tests for spec 0013: no ANSI color codes in CLI output."""
from todo.cli import main


def test_list_pending_items_have_no_ansi_codes(tmp_path, capsys):
    """`todo list` outputs plain text items like `[ ] 1. Buy milk` with no ANSI escape codes."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "[ ] 1. Buy milk" in out
    assert "\033[" not in out


def test_list_done_items_have_no_ansi_codes(tmp_path, capsys):
    """`todo list` outputs plain text items like `[x] 1. Buy milk` with no ANSI escape codes."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "[x] 1. Buy milk" in out
    assert "\033[" not in out


def test_list_priority_items_have_no_ansi_codes(tmp_path, capsys):
    """`todo list` outputs plain text items with no ANSI escape codes, even for priority items."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "priority", "1"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "[ ] 1. Urgent task" in out
    assert "\033[" not in out


def test_search_results_have_no_ansi_codes(tmp_path, capsys):
    """`todo search <query>` outputs plain text items with no ANSI escape codes."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "priority", "1"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "search", "Urgent"])
    out = capsys.readouterr().out
    assert "[ ] 1. Urgent task" in out
    assert "\033[" not in out


def test_list_pending_flag_has_no_ansi_codes(tmp_path, capsys):
    """`todo list --pending` outputs plain text items with no ANSI escape codes."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list", "--pending"])
    out = capsys.readouterr().out
    # No items should be shown (item 1 is done)
    assert out == ""
    assert "\033[" not in out


def test_list_done_flag_has_no_ansi_codes(tmp_path, capsys):
    """`todo list --done` outputs plain text items with no ANSI escape codes."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list", "--done"])
    out = capsys.readouterr().out
    assert "[x] 1. Buy milk" in out
    assert "\033[" not in out


def test_list_priority_flag_has_no_ansi_codes(tmp_path, capsys):
    """`todo list --priority` outputs plain text items with no ANSI escape codes."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "priority", "1"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "list", "--priority"])
    out = capsys.readouterr().out
    assert "[ ] 1. Urgent task" in out
    assert "\033[" not in out


def test_mixed_list_has_no_ansi_codes(tmp_path, capsys):
    """No ANSI codes in mixed list output."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "Normal task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    assert main(["--file", f, "priority", "2"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    lines = [line for line in out.strip().split('\n') if line]
    assert len(lines) == 3
    assert "[x] 1. Buy milk" in lines[0]
    assert "[ ] 2. Urgent task" in lines[1]
    assert "[ ] 3. Normal task" in lines[2]
    # Ensure no ANSI codes anywhere in the output
    assert "\033[" not in out


def test_plain_text_commands_remain_uncolored(tmp_path, capsys):
    """Plain text commands (add, done, delete, etc.) should not use colors."""
    f = str(tmp_path / "t.json")
    # Add command
    assert main(["--file", f, "add", "Test item"]) == 0
    out = capsys.readouterr().out
    assert "Added #1" in out
    assert "\033[" not in out

    # Done command
    assert main(["--file", f, "done", "1"]) == 0
    out = capsys.readouterr().out
    assert "Completed #1" in out
    assert "\033[" not in out

    # Priority command
    f2 = str(tmp_path / "t2.json")
    assert main(["--file", f2, "add", "Another item"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f2, "priority", "1"]) == 0
    out = capsys.readouterr().out
    assert "Prioritized #1" in out
    assert "\033[" not in out

    # Delete command
    f3 = str(tmp_path / "t3.json")
    assert main(["--file", f3, "add", "Delete me"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f3, "delete", "1"]) == 0
    out = capsys.readouterr().out
    assert "Deleted #1" in out
    assert "\033[" not in out
