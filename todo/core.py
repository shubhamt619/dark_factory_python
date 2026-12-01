"""Minimal todo list stored in a JSON file."""
import json
from pathlib import Path


class TodoList:
    def __init__(self, path):
        self.path = Path(path)
        self.items = []
        self._next_id = 1
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if isinstance(data, dict):
                self.items = data.get("items", [])
                self._next_id = data.get("next_id", 1)
            else:
                # Legacy list format: derive next_id from existing items.
                self.items = data
                self._next_id = max((i["id"] for i in self.items), default=0) + 1

    def _save(self):
        self.path.write_text(
            json.dumps({"items": self.items, "next_id": self._next_id}, indent=2)
        )

    def add(self, text):
        item = {"id": self._next_id, "text": text, "done": False}
        self._next_id += 1
        self.items.append(item)
        self._save()
        return item

    def complete(self, item_id):
        for item in self.items:
            if item["id"] == item_id:
                item["done"] = True
                self._save()
                return item
        raise KeyError(item_id)

    def delete(self, item_id):
        for i, item in enumerate(self.items):
            if item["id"] == item_id:
                self.items.pop(i)
                self._save()
                return item
        raise KeyError(item_id)

    def list(self):
        return list(self.items)
