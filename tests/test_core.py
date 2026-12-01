import json

import pytest

from todo.core import TodoList


def test_add_and_list(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("buy milk")
    assert todos.list()[0]["text"] == "buy milk"


def test_complete(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    assert todos.complete(1)["done"] is True


def test_complete_missing_raises(tmp_path):
    with pytest.raises(KeyError):
        TodoList(tmp_path / "t.json").complete(5)


def test_persistence(tmp_path):
    path = tmp_path / "t.json"
    TodoList(path).add("persist me")
    assert TodoList(path).list()[0]["text"] == "persist me"


def test_delete_removes_item(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    todos.add("b")
    todos.delete(1)
    assert [i["id"] for i in todos.list()] == [2]


def test_delete_persists(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")
    todos.add("b")
    todos.delete(1)
    assert [i["id"] for i in TodoList(path).list()] == [2]


def test_delete_unknown_raises(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    with pytest.raises(KeyError):
        todos.delete(99)


def test_ids_not_reused_after_delete(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    todos.add("b")
    todos.delete(2)
    new = todos.add("c")
    assert new["id"] == 3


def test_ids_not_reused_across_reload(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")
    todos.add("b")
    todos.delete(2)
    new = TodoList(path).add("c")
    assert new["id"] == 3


def test_legacy_bare_list_no_id_collision(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps([{"id": 1, "text": "old", "done": False}]))
    todos = TodoList(path)
    new = todos.add("new")
    assert new["id"] == 2


def test_set_priority_sets_flag(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    result = todos.set_priority(1)
    assert result.get("priority") is True


def test_set_priority_missing_raises(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    with pytest.raises(KeyError):
        todos.set_priority(99)


def test_set_priority_persists(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")
    todos.set_priority(1)
    reloaded = TodoList(path)
    assert reloaded.list()[0].get("priority") is True


def test_uncomplete_sets_done_false(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    todos.complete(1)
    result = todos.uncomplete(1)
    assert result["done"] is False


def test_uncomplete_missing_raises(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    with pytest.raises(KeyError):
        todos.uncomplete(99)


def test_uncomplete_persists(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")
    todos.complete(1)
    todos.uncomplete(1)
    reloaded = TodoList(path)
    assert reloaded.list()[0]["done"] is False


def test_uncomplete_preserves_priority(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")
    todos.complete(1)
    todos.set_priority(1)
    todos.uncomplete(1)
    reloaded = TodoList(path)
    assert reloaded.list()[0].get("priority") is True


def test_uncomplete_preserves_id(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    todos.complete(1)
    result = todos.uncomplete(1)
    assert result["id"] == 1


def test_edit_updates_text_and_persists(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("old text")
    todos.edit(1, "new text")
    reloaded = TodoList(path)
    assert reloaded.list()[0]["text"] == "new text"


def test_edit_missing_raises(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    with pytest.raises(KeyError):
        todos.edit(99, "new")


def test_edit_preserves_id_and_done(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    todos.complete(1)
    result = todos.edit(1, "b")
    assert result["id"] == 1
    assert result["done"] is True
