"""Tests for colored text output (spec 0012)."""
from todo.cli import main


def test_list_completed_items_in_green(tmp_path, capsys):
    """Completed items should be displayed in green."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    # Green ANSI code: \033[32m, reset: \033[0m
    assert "\033[32m[x] 1. Buy milk\033[0m" in out


def test_list_high_priority_items_in_red(tmp_path, capsys):
    """High-priority items should be displayed in red."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "priority", "1"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    # Red ANSI code: \033[31m, reset: \033[0m
    assert "\033[31m[ ] 1. Urgent task\033[0m" in out


def test_mixed_list_shows_correct_colors(tmp_path, capsys):
    """Mixed list should show correct colors for each item."""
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
    # Item 1: completed -> green
    assert "\033[32m[x] 1. Buy milk\033[0m" in lines[0]
    # Item 2: high-priority -> red
    assert "\033[31m[ ] 2. Urgent task\033[0m" in lines[1]
    # Item 3: normal -> no color
    assert "[ ] 3. Normal task" in lines[2]
    # Ensure no ANSI codes in the normal task line
    assert "\033[" not in lines[2]


def test_search_results_are_colored(tmp_path, capsys):
    """Search results should use the same coloring as list."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "priority", "1"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "search", "Urgent"])
    out = capsys.readouterr().out
    assert "\033[31m[ ] 1. Urgent task\033[0m" in out


def test_list_pending_flag_uses_colors(tmp_path, capsys):
    """List with --pending flag should use colors."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list", "--pending"])
    out = capsys.readouterr().out
    # No items should be shown (item 1 is done)
    assert out == ""


def test_list_done_flag_uses_colors(tmp_path, capsys):
    """List with --done flag should use colors."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Buy milk"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list", "--done"])
    out = capsys.readouterr().out
    assert "\033[32m[x] 1. Buy milk\033[0m" in out


def test_list_priority_flag_uses_colors(tmp_path, capsys):
    """List with --priority flag should use colors."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "Urgent task"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "priority", "1"]) == 0
    capsys.readouterr()  # clear priority output
    main(["--file", f, "list", "--priority"])
    out = capsys.readouterr().out
    assert "\033[31m[ ] 1. Urgent task\033[0m" in out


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
