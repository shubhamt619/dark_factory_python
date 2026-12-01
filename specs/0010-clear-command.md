# Clear command
Status: done

## Goal
Let users remove all todo items from the list.

## Acceptance criteria
- `TodoList.clear()` removes all items and persists the empty list.
- `todo clear` prints `Cleared #<count> items` and exits 0, where `<count>` is the number of items removed.
- If the list is empty, it prints `No items to clear` and exits 0.
