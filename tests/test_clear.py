from todo.cli import main
from todo.core import TodoList


def test_clear_removes_all_items_and_persists(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "clear"]) == 0
    todos = TodoList(f)
    assert todos.list() == []


def test_clear_prints_count_and_exits_0(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "add", "c"]) == 0
    assert main(["--file", f, "clear"]) == 0
    out = capsys.readouterr().out
    assert "Cleared #3 items" in out


def test_clear_empty_list_prints_no_items_and_exits_0(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "clear"]) == 0
    out = capsys.readouterr().out
    assert "No items to clear" in out


def test_clear_persists_empty_list_to_file(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "clear"]) == 0
    # Reload and verify the file is valid and empty
    todos = TodoList(f)
    assert todos.list() == []
    # Ensure next_id is preserved/reset appropriately
    new_item = todos.add("new")
    assert new_item["id"] == 1
