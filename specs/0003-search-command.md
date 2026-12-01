# Search command
Status: done

## Goal
Let users find todo items by matching their text, ignoring case.

## Acceptance criteria
- `todo search <query>` prints all items whose text contains `<query>` (case-insensitive substring match), one per line in the format `[x] <id>. <text>` or `[ ] <id>. <text>`, and exits 0.
- If no items match, `todo search <query>` prints `No matches` and exits 1.
- Matching is case-insensitive: searching for `buy` matches an item with text `Buy milk`.
- Matching is a substring search: searching for `milk` matches an item with text `Buy milk`.
- The search command does not modify the todo list or the JSON file.
