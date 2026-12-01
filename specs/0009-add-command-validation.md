# Add command validation
Status: done

## Goal
Prevent adding duplicate todo items with identical text.

## Acceptance criteria
- `TodoList.add(text)` raises `ValueError` if an item with the same text already exists.
- `todo add <text>` prints `Error: Duplicate item` and exits 1 when a duplicate is detected.
- The error message includes the ID of the existing duplicate item.
