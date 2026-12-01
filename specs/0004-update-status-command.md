# Update status command
Status: done

## Goal
Let users update the status of a todo item to "Added", "In Progress", or "Completed".

## Acceptance criteria
- `todo update <id> <status>` updates the item's status field to the provided value (case-insensitive input, stored as provided or normalized).
- Valid statuses are "Added", "In Progress", and "Completed".
- If the status is invalid, print `Invalid status: <status>` and exit 1.
- If the item ID does not exist, print `No item #<id>` and exit 1.
- On success, print `Updated #<id> to <status>` and exit 0.
- The change persists to the JSON file.
