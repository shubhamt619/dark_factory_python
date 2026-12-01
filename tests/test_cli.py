from todo.cli import main


def test_cli_roundtrip(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "hello"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list"])
    assert "[x] 1. hello" in capsys.readouterr().out


def test_cli_done_missing(tmp_path):
    assert main(["--file", str(tmp_path / "t.json"), "done", "9"]) == 1


def test_cli_delete(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "delete", "1"]) == 0
    assert "Deleted #1" in capsys.readouterr().out


def test_cli_delete_missing(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "delete", "9"]) == 1
    assert "No item #9" in capsys.readouterr().out


def test_cli_delete_persists_and_no_id_reuse(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "delete", "2"]) == 0
    assert main(["--file", f, "add", "c"]) == 0
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "3. c" in out
    assert "2." not in out


def test_cli_list_pending_shows_only_undone(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list", "--pending"])
    out = capsys.readouterr().out
    assert "2. b" in out
    assert "1. a" not in out


def test_cli_list_done_shows_only_completed(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list", "--done"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "2. b" not in out


def test_cli_list_no_flags_unchanged(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "2. b" in out


def test_cli_list_pending_empty(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()
    main(["--file", f, "list", "--pending"])
    assert capsys.readouterr().out == ""


def test_cli_list_done_empty(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()
    main(["--file", f, "list", "--done"])
    assert capsys.readouterr().out == ""


def test_cli_priority_sets_flag_and_prints(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "priority", "1"]) == 0
    assert "Prioritized #1" in capsys.readouterr().out


def test_cli_priority_missing_id(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "priority", "9"]) == 1
    assert "No item #9" in capsys.readouterr().out


def test_cli_priority_persists(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "priority", "1"]) == 0
    todos = __import__("todo.core", fromlist=["TodoList"]).TodoList(f)
    assert todos.list()[0].get("priority") is True


def test_cli_list_priority_shows_only_prioritized(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "priority", "1"]) == 0
    main(["--file", f, "list", "--priority"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "2. b" not in out


def test_cli_undo_success(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    assert main(["--file", f, "undo", "1"]) == 0
    assert "Uncompleted #1" in capsys.readouterr().out


def test_cli_undo_missing_id(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "undo", "9"]) == 1
    assert "No item #9" in capsys.readouterr().out


def test_cli_undo_persists_and_preserves_priority(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    assert main(["--file", f, "priority", "1"]) == 0
    assert main(["--file", f, "undo", "1"]) == 0
    todos = __import__("todo.core", fromlist=["TodoList"]).TodoList(f)
    item = todos.list()[0]
    assert item["done"] is False
    assert item.get("priority") is True


def test_cli_undo_preserves_id(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    assert main(["--file", f, "undo", "1"]) == 0
    todos = __import__("todo.core", fromlist=["TodoList"]).TodoList(f)
    assert todos.list()[0]["id"] == 1


def test_cli_edit_success(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "old"]) == 0
    assert main(["--file", f, "edit", "1", "new"]) == 0
    assert "Edited #1" in capsys.readouterr().out


def test_cli_edit_missing_id(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "edit", "9", "new"]) == 1
    assert "No item #9" in capsys.readouterr().out


def test_cli_edit_preserves_id_and_done(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    assert main(["--file", f, "edit", "1", "b"]) == 0
    todos = __import__("todo.core", fromlist=["TodoList"]).TodoList(f)
    item = todos.list()[0]
    assert item["id"] == 1
    assert item["done"] is True
