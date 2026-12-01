import json
from pathlib import Path

from todo.cli import main
from todo.core import TodoList


def _seed(path, items):
    Path(path).write_text(json.dumps({"items": items, "next_id": len(items) + 1}))


def test_search_prints_matching_items(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    _seed(f, [
        {"id": 1, "text": "Buy milk", "done": False},
        {"id": 2, "text": "Write code", "done": True},
        {"id": 3, "text": "Buy bread", "done": False},
    ])
    assert main(["--file", f, "search", "milk"]) == 0
    out = capsys.readouterr().out
    assert "[ ] 1. Buy milk" in out
    assert "Write code" not in out
    assert "Buy bread" not in out


def test_search_no_match_prints_no_matches_and_exits_1(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    _seed(f, [{"id": 1, "text": "Buy milk", "done": False}])
    assert main(["--file", f, "search", "zebra"]) == 1
    assert capsys.readouterr().out == "No matches\n"


def test_search_is_case_insensitive(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    _seed(f, [{"id": 1, "text": "Buy milk", "done": False}])
    assert main(["--file", f, "search", "buy"]) == 0
    assert "[ ] 1. Buy milk" in capsys.readouterr().out


def test_search_is_substring(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    _seed(f, [{"id": 1, "text": "Buy milk", "done": False}])
    assert main(["--file", f, "search", "milk"]) == 0
    assert "[ ] 1. Buy milk" in capsys.readouterr().out


def test_search_does_not_modify_file(tmp_path, capsys):
    f = tmp_path / "t.json"
    _seed(f, [
        {"id": 1, "text": "Buy milk", "done": False},
        {"id": 2, "text": "Write code", "done": True},
    ])
    before = f.read_text()
    main(["--file", str(f), "search", "milk"])
    capsys.readouterr()
    assert f.read_text() == before


def test_search_shows_done_mark(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    _seed(f, [{"id": 1, "text": "Buy milk", "done": True}])
    assert main(["--file", f, "search", "milk"]) == 0
    assert "[x] 1. Buy milk" in capsys.readouterr().out


def test_core_search_returns_matching_items(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("Buy milk")
    todos.add("Write code")
    todos.add("buy bread")
    results = todos.search("buy")
    assert [i["id"] for i in results] == [1, 3]


def test_core_search_no_match_returns_empty(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("Buy milk")
    assert todos.search("zebra") == []
