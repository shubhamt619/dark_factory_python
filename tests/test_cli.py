from todo.cli import main


def test_cli_roundtrip(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "hello"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list"])
    assert "[x] 1. hello" in capsys.readouterr().out


def test_cli_done_missing(tmp_path):
    assert main(["--file", str(tmp_path / "t.json"), "done", "9"]) == 1


def test_cli_delete(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "delete", "1"]) == 0
    assert "Deleted #1" in capsys.readouterr().out
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "1." not in out
    assert "2. b" in out


def test_cli_delete_unknown(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "delete", "9"]) == 1
    assert "No item #9" in capsys.readouterr().out


def test_cli_delete_id_not_reused(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "delete", "2"]) == 0
    assert main(["--file", f, "add", "c"]) == 0
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "3. c" in out
    assert "2. c" not in out
