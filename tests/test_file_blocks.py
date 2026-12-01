from factory.agents import parse_file_blocks

A = "def a():\n    return 1\n"
B = "def b():\n    return 2\n"


def test_well_formed_blocks():
    reply = f"=== FILE: todo/a.py\n{A}=== END FILE\n=== FILE: tests/b.py\n{B}=== END FILE\n"
    assert parse_file_blocks(reply) == [("todo/a.py", A), ("tests/b.py", B)]


def test_missing_final_end_marker():
    # What Qwen3.6-35B-A3B actually sent in run 20261202-040548 (three times).
    reply = f"=== FILE: tests/test_clear.py\n{B}"
    assert parse_file_blocks(reply) == [("tests/test_clear.py", B)]


def test_missing_end_between_files():
    reply = f"=== FILE: todo/a.py\n{A}\n=== FILE: tests/b.py\n{B}=== END FILE"
    assert parse_file_blocks(reply) == [("todo/a.py", A), ("tests/b.py", B)]


def test_fenced_block_and_prose_around_it():
    reply = f"Here is the fix:\n=== FILE: todo/a.py\n```python\n{A}```\n=== END FILE\nDone."
    assert parse_file_blocks(reply) == [("todo/a.py", A)]


def test_no_blocks():
    assert parse_file_blocks("I would add a test for clear().") == []
    assert parse_file_blocks("=== FILE: todo/a.py\n\n") == []
