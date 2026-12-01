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
                self._next_id = data.get("next_id", self._compute_next_id())
            else:
                # Legacy format: a plain list of items.
                self.items = data
                self._next_id = self._compute_next_id()

    def _compute_next_id(self):
        if not self.items:
            return 1
        return max(item["id"] for item in self.items) + 1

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
                # Persist the (unchanged) next-id counter so a reload does not
                # recompute it from the remaining items and reuse a deleted id.
                self._save()
                return item
        raise KeyError(item_id)

    def list(self):
        return list(self.items)
