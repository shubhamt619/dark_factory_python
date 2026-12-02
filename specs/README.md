# Specs

Each change to the app starts as a spec: a short markdown file named
`NNNN-short-title.md` in this folder. The agent loop reads the specs, picks
the lowest-numbered one with `Status: todo`, implements it, and sets
`Status: done` in the same PR. `Status: rejected` means the feature is not wanted: it is
never run and never proposed again. Change a status in the dashboard's spec queue. A
`Rejects: NNNN-title.md` line under Status marks that other spec rejected when this one is done.

## Spec format

```
# Title
Status: todo | done | rejected

## Goal
One or two sentences.

## Acceptance criteria
- Testable bullet points. Each must be covered by a pytest test.

## Scenarios

### Clear a list with items
$ todo add milk
> Added #1
$ todo clear
> Cleared #1 items
$ todo list
>! milk

### Unknown id
$ todo delete 9
> No item #9
exit 1
```

Scenarios are end-to-end checks: the factory runs each `$ todo ...` command for real
(`python -m todo.cli` in a fresh temporary folder), in order, and checks that the output
contains every `> text`, does not contain any `>! text`, and that the exit code matches
`exit N` (default 0). Every scenario starts from an empty
list with ids from #1, so it must add its own items; a spec that uses items it never added is
rejected before any code is written. They run after ruff and pytest; a failing scenario goes back to the
implementer like a failing test. Each scenario is also screenshotted and attached to the PR as
evidence (`evidence/` on the PR branch).
