from factory import agents
from factory.config import Config


def test_without_secrets():
    env = {"OMLX_API_KEY": "x", "GH_TOKEN": "x", "SSH_AUTH_SOCK": "x", "PATH": "/bin", "HOME": "/h"}
    assert agents.without_secrets(env) == {"PATH": "/bin", "HOME": "/h"}


def test_the_gate_really_runs_without_secrets(monkeypatch):
    monkeypatch.setenv("OMLX_API_KEY", "hidden-value")
    show = 'python -c "import os; print(os.environ.get(\'OMLX_API_KEY\', \'absent\'))"'
    ok, output = agents.run_tests(Config(checks=(show,)))
    assert ok and "absent" in output.splitlines()[-1] and "hidden-value" not in output
