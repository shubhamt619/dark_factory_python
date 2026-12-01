"""Minimal todo list stored in a JSON file."""
import json
from pathlib import Path


class TodoList:
    def __init__(self, path):
        self.path = Path(path)
        self.items = []
        if self.path.exists():
            self.items = json.loads(self.path.read_text())

    def _save(self):
        self.path.write_text(json.dumps(self.items, indent=2))

    def add(self, text):
        item = {"id": len(self.items) + 1, "text": text, "done": False}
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

    def list(self):
        return list(self.items)
