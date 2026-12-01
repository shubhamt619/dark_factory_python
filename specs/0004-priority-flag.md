# Priority flag
Status: done

## Goal
Let users mark an existing todo item as high priority.

## Acceptance criteria
- `todo priority <id>` sets the item's `priority` field to `True` and persists the change; it prints `Prioritized #<id>` and exits 0.
- For an unknown id, it prints `No item #<id>` and exits 1.
- `todo list --priority` shows only items with `priority=True`.
