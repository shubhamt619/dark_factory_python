import pytest

from factory import git_ops


def pytest_configure(config):
    config.addinivalue_line("markers", "real_remote: use the real remote lookups in git_ops")


@pytest.fixture(autouse=True)
def no_remote_lookups(request, monkeypatch):
    """Tests never ask GitHub or the real origin about open PRs or branches."""
    if request.node.get_closest_marker("real_remote"):
        return
    monkeypatch.setattr(git_ops, "claimed_spec_numbers", list)
    monkeypatch.setattr(git_ops, "in_flight", list)
