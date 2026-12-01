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


def test_delete_removes_and_persists(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")
    todos.add("b")
    todos.delete(1)
    assert [i["id"] for i in todos.list()] == [2]
    assert [i["id"] for i in TodoList(path).list()] == [2]


def test_delete_unknown_raises(tmp_path):
    todos = TodoList(tmp_path / "t.json")
    todos.add("a")
    with pytest.raises(KeyError):
        todos.delete(99)


def test_ids_not_reused_after_delete(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")  # 1
    todos.add("b")  # 2
    todos.delete(2)
    item = todos.add("c")
    assert item["id"] == 3
    # persists across reload
    assert [i["id"] for i in TodoList(path).list()] == [1, 3]
    assert TodoList(path).add("d")["id"] == 4


def test_next_id_survives_reload_after_delete(tmp_path):
    path = tmp_path / "t.json"
    todos = TodoList(path)
    todos.add("a")  # 1
    todos.add("b")  # 2
    todos.delete(2)  # last operation: counter must be persisted on disk
    # Reload from disk: the counter must survive, so the next id is 3, not 2.
    reloaded = TodoList(path)
    assert reloaded.add("c")["id"] == 3
    # And it must persist again across a further reload.
    assert TodoList(path).add("d")["id"] == 4


def test_legacy_list_format_migration(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(
        json.dumps(
            [
                {"id": 1, "text": "a", "done": False},
                {"id": 2, "text": "b", "done": True},
            ]
        )
    )
    todos = TodoList(path)
    assert [i["id"] for i in todos.list()] == [1, 2]
    # add() assigns max(id) + 1
    assert todos.add("c")["id"] == 3
    # delete() works on the migrated list
    todos.delete(1)
    assert [i["id"] for i in todos.list()] == [2, 3]
    # and the counter persists across a reload
    assert TodoList(path).add("d")["id"] == 4
