# Edit command
Status: done

## Goal
Let users change the text of an existing todo item.

## Acceptance criteria
- `todo edit <id> <new_text>` updates the item's text and persists the change; it prints `Edited #<id>` and exits 0.
- For an unknown id, it prints `No item #<id>` and exits 1.
- The item's id, done status, and priority flag remain unchanged after editing.
