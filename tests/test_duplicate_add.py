import pytest

from todo.cli import main
from todo.core import TodoList


def test_add_duplicate_raises_value_error(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("buy milk")
    with pytest.raises(ValueError, match=r"Duplicate item \(ID: 1\)"):
        todos.add("buy milk")


def test_add_duplicate_different_text_succeeds(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("buy milk")
    item = todos.add("buy bread")
    assert item["text"] == "buy bread"


def test_cli_add_duplicate_prints_error_and_exits_1(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "buy milk"]) == 0
    assert main(["--file", f, "add", "buy milk"]) == 1
    out = capsys.readouterr().out
    assert "Error: Duplicate item" in out


def test_cli_add_duplicate_preserves_original_item(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "buy milk"]) == 0
    assert main(["--file", f, "add", "buy milk"]) == 1
    todos = TodoList(f)
    assert len(todos.list()) == 1
    assert todos.list()[0]["text"] == "buy milk"


def test_cli_add_duplicate_allows_different_text(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "buy milk"]) == 0
    assert main(["--file", f, "add", "buy bread"]) == 0
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "1. buy milk" in out
    assert "2. buy bread" in out
