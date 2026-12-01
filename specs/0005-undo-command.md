# Undo command
Status: done

## Goal
Let users revert a completed item back to its pending state.

## Acceptance criteria
- `todo undo <id>` sets the item's `done` field to `False` and persists the change; it prints `Uncompleted #<id>` and exits 0.
- For an unknown id, it prints `No item #<id>` and exits 1.
- The command does not change the item's id or priority status.
