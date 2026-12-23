import pytest


@pytest.fixture(autouse=True)
def _isolated_last_project(tmp_path, monkeypatch):
    """open_project remembers its path in the home folder: tests must never touch the real one."""
    from cli_anything.davinci_resolve.core import project
    monkeypatch.setattr(project, "_LAST", str(tmp_path / "last-project.json"))


@pytest.fixture(autouse=True)
def _isolated_backups(tmp_path, monkeypatch):
    """Commands that write a .drt first must never write it in the real home folder during tests."""
    from cli_anything.davinci_resolve.core import timeline
    monkeypatch.setattr(timeline, "BACKUP_DIR", str(tmp_path / "backups"))


@pytest.fixture(autouse=True)
def _screen_unlocked(monkeypatch):
    """Keyboard commands must behave the same whether or not the machine running the tests is locked."""
    from cli_anything.davinci_resolve.core import keys
    monkeypatch.setattr(keys, "screen_locked", lambda: False)
