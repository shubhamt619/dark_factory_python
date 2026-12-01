# dark_factory_python

A proof of concept for a "dark factory": agents that evolve a small Python
app (a CLI todo list in `todo/`) through spec-driven development.

- `todo/`: the app being built
- `specs/`: one markdown spec per change (see `specs/README.md`)
- `tests/`: pytest suite; the quality gate every change must pass

Run tests: `pip install pytest && pytest`
