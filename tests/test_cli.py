from todo.cli import main


def test_cli_roundtrip(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "hello"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list"])
    assert "[x] 1. hello" in capsys.readouterr().out


def test_cli_done_missing(tmp_path):
    assert main(["--file", str(tmp_path / "t.json"), "done", "9"]) == 1
