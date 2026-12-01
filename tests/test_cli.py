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


def test_cli_delete_missing(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "delete", "9"]) == 1
    assert "No item #9" in capsys.readouterr().out


def test_cli_delete_persists_and_no_id_reuse(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "delete", "2"]) == 0
    assert main(["--file", f, "add", "c"]) == 0
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "3. c" in out
    assert "2." not in out


def test_cli_list_pending_shows_only_undone(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list", "--pending"])
    out = capsys.readouterr().out
    assert "2. b" in out
    assert "1. a" not in out


def test_cli_list_done_shows_only_completed(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list", "--done"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "2. b" not in out


def test_cli_list_no_flags_unchanged(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    assert main(["--file", f, "add", "b"]) == 0
    assert main(["--file", f, "done", "1"]) == 0
    main(["--file", f, "list"])
    out = capsys.readouterr().out
    assert "1. a" in out
    assert "2. b" in out


def test_cli_list_pending_empty(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()
    assert main(["--file", f, "done", "1"]) == 0
    capsys.readouterr()
    main(["--file", f, "list", "--pending"])
    assert capsys.readouterr().out == ""


def test_cli_list_done_empty(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "a"]) == 0
    capsys.readouterr()
    main(["--file", f, "list", "--done"])
    assert capsys.readouterr().out == ""
