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
