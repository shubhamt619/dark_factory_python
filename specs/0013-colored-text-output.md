# Colored text output
Status: done
Issue: #47
Rejects: 0012-colored-text-output.md

## Goal
Remove ANSI color codes from the CLI output. All list and search commands must output plain text without any escape sequences, matching the behavior before the color feature was introduced.

## Acceptance criteria
- `todo list` outputs plain text items like `[ ] 1. Buy milk` with no ANSI escape codes (no `\033[...m]`).
- `todo search <query>` outputs plain text items with no ANSI escape codes.
- `todo list --pending`, `--done`, and `--priority` output plain text items with no ANSI escape codes.
- `todo add`, `todo delete`, `todo edit`, `todo priority`, `todo done`, `todo undo`, `todo update`, and `todo clear` remain unchanged and do not output colors.
- The `_colorize_item` helper function is removed or unused, and no ANSI codes (like `\033[32m` or `\033[31m`) appear in the output of any command.

## Scenarios

### List shows plain text for pending items
$ todo add "Buy milk"
> Added #1
$ todo list
> [ ] 1. Buy milk
exit 0

### List shows plain text for completed items
$ todo add "Buy milk"
> Added #1
$ todo done 1
> Completed #1
$ todo list
> [x] 1. Buy milk
exit 0

### List shows plain text for priority items
$ todo add "Urgent task"
> Added #1
$ todo priority 1
> Prioritized #1
$ todo list
> [ ] 1. Urgent task
exit 0

### Search results are plain text
$ todo add "Urgent task"
> Added #1
$ todo priority 1
> Prioritized #1
$ todo search "Urgent"
> [ ] 1. Urgent task
exit 0

### No ANSI codes in mixed list output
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
> [x] 1. Buy milk
> [ ] 2. Urgent task
> [ ] 3. Normal task
exit 0
>! \033[32m
>! \033[31m
>! \033[0m
