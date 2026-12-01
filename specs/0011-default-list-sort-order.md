# Default list sort order
Status: done

## Goal
Ensure the default `todo list` output is sorted by id ascending, matching the current implicit behavior.

## Acceptance criteria
- `todo list` (no flags) prints items sorted by id in ascending order.
- The sort order is stable: items with the same id (impossible, but conceptually) would preserve insertion order.
- Existing tests for `list` without flags continue to pass without modification.
