# Specs

Each change to the app starts as a spec: a short markdown file named
`NNNN-short-title.md` in this folder. The agent loop reads the specs, picks
the lowest-numbered one with `Status: todo`, implements it, and sets
`Status: done` in the same PR.

## Spec format

```
# Title
Status: todo | done

## Goal
One or two sentences.

## Acceptance criteria
- Testable bullet points. Each must be covered by a pytest test.
```
