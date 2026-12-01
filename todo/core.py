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
            elif isinstance(data, list):
                self.items = data
                self._next_id = self._compute_next_id()

    def _compute_next_id(self):
        if self.items:
            return max(item["id"] for item in self.items) + 1
        return 1

    def _save(self):
        self.path.write_text(
            json.dumps({"items": self.items, "next_id": self._next_id}, indent=2)
        )

    def add(self, text):
        for item in self.items:
            if item["text"] == text:
                raise ValueError(f"Duplicate item (ID: {item['id']})")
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

    def uncomplete(self, item_id):
        for item in self.items:
            if item["id"] == item_id:
                item["done"] = False
                self._save()
                return item
        raise KeyError(item_id)

    def set_priority(self, item_id):
        for item in self.items:
            if item["id"] == item_id:
                item["priority"] = True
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

    def update_status(self, item_id, status):
        valid_statuses = {"Added", "In Progress", "Completed"}
        if status not in valid_statuses:
            raise ValueError(f"Invalid status: {status}")
        for item in self.items:
            if item["id"] == item_id:
                item["status"] = status
                self._save()
                return item
        raise KeyError(item_id)

    def edit(self, item_id, new_text):
        for item in self.items:
            if item["id"] == item_id:
                item["text"] = new_text
                self._save()
                return item
        raise KeyError(item_id)

    def list(self):
        return sorted(self.items, key=lambda i: i["id"])

    def search(self, query):
        q = query.lower()
        return [item for item in self.items if q in item["text"].lower()]

    def clear(self):
        count = len(self.items)
        self.items = []
        self._next_id = 1
        self._save()
        return count
