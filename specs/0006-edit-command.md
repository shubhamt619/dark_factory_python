# Edit command
Status: done

## Goal
Let users update the text of an existing todo item.

## Acceptance criteria
- `TodoList.edit(item_id, new_text)` updates the item's text and persists the change; it raises `KeyError` for an unknown id.
- `todo edit <id> <new_text>` prints `Edited #<id>` and exits 0; for an unknown id it prints `No item #<id>` and exits 1.
- The item's id and done status remain unchanged after editing.
