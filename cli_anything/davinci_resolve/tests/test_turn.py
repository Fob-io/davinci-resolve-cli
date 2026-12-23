"""The traffic light (utils/turn.py): no Resolve needed.

In-process tests patch `connect`; subprocess tests load a fake DaVinciResolveScript from a temporary folder.
"""
import json
import os
import signal
import subprocess
import sys
import textwrap
import time

import click
import pytest
from click.testing import CliRunner

from cli_anything.davinci_resolve import agent, commands_extra
from cli_anything.davinci_resolve import davinci_resolve_cli as root
from cli_anything.davinci_resolve.utils import turn
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError

pytestmark = pytest.mark.skipif(turn.fcntl is None, reason="the traffic light needs flock")

ME, OTHER = "test-session", "other-session"
PACKAGE_ROOT = os.path.abspath(turn.__file__)
for _ in range(4):  # utils/turn.py -> davinci_resolve -> cli_anything -> the folder to put on PYTHONPATH
    PACKAGE_ROOT = os.path.dirname(PACKAGE_ROOT)


# ---- fake Resolve -----------------------------------------------------------------------
class Obj:
    def __init__(self, uid, name):
        self.uid, self.name = uid, name

    def GetUniqueId(self):
        return self.uid

    def GetName(self):
        return self.name


class Project(Obj):
    def __init__(self, uid, name, timelines):
        super().__init__(uid, name)
        self.timelines, self.current = timelines, timelines[0]

    def GetCurrentTimeline(self):
        return self.current

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetTimelineByIndex(self, i):
        return self.timelines[i - 1]

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True

    def GetSetting(self, key):
        return "25"

    def SetSetting(self, key, value):
        return True


class Fake:
    """Resolve and its project manager in one; `open` is what a user with the mouse would change."""

    def __init__(self):
        self.projects = {n: Project(f"p-{n}", n, [Obj(f"t-{n}-1", "Cut"), Obj(f"t-{n}-2", "Other")]) for n in "AB"}
        self.open, self.saves = self.projects["A"], 0

    def GetProjectManager(self):
        return self

    def GetCurrentProject(self):
        return self.open

    def GetProjectListInCurrentFolder(self):
        return list(self.projects)

    def GetCurrentFolder(self):
        return ""  # the root folder

    def LoadProject(self, name):
        self.open = self.projects[name]
        return self.open

    def SaveProject(self):
        self.saves += 1
        return True

    def GetProductName(self):
        return "DaVinci Resolve Studio"

    def GetCurrentPage(self):
        return "edit"

    def GetVersionString(self):
        return "21.2.2.9"

    def GetVersion(self):
        return [21, 2, 2, 9, ""]


@pytest.fixture
def fake(monkeypatch):
    resolve = Fake()
    for module in (root, commands_extra):
        monkeypatch.setattr(module, "connect", lambda: resolve)
    return resolve


@pytest.fixture
def as_session(monkeypatch):
    def switch(name, pid=None):
        monkeypatch.setenv("CLAUDE_CODE_HOST_SESSION_ID", name)
        if pid:
            monkeypatch.setenv("CLAUDE_PID", str(pid))
        else:
            monkeypatch.delenv("CLAUDE_PID", raising=False)
    return switch


def run(*args):
    result = CliRunner().invoke(root.cli, ["--json", *args], obj={})
    try:
        data = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        data = None
    return result.exit_code, data, result


def ok(*args):
    code, data, result = run(*args)
    assert code == 0, result.output
    return data


def error(*args):
    code, data, result = run(*args)
    assert code != 0 and data and "error_code" in data, result.output
    return data["error_code"]


def state():
    with open(os.path.join(turn.state_dir(), "turn.json")) as f:
        return json.load(f)


def edit_state(change):
    data = state()
    change(data)
    turn._save(data)


def age(seconds):
    edit_state(lambda s: s.update(last_used=s["last_used"] - seconds, since=s["since"] - seconds))


# ---- taking, expiring, releasing --------------------------------------------------------
class TestTurn:
    def test_first_write_takes_it_and_others_get_resolve_busy(self, fake, as_session):
        ok("project", "save")
        assert state()["holder"] == ME
        as_session(OTHER)
        code, data, _ = run("project", "save")
        assert code == 1 and data["error_code"] == "resolve_busy" and "turn wait" in data["hint"]
        assert fake.saves == 1

    def test_reads_are_always_allowed_and_take_nothing(self, fake, as_session):
        ok("status")
        assert not os.path.exists(os.path.join(turn.state_dir(), "turn.json")) or not state().get("holder")
        ok("project", "save")
        as_session(OTHER)
        for command in (["status"], ["project", "get-setting", "x"], ["turn", "status"], ["schema", "list"]):
            ok(*command)
        assert state()["holder"] == ME

    def test_timeline_set_is_denied_without_the_turn(self, fake, as_session):
        ok("project", "save")
        as_session(OTHER)
        assert error("timeline", "set", "Other") == "resolve_busy"
        assert fake.open.current.name == "Cut"

    def test_dry_run_is_always_allowed(self, fake, as_session):
        ok("project", "save")
        as_session(OTHER)
        assert ok("timeline", "cut", "--from", "1", "--to", "2", "--dry-run")["dry_run"]

    def test_keys_dry_run_needs_the_turn(self, fake, as_session):
        ok("project", "save")
        as_session(OTHER)
        assert error("keys", "undo", "--dry-run") == "resolve_busy"

    def test_expiry(self, fake, as_session):
        ok("project", "save")
        age(turn.EXPIRY - 30)
        as_session(OTHER)
        assert error("project", "save") == "resolve_busy"
        age(60)
        ok("project", "save")
        assert state()["holder"] == OTHER

    def test_no_expiry_while_a_command_runs(self, fake, as_session):
        ok("project", "save")
        age(turn.EXPIRY * 3)
        fd = turn._try_lock(turn._lock_path())  # the holder's long automix
        try:
            as_session(OTHER)
            assert error("project", "save") == "resolve_busy"
            assert ok("turn", "status")["command_running"] is True
        finally:
            os.close(fd)
        ok("project", "save")

    def test_the_countdown_starts_when_a_long_command_ends(self, fake, monkeypatch):
        def long_save():
            age(turn.EXPIRY * 2)  # as if the command had taken twenty minutes
            return True
        monkeypatch.setattr(fake, "SaveProject", long_save)
        ok("project", "save")
        assert time.time() - state()["last_used"] < 5

    def test_holder_reads_renew_the_turn(self, fake):
        ok("project", "save")
        age(500)
        ok("status")
        assert time.time() - state()["last_used"] < 5

    def test_dead_holder_frees_it_at_once(self, fake, as_session):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        as_session(ME, pid=gone.pid)
        ok("project", "save")
        as_session(OTHER)
        ok("project", "save")
        assert state()["holder"] == OTHER

    def test_a_reused_process_number_counts_as_dead(self, fake, as_session):
        as_session(ME, pid=os.getpid())
        ok("project", "save")
        as_session(OTHER)
        assert error("project", "save") == "resolve_busy"
        edit_state(lambda s: s.update(pid_started="Mon Jan  1 00:00:00 2001"))
        ok("project", "save")

    def test_same_session_after_clear(self, fake, monkeypatch):
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "before-clear")
        ok("project", "save")
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "after-clear")
        ok("project", "save")
        assert state()["holder"] == ME

    def test_release_and_force(self, fake, as_session):
        ok("turn", "take", "--task", "red markers")
        as_session(OTHER)
        assert error("turn", "release") == "resolve_busy"
        assert error("turn", "release", "--force") == "error"
        code, data, _ = run("project", "save")
        assert "red markers" in data["error"]
        assert ok("turn", "release", "--force", "--yes")["released"]
        ok("project", "save")
        assert ok("turn", "release")["released"]
        assert ok("turn", "release")["released"] is False

    def test_take_for_minutes_outlives_the_expiry(self, fake, as_session):
        ok("turn", "take", "--task", "user at work", "--for", "60")
        age(turn.EXPIRY * 2)
        as_session(OTHER)
        assert error("project", "save") == "resolve_busy"
        edit_state(lambda s: s.update(hold_until=time.time() - 1))
        ok("project", "save")

    def test_take_works_with_resolve_closed(self):
        assert ok("turn", "take")["turn"] == "yours"
        assert ok("turn", "status")["holder"]["idle_for"]

    @pytest.mark.parametrize("junk", ["{", "[]", '{"waiting": 5}', ""])
    def test_damaged_file_counts_as_free_with_a_warning(self, fake, junk):
        with open(os.path.join(turn.state_dir(), "turn.json"), "w") as f:
            f.write(junk)
        code, _, result = run("project", "save")
        assert code == 0 and "unreadable" in result.stderr
        assert state()["holder"] == ME

    def test_reads_survive_a_state_folder_that_cannot_be_used(self, fake, tmp_path, monkeypatch):
        (tmp_path / "file").write_text("")
        monkeypatch.setenv(turn.STATE_ENV, str(tmp_path / "file" / "inside"))
        ok("status")
        assert error("project", "save") == "internal" and fake.saves == 0  # writes fail closed

    def test_off_switch(self, fake, as_session, monkeypatch):
        ok("project", "save")
        as_session(OTHER)
        monkeypatch.setenv("RESOLVE_CLI_TURN", "off")
        ok("project", "save")
        assert ok("turn", "status")["enabled"] is False
        assert state()["holder"] == ME

    def test_the_state_folder_follows_the_variable(self, tmp_path, monkeypatch):
        monkeypatch.setenv(turn.STATE_ENV, str(tmp_path / "elsewhere"))
        ok("turn", "take")
        assert (tmp_path / "elsewhere" / "turn.json").is_file()

    def test_the_lock_is_per_command_not_per_process(self, fake):
        for _ in range(2):  # the REPL runs many commands in one process
            ok("project", "save")
            assert not turn._held(turn._lock_path())

    def test_session_title_from_claude_code(self, tmp_path, as_session):
        os.makedirs(turn.SESSIONS_DIR)
        with open(os.path.join(turn.SESSIONS_DIR, f"{os.getpid()}.json"), "w") as f:
            json.dump({"name": "Review of the second cut"}, f)
        as_session(ME, pid=os.getpid())
        assert turn.identity()["title"] == "Review of the second cut"

    def test_identities(self, monkeypatch):
        monkeypatch.delenv("CLAUDE_CODE_HOST_SESSION_ID")
        monkeypatch.setenv("CODEX_THREAD_ID", "thread-1")
        assert turn.identity()["holder"] == "codex:thread-1"
        monkeypatch.delenv("CODEX_THREAD_ID")
        monkeypatch.setenv("TERM_SESSION_ID", "w0t0")
        me = turn.identity()
        assert me["holder"] == "terminal:w0t0" and me["pid"] == os.getsid(0)


# ---- the line ---------------------------------------------------------------------------
class TestQueue:
    def join(self, as_session, name):
        as_session(name)
        with pytest.raises(ResolveError) as err:
            turn.wait(timeout=0)
        assert err.value.code == "wait_timeout"

    def queue(self, names):
        """Put sessions in line as a running `turn wait` would have them."""
        def add(s):
            s["waiting"] += [{"holder": n, "title": n, "since": time.time()} for n in names]
        edit_state(add)

    def test_order_and_the_holder_is_told(self, fake, as_session):
        ok("project", "save")
        self.queue(["first", "second"])
        assert [w["title"] for w in ok("project", "save")["waiting"]] == ["first", "second"]
        ok("turn", "release")
        for late in ("second", ME, "newcomer"):
            as_session(late)
            code, data, _ = run("project", "save")
            assert data["error_code"] == "resolve_busy" and "'first'" in data["error"], late
        as_session("first")
        ok("project", "save")
        assert [w["holder"] for w in state()["waiting"]] == ["second"]

    def test_a_list_result_keeps_its_shape(self, fake):
        ok("project", "save")
        self.queue(["first"])
        code, data, result = run("project", "list")
        assert data == ["A", "B"] and "first" in result.stderr

    def test_a_slow_first_in_line_is_passed_over(self, fake, as_session):
        ok("project", "save")
        self.queue(["first", "second"])
        ok("turn", "release")
        edit_state(lambda s: s["waiting"][0].update(offered_at=time.time() - turn.OFFER - 1))
        as_session("second")
        ok("project", "save")

    def test_a_reservation_runs_out_when_only_refused_writes_look_at_it(self, fake, as_session):
        ok("project", "save")
        self.queue(["gone quiet"])  # its `turn wait` was killed, the session is still alive
        age(turn.EXPIRY + 1)
        as_session(OTHER)
        assert error("project", "save") == "resolve_busy"
        edit_state(lambda s: s["waiting"][0].update(offered_at=s["waiting"][0]["offered_at"] - turn.OFFER - 1))
        ok("project", "save")

    def test_a_dead_first_in_line_is_passed_over(self, fake, as_session):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        ok("project", "save")
        self.queue(["first", "second"])
        edit_state(lambda s: s["waiting"][0].update(pid=gone.pid))
        ok("turn", "release")
        as_session("second")
        ok("project", "save")

    def test_wait_returns_when_free_without_taking(self, as_session):
        assert ok("turn", "wait", "--timeout", "1")["your_turn"]
        assert not state().get("holder") and state()["waiting"][0]["holder"] == ME

    def test_wait_wakes_on_release(self, fake, as_session, monkeypatch):
        ok("project", "save")
        as_session(OTHER)
        real = time.sleep

        def holder_releases(seconds):
            edit_state(lambda s: s.update(holder=None))
            real(0)
        monkeypatch.setattr(turn.time, "sleep", holder_releases)
        assert turn.wait(timeout=5)["your_turn"]

    def test_giving_up_leaves_the_line(self, fake, as_session):
        ok("project", "save")
        self.join(as_session, OTHER)
        assert state()["waiting"] == []


# ---- green room: tickets and the view ---------------------------------------------------
class TestGreenRoom:
    def queue(self, as_session, name, task=None):
        """Join the line as `name` and stay in it, like a `turn wait` still running."""
        as_session(name)

        def stop(seconds):
            raise StopIteration
        real = turn.time.sleep
        turn.time.sleep = stop
        try:
            turn.wait(task=task)
        except StopIteration:
            pass
        finally:
            turn.time.sleep = real

    def test_tickets_task_and_position_are_shown(self, fake, as_session):
        ok("turn", "take", "--task", "cut")
        self.queue(as_session, "first", "subtitles")
        self.queue(as_session, "second", "export")
        waiting = ok("turn", "status")["waiting"]
        assert [(w["position"], w["ticket"], w["task"]) for w in waiting] == [(1, 1, "subtitles"), (2, 2, "export")]

    def test_waiting_again_keeps_the_ticket_and_updates_the_task(self, fake, as_session):
        ok("turn", "take")
        self.queue(as_session, "first", "old")
        self.queue(as_session, "second")
        self.queue(as_session, "first", "new")
        assert [(w["holder"], w["ticket"], w.get("task")) for w in state()["waiting"]] == \
            [("first", 1, "new"), ("second", 2, None)]

    def test_the_queued_task_becomes_the_task_of_the_turn(self, fake, as_session):
        ok("turn", "take", "--task", "cut")
        self.queue(as_session, "first", "subtitles")
        as_session(ME)
        ok("turn", "release")
        as_session("first")
        ok("project", "save")
        assert state()["task"] == "subtitles"

    def test_wait_says_the_ticket(self, fake, as_session):
        ok("turn", "take")
        as_session(OTHER)
        code, data, result = run("turn", "wait", "--task", "export", "--timeout", "0")
        assert data["error_code"] == "wait_timeout"
        assert "ticket 1" in result.stderr and "position 1" in result.stderr

    def test_leaving_the_line(self, fake, as_session):
        ok("turn", "take")
        self.queue(as_session, "first")
        assert ok("turn", "release") == {"released": False, "left_line": True}
        assert state()["waiting"] == [] and state()["holder"] == ME

    def test_a_second_wait_giving_up_keeps_the_first_ones_ticket(self, fake, as_session):
        ok("turn", "take")
        self.queue(as_session, OTHER, "export")
        assert error("turn", "wait", "--timeout", "0") == "wait_timeout"
        assert [(w["holder"], w["ticket"]) for w in state()["waiting"]] == [(OTHER, 1)]

    def test_a_wait_whose_ticket_was_cancelled_ends(self, fake, as_session, monkeypatch):
        ok("turn", "take")
        as_session(OTHER)
        monkeypatch.setattr(turn.time, "sleep", lambda s: edit_state(lambda st: st.update(waiting=[])))
        with pytest.raises(ResolveError) as e:
            turn.wait(timeout=5)
        assert e.value.code == "wait_cancelled" and state()["waiting"] == []

    def test_watch_shows_holder_task_and_queue_and_changes_nothing(self, fake, as_session):
        ok("turn", "take", "--task", "cut\x1b[2J")
        self.queue(as_session, "first", "subtitles")
        before = state()
        result = CliRunner().invoke(root.cli, ["turn", "watch", "--once"], obj={})
        assert result.exit_code == 0, result.output
        for word in ("GREEN ROOM", "cut", "test-sess", "#1", "first", "subtitles"):
            assert word in result.output
        assert "\x1b" not in result.output and state() == before

    def test_watch_when_free(self):
        result = CliRunner().invoke(root.cli, ["turn", "watch", "--once"], obj={})
        assert result.exit_code == 0 and "free" in result.output


# ---- moved under you --------------------------------------------------------------------
class TestMoved:
    def mouse(self, fake, project="A", timeline=0):
        fake.open = fake.projects[project]
        fake.open.current = fake.open.timelines[timeline]

    def test_a_changed_timeline_stops_the_write(self, fake):
        ok("project", "save")
        self.mouse(fake, timeline=1)
        code, data, _ = run("project", "save")
        assert data["error_code"] == "moved_under_you" and "'Cut'" in data["error"] and "turn take" in data["hint"]
        assert fake.saves == 1

    def test_ids_are_compared_not_names(self, fake):
        ok("project", "save")
        fake.open.current = Obj("another-id", "Cut")
        assert error("project", "save") == "moved_under_you"

    def test_a_rename_is_not_a_move(self, fake):
        ok("project", "save")
        fake.open.current.name = "Cut v2"
        ok("project", "save")

    def test_reads_do_not_hide_the_change(self, fake):
        ok("project", "save")
        self.mouse(fake, timeline=1)
        ok("status")
        ok("project", "get-setting", "x")
        assert error("project", "save") == "moved_under_you"

    def test_way_out_timeline_set(self, fake):
        ok("project", "save")
        self.mouse(fake, timeline=1)
        ok("timeline", "set", "Cut")
        ok("project", "save")

    def test_timeline_set_does_not_forgive_another_project(self, fake):
        ok("project", "save")
        self.mouse(fake, project="B")
        assert error("timeline", "set", "Cut") == "moved_under_you"
        ok("project", "open", "A")
        ok("project", "save")

    def test_way_out_turn_take(self, fake):
        ok("project", "save")
        self.mouse(fake, project="B")
        assert ok("turn", "take")["project"] == "B"
        ok("project", "save")

    def test_own_commands_move_the_reference(self, fake):
        ok("project", "save")
        ok("timeline", "set", "Other")
        ok("project", "save")

    def test_a_failed_command_keeps_the_old_reference(self, fake, monkeypatch):
        ok("project", "save")

        def half_done():
            self.mouse(fake, timeline=1)
            return False
        monkeypatch.setattr(fake, "SaveProject", half_done)
        assert error("project", "save") == "error"
        assert error("project", "set-setting", "a", "b") == "moved_under_you"

    def test_remembered_after_somebody_else_had_the_turn(self, fake, as_session):
        ok("project", "save")
        age(turn.EXPIRY + 1)
        as_session(OTHER)
        ok("timeline", "set", "Other")
        ok("turn", "release")
        as_session(ME)
        assert error("project", "save") == "moved_under_you"


# ---- every command is sorted and gated --------------------------------------------------
COMMANDS = dict(agent._walk(root.cli))
# Parameters that turn a reading command into a writing one, or that a command needs before it reaches `run`.
ARGS = {
    "item props": ["--item", "1", "--set", "Pan=1"],
    "timeline inout": ["1", "2"],
    "timeline playhead": ["01:00:00:00"],
    "item marker-delete": ["--item", "1", "--yes"],
    "media marker-delete": ["x", "--yes"],
}


class TestEveryCommand:
    def test_each_command_is_in_exactly_one_set(self):
        sets = [agent.READ_ONLY - agent.MOVES_UI, agent.MOVES_UI, agent.WRITES, agent.TURN_COMMANDS - agent.READ_ONLY]
        for path in COMMANDS:
            found = sum(path in s for s in sets)
            assert found == 1, f"'{path}' is in {found} sets: add it to READ_ONLY, MOVES_UI or WRITES in agent.py"
        unknown = set().union(*sets, agent.CONDITIONAL) - set(COMMANDS) - {"repl"}
        assert not unknown, f"listed but not a command: {unknown}"
        assert set(agent.CONDITIONAL) <= agent.READ_ONLY

    @staticmethod
    def arguments(path, cmd, tmp_path):
        if path in ARGS:
            return ARGS[path]
        existing = tmp_path / "file.json"
        existing.write_text('{"ranges": []}')
        out = []
        for p in cmd.params:
            if not p.required:
                continue
            if isinstance(p.type, click.Choice):
                value = p.type.choices[0]
            elif isinstance(p.type, click.Path):
                value = str(existing)
            elif p.type.name in ("integer", "float", "integer range", "float range"):
                value = "1"
            elif isinstance(p.type, (commands_extra.ItemParam, commands_extra.TrackNumber)):
                value = "1"
            else:
                value = "a=1" if p.name == "pairs" else "x"
            out += [value] if isinstance(p, click.Argument) else [p.opts[0], value]
        return out

    @pytest.fixture
    def nothing_runs(self, monkeypatch):
        def reached():
            raise ResolveError("reached Resolve", code="reached")

        def forbidden(*a, **k):
            raise AssertionError(f"a command started a program: {a}")
        for module in (root, commands_extra):
            monkeypatch.setattr(module, "connect", reached)
        monkeypatch.setattr(subprocess, "run", forbidden)
        monkeypatch.setattr(subprocess, "Popen", forbidden)

    def test_every_writing_command_is_stopped_at_the_gate(self, tmp_path, as_session, nothing_runs):
        as_session(OTHER)
        ok("turn", "take")
        as_session(ME)
        passed = {}
        for path in sorted(agent.MOVES_UI | agent.WRITES | set(agent.CONDITIONAL)):
            code, data, result = run(*path.split(), *self.arguments(path, COMMANDS[path], tmp_path))
            if not data or data.get("error_code") != "resolve_busy":
                passed[path] = result.output
        assert not passed

    def test_no_reading_command_is_stopped(self, tmp_path, as_session, monkeypatch):
        def reached():
            raise ResolveError("reached Resolve", code="reached")
        monkeypatch.setattr(root, "connect", reached)
        monkeypatch.setattr(agent.core_doctor, "report", lambda: {"ok": True})
        as_session(OTHER)
        ok("turn", "take")
        as_session(ME)
        for path in sorted(agent.READ_ONLY - agent.MOVES_UI - agent.TURN_COMMANDS - {"repl"}):
            args = self.arguments(path, COMMANDS[path], tmp_path) if path not in agent.CONDITIONAL else (
                ["--item", "1"] if path == "item props" else [])
            code, data, result = run(*path.split(), *args)
            assert "resolve_busy" not in result.output, path


# ---- real processes ----------------------------------------------------------------------
FAKE_MODULE = textwrap.dedent('''
    import os, time

    class Obj:
        def __init__(self, name): self.name = name
        def GetName(self): return self.name
        def GetUniqueId(self): return "id-" + self.name
        def GetCurrentTimeline(self): return Obj("Cut")

    class Resolve:
        def GetProjectManager(self): return self
        def GetCurrentProject(self): return Obj("A")
        def GetVersionString(self): return "21.2.2.9"
        def GetVersion(self): return [21, 2, 2, 9, ""]
        def SaveProject(self):
            log = os.environ["FAKE_LOG"]
            with open(log, "a") as f:
                f.write("start\\n")
            time.sleep(float(os.environ.get("FAKE_SECONDS", "0")))
            with open(log, "a") as f:
                f.write("end\\n")
            return True

    def scriptapp(name): return Resolve()
''')
CLI = [sys.executable, "-m", "cli_anything.davinci_resolve", "--json"]


@pytest.fixture
def world(tmp_path):
    """Environment for subprocesses: the fake module comes first, so the real Resolve is out of reach."""
    modules = tmp_path / "api" / "Modules"
    modules.mkdir(parents=True)
    (modules / "DaVinciResolveScript.py").write_text(FAKE_MODULE)
    log = tmp_path / "log"
    env = {**os.environ, "RESOLVE_SCRIPT_API": str(tmp_path / "api"), "RESOLVE_SCRIPT_LIB": str(tmp_path / "none"),
           "PYTHONPATH": os.pathsep.join([str(modules), PACKAGE_ROOT]), "FAKE_LOG": str(log), "HOME": str(tmp_path)}

    class World:
        def start(self, *args, session=ME, **extra):
            return subprocess.Popen(CLI + list(args), env={**env, "CLAUDE_CODE_HOST_SESSION_ID": session, **extra},
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def finish(self, process):
            out, err = process.communicate(timeout=30)  # a deadlock shows up here
            return process.returncode, out, err

        def cli(self, *args, **kwargs):
            return self.finish(self.start(*args, **kwargs))

        def log(self):
            return log.read_text().split() if log.exists() else []

        def until(self, condition):
            end = time.time() + 15
            while not condition():
                assert time.time() < end, "timed out"
                time.sleep(0.05)

    return World()


def save(*before):
    return [*before, *CLI, "project", "save"]


class TestProcesses:
    def test_the_fake_is_what_subprocesses_load(self, world):
        code, out, _ = world.cli("project", "save")
        assert code == 0 and world.log() == ["start", "end"], out

    def test_of_two_sessions_at_once_only_one_passes(self, world):
        both = [world.start("project", "save", session=s, FAKE_SECONDS="2") for s in (ME, OTHER)]
        results = [world.finish(p) for p in both]
        assert sorted(code for code, _, _ in results) == [0, 1], results
        assert any("resolve_busy" in out for _, out, _ in results)
        assert world.log() == ["start", "end"]

    def test_one_session_queues_its_own_commands_and_the_wait_is_not_a_timeout(self, world):
        first = world.start("project", "save", FAKE_SECONDS="3")
        world.until(lambda: world.log() == ["start"])
        code, out, err = world.cli("--call-timeout", "2", "project", "save", FAKE_SECONDS="0")
        assert code == 0, (out, err)
        assert world.finish(first)[0] == 0 and world.log() == ["start", "end", "start", "end"]

    def test_a_killed_command_frees_the_lock(self, world):
        process = world.start("project", "save", FAKE_SECONDS="60")
        world.until(lambda: world.log() == ["start"])
        process.kill()
        world.finish(process)
        assert not turn._held(turn._lock_path())

    def test_turn_run_with_a_nested_command_does_not_deadlock(self, world):
        code, out, err = world.cli("turn", "run", "--task", "script", "--", *save())
        assert code == 0 and world.log() == ["start", "end"], (out, err)
        assert state()["task"] == "script" and not turn._held(turn._lock_path())

    def test_turn_run_inside_turn_run(self, world):
        code, out, err = world.cli("turn", "run", "--", *CLI, "turn", "run", "--", *save())
        assert code == 0 and world.log() == ["start", "end"], (out, err)

    def test_parallel_nested_commands_still_take_turns(self, world):
        script = ("import subprocess, sys\n"
                  f"both = [subprocess.Popen({save()!r}) for _ in range(2)]\n"
                  "sys.exit(max(p.wait() for p in both))")
        code, out, err = world.cli("turn", "run", "--", sys.executable, "-c", script, FAKE_SECONDS="1")
        assert code == 0 and world.log() == ["start", "end", "start", "end"], (out, err)

    def test_turn_run_blocks_other_sessions_and_passes_the_exit_code(self, world, tmp_path):
        flag = tmp_path / "go"
        script = f"import os, sys, time\nwhile not os.path.exists({str(flag)!r}): time.sleep(0.05)\nsys.exit(7)"
        holder = world.start("turn", "run", "--", sys.executable, "-c", script)
        world.until(lambda: turn._held(turn._lock_path()))
        code, out, _ = world.cli("project", "save", session=OTHER)
        assert code == 1 and "resolve_busy" in out
        flag.write_text("")
        assert world.finish(holder)[0] == 7

    def test_killing_the_wrapper_leaves_the_script_locked_in(self, world, tmp_path):
        flag, pid = tmp_path / "go", tmp_path / "pid"
        script = (f"import os, time\nopen({str(pid)!r}, 'w').write(str(os.getpid()))\n"
                  f"end = time.time() + 30\nwhile not os.path.exists({str(flag)!r}) and time.time() < end: time.sleep(0.05)")
        holder = world.start("turn", "run", "--", sys.executable, "-c", script)
        world.until(lambda: pid.exists() and pid.read_text())
        holder.send_signal(signal.SIGKILL)
        holder.wait(timeout=10)
        assert turn._held(turn._lock_path())
        flag.write_text("")
        world.until(lambda: not turn._held(turn._lock_path()))
        holder.communicate(timeout=10)

    def test_a_leftover_token_gives_no_rights(self, world):
        world.cli("turn", "take", session=OTHER)
        with open(turn._lock_path(), "w") as f:
            f.write("abc123")  # a finished run's token, lock free
        code, out, _ = world.cli("project", "save", RESOLVE_CLI_TURN_TOKEN="0:abc123")
        assert code == 1 and "resolve_busy" in out

    def test_turn_run_is_refused_without_the_turn(self, world, tmp_path):
        world.cli("turn", "take", session=OTHER)
        marker = tmp_path / "ran"
        code, out, _ = world.cli("turn", "run", "--", sys.executable, "-c", f"open({str(marker)!r}, 'w')")
        assert code == 1 and "resolve_busy" in out and not marker.exists()

    def test_a_terminated_wait_leaves_the_line(self, world):
        assert world.cli("turn", "take")[0] == 0
        process = world.start("turn", "wait", session=OTHER)
        world.until(lambda: state()["waiting"])
        process.terminate()
        world.finish(process)
        assert state()["waiting"] == []
