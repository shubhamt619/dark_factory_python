import json
from pathlib import Path

from todo.cli import main
from todo.core import TodoList


def _seed(path, items):
    Path(path).write_text(json.dumps({"items": items, "next_id": len(items) + 1}))


def test_edit_updates_text_and_prints(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "old text"]) == 0
    assert main(["--file", f, "edit", "1", "new text"]) == 0
    assert "Edited #1" in capsys.readouterr().out


def test_edit_unknown_id_prints_no_item_and_exits_1(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "edit", "99", "new text"]) == 1
    assert "No item #99" in capsys.readouterr().out


def test_edit_preserves_id_done_and_priority(tmp_path):
    f = str(tmp_path / "t.json")
    # Add item 1
    assert main(["--file", f, "add", "original"]) == 0
    # Mark it done
    assert main(["--file", f, "done", "1"]) == 0
    # Set priority
    assert main(["--file", f, "priority", "1"]) == 0
    # Edit the text
    assert main(["--file", f, "edit", "1", "edited text"]) == 0

    # Reload and verify
    todos = TodoList(f)
    item = todos.list()[0]
    assert item["id"] == 1
    assert item["done"] is True
    assert item.get("priority") is True
    assert item["text"] == "edited text"


def test_edit_persists_to_file(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "original"]) == 0
    assert main(["--file", f, "edit", "1", "new text"]) == 0

    # Reload from file and check
    todos = TodoList(f)
    assert todos.list()[0]["text"] == "new text"


def test_edit_does_not_change_other_items(tmp_path):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "first"]) == 0
    assert main(["--file", f, "add", "second"]) == 0
    assert main(["--file", f, "edit", "1", "edited first"]) == 0

    todos = TodoList(f)
    items = todos.list()
    assert len(items) == 2
    assert items[0]["text"] == "edited first"
    assert items[1]["text"] == "second"
