# Colored text output
Status: rejected

## Goal
Display todo items with ANSI color codes to distinguish status and priority, replacing plain text output.

## Acceptance criteria
- `todo list` outputs items with ANSI color codes:
  - Green (`\033[32m`) for completed items (`[x]`).
  - Red (`\033[31m`) for high-priority items (`priority=True`).
  - Default (no color) for pending, non-priority items.
- Colors are reset (`\033[0m`) after each item.
- `todo search` and `todo list --pending/--done` also use these colors.
- Plain text commands (e.g., `todo add`, `todo delete`) remain uncolored.

## Scenarios

### List completed items in green
$ todo add "Buy milk"
> Added #1
$ todo done 1
> Completed #1
$ todo list
> \033[32m[x] 1. Buy milk\033[0m
exit 0

### List high-priority items in red
$ todo add "Urgent task"
> Added #1
$ todo priority 1
> Prioritized #1
$ todo list
> \033[31m[ ] 1. Urgent task\033[0m
exit 0

### Mixed list shows correct colors
$ todo add "Buy milk"
> Added #1
$ todo add "Urgent task"
> Added #2
$ todo add "Normal task"
> Added #3
$ todo done 1
> Completed #1
$ todo priority 2
> Prioritized #2
$ todo list
> \033[32m[x] 1. Buy milk\033[0m
> \033[31m[ ] 2. Urgent task\033[0m
> [ ] 3. Normal task
exit 0

### Search results are colored
$ todo add "Urgent task"
> Added #1
$ todo priority 1
> Prioritized #1
$ todo search "Urgent"
> \033[31m[ ] 1. Urgent task\033[0m
exit 0
