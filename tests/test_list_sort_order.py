"""Tests for default list sort order (spec 0011)."""
from todo.cli import main


def test_list_no_flags_sorted_by_id_ascending(tmp_path, capsys):
    """`todo list` (no flags) prints items sorted by id in ascending order."""
    f = str(tmp_path / "t.json")
    # Add items in reverse id order (by deleting and re-adding, or just adding normally)
    # Normal add creates ascending ids: 1, 2, 3
    assert main(["--file", f, "add", "third"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "first"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "second"]) == 0
    capsys.readouterr()  # clear add output
    
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    
    # Verify order: 1, 2, 3
    lines = [line for line in out.strip().split('\n') if line]
    assert len(lines) == 3
    assert "1. third" in lines[0]
    assert "2. first" in lines[1]
    assert "3. second" in lines[2]


def test_list_sort_order_stable(tmp_path, capsys):
    """The sort order is stable: items with the same id (impossible, but conceptually) would preserve insertion order."""
    f = str(tmp_path / "t.json")
    # Add multiple items
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "b"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "c"]) == 0
    capsys.readouterr()  # clear add output
    
    # List multiple times to ensure consistent ordering
    for _ in range(3):
        main(["--file", f, "list"])
        out = capsys.readouterr().out
        lines = [line for line in out.strip().split('\n') if line]
        assert len(lines) == 3
        # Always in id order
        assert "1. a" in lines[0]
        assert "2. b" in lines[1]
        assert "3. c" in lines[2]


def test_list_no_flags_unchanged_still_passes(tmp_path, capsys):
    """Existing tests for `list` without flags continue to pass without modification."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "b"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()  # clear done output
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    # The existing test checks that both items are present
    assert "1. a" in out
    assert "2. b" in out
    # With sorting by id, 1 comes before 2, so this should still pass


def test_list_empty_sorted(tmp_path, capsys):
    """List on empty todo list returns nothing."""
    f = str(tmp_path / "t.json")
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert out == ""


def test_list_with_filters_still_sorted_by_id(tmp_path, capsys):
    """Even with filters, items should be sorted by id."""
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "c"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "add", "b"]) == 0
    capsys.readouterr()  # clear add output
    assert main(["--file", f, "done", "2"]) == 0  # complete item 2
    capsys.readouterr()  # clear done output
    
    # List with --done filter
    main(["--file", f, "list", "--done"])
    out = capsys.readouterr().out
    assert "2. a" in out
    
    # List with --pending filter
    main(["--file", f, "list", "--pending"])
    out = capsys.readouterr().out
    lines = [line for line in out.strip().split('\n') if line]
    assert len(lines) == 2
    assert "1. c" in lines[0]
    assert "3. b" in lines[1]
