# Delete command
Status: todo

## Goal
Let users remove a todo item from the list.

## Acceptance criteria
- `TodoList.delete(item_id)` removes the item and persists the change; it raises `KeyError` for an unknown id.
- `todo delete <id>` prints `Deleted #<id>` and exits 0; for an unknown id it prints `No item #<id>` and exits 1.
- Remaining items keep their ids (ids are never reused).
- Ids are not reused even after deleting the newest item: add two items, delete #2, add another; the new item gets #3. This must persist across reloads from disk.
