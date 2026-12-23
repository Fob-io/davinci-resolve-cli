import sys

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
def _isolated_turn(request, tmp_path, monkeypatch):
    """Never touch the real turn: own state folder and a made-up session, whoever runs the tests.

    The E2E suite drives the real Resolve and switches things through the raw API, so there the traffic light is off.
    """
    from cli_anything.davinci_resolve.utils import turn
    monkeypatch.setenv(turn.STATE_ENV, str(tmp_path / "turn-state"))
    monkeypatch.setattr(turn, "SESSIONS_DIR", str(tmp_path / "sessions"))
    if request.module.__name__.endswith("test_full_e2e"):
        monkeypatch.setenv("RESOLVE_CLI_TURN", "off")
        return
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", None)  # a unit test must never reach a running Resolve
    for name in ("RESOLVE_CLI_TURN", turn.TOKEN_ENV, "CLAUDE_PID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                 "TERM_SESSION_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_HOST_SESSION_ID", "test-session")
