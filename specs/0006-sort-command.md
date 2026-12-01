# Sort command
Status: done

## Goal
Let users sort the todo list by priority or status.

## Acceptance criteria
- `todo list --sort=priority` lists items with `priority=True` first, then by id.
- `todo list --sort=status` lists items with `status="Completed"` last, then by id.
- Without `--sort`, the default order (by id) is preserved.
