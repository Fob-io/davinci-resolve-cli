"""The traffic light: several sessions share one Resolve, and only one of them at a time may change it.

Three files in the state folder (~/.cli-anything-davinci-resolve, or RESOLVE_CLI_STATE_DIR):

- command.lock  held (flock) while a command that needs the turn runs; the system frees it if the process dies.
                command.lock.1, .2, ... are the same for commands started from inside `turn run`.
- turn.json     who has the turn, who is waiting, and what each session last left open in Resolve.
- turn.lock     held for the few milliseconds it takes to read or rewrite turn.json.

Nothing here talks to Resolve except snapshot(), which is given an already connected object.
"""
import json
import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager

from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError

try:
    import fcntl
except ImportError:  # Windows: no flock, the traffic light is off
    fcntl = None

PROG = "cli-anything-davinci-resolve"
STATE_ENV = "RESOLVE_CLI_STATE_DIR"
TOKEN_ENV = "RESOLVE_CLI_TURN_TOKEN"  # "<depth>:<token>", set by `turn run` for the program it starts
SESSIONS_DIR = os.path.join("~", ".claude", "sessions")  # Claude Code's own files, read only for the session title
EXPIRY = 600          # seconds without a command before the turn is free
OFFER = 60            # seconds the first in line has to use a free turn
REFERENCE_TTL = 86400  # how long what a session left open is remembered
POLL = 0.2
# These open something on purpose: they are the way out of `moved_under_you`.
OPENS_PROJECT = {"project open", "project reopen-last", "project new"}
OPENS_TIMELINE = {"timeline set"}  # forgives a different timeline, never a different project


def enabled():
    return fcntl is not None and os.environ.get("RESOLVE_CLI_TURN", "").strip().lower() != "off"


# ---- files --------------------------------------------------------------------------
def state_dir():
    path = os.environ.get(STATE_ENV) or os.path.join("~", ".cli-anything-davinci-resolve")
    path = os.path.abspath(os.path.expanduser(path))
    os.makedirs(path, exist_ok=True)
    return path


def _lock_path(depth=0):
    return os.path.join(state_dir(), "command.lock" + (f".{depth}" if depth else ""))


def _open_lock(path):
    return os.open(path, os.O_RDWR | os.O_CREAT, 0o600)


def _try_lock(path):
    """The open, locked file descriptor, or None if somebody else holds the lock."""
    fd = _open_lock(path)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def _held(path):
    fd = _try_lock(path)
    if fd is None:
        return True
    os.close(fd)
    return False


@contextmanager
def _state(write=True):
    """turn.json under turn.lock, expiry applied. Saved at the end of the block unless it raises or `write` is off."""
    fd = _open_lock(os.path.join(state_dir(), "turn.lock"))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = _load()
        _settle(state, time.time())
        if write:  # before the block, which may raise: the start of a reservation must not be forgotten
            _save(state)
        yield state
        if write:
            _save(state)
    finally:
        os.close(fd)


def _load():
    path = os.path.join(state_dir(), "turn.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        if not isinstance(state, dict) or not isinstance(state.get("waiting", []), list) \
                or not isinstance(state.get("refs", {}), dict):
            raise ValueError("unexpected content")
    except FileNotFoundError:
        state = {}
    except (OSError, ValueError) as e:
        print(f"warning: {path} is unreadable ({e}): the turn is treated as free", file=sys.stderr)
        state = {}
    state.setdefault("waiting", [])
    state.setdefault("refs", {})
    return state


def _save(state):
    path = os.path.join(state_dir(), "turn.json")
    temp = f"{path}.{os.getpid()}.tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(temp, path)


# ---- who is who -----------------------------------------------------------------------
def _started(pid):
    """Start time of a process as `ps` prints it, or None. Fixed locale and zone: sessions must read it alike."""
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, timeout=5,
                             env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _alive(who):
    """False only when the session's process is surely gone (or its number now belongs to another process)."""
    pid = who.get("pid")
    if not pid:
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (OSError, ValueError, OverflowError):
        return True
    then = who.get("pid_started")
    now = _started(pid) if then else None
    return now is None or now == then


def _title(pid):
    try:
        with open(os.path.join(os.path.expanduser(SESSIONS_DIR), f"{int(pid)}.json"), encoding="utf-8") as f:
            name = json.load(f).get("name")
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return name if isinstance(name, str) and name else None


def identity():
    """The session this process belongs to. A session is many short processes: the key must outlive each of them."""
    env = os.environ
    claude_pid = env.get("CLAUDE_PID", "")
    claude_pid = int(claude_pid) if claude_pid.isdigit() else None
    host = env.get("CLAUDE_CODE_HOST_SESSION_ID")  # unlike CLAUDE_CODE_SESSION_ID it survives /clear
    if host or claude_pid:
        agent, holder, pid = "claude", host or f"claude-pid:{claude_pid}", claude_pid
    elif env.get("CODEX_THREAD_ID"):
        agent, holder, pid = "codex", f"codex:{env['CODEX_THREAD_ID']}", None
    else:
        pid = os.getsid(0)  # the shell that leads this terminal session
        try:
            tty = os.ttyname(0)
        except OSError:
            tty = None
        key = env.get("TERM_SESSION_ID") or tty or str(pid)
        agent, holder = "terminal", f"terminal:{key}"
    title = (_title(claude_pid) if claude_pid else None) or f"{agent} {holder.split(':')[-1][:14]}"
    return {"holder": holder, "agent": agent, "title": title, "pid": pid,
            "pid_started": _started(pid) if pid else None}


# ---- the rules ------------------------------------------------------------------------
def _free(state):
    state["holder"] = None
    state.pop("hold_until", None)


def _settle(state, now):
    """Apply expiry, drop dead or slow waiters, and offer a free turn to the first in line."""
    running = _held(_lock_path())
    holder = state.get("holder")
    if holder and not running:  # a turn never expires while its command is still running
        until = max(state.get("last_used", 0) + EXPIRY, state.get("hold_until") or 0)
        if now > until or not _alive(state):
            _free(state)
            holder = None
    queue = [w for w in state["waiting"] if w.get("holder") != holder and _alive(w)]
    if holder:
        for waiter in queue:
            waiter.pop("offered_at", None)
    elif not running:
        while queue and now - queue[0].get("offered_at", now) > OFFER:
            queue.pop(0)
        if queue:
            queue[0].setdefault("offered_at", now)
    state["waiting"] = queue
    state["refs"] = {k: v for k, v in state["refs"].items() if now - v.get("at", 0) < REFERENCE_TTL}


def _ago(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds} s" if seconds < 90 else f"{seconds // 60} min"


_HINT = f"Join the line with: {PROG} turn wait --task '...' (reading commands work meanwhile)"


def _claim(state, me):
    """Give the turn to `me`, or raise resolve_busy."""
    now = time.time()
    holder = state.get("holder")
    if holder and holder != me["holder"]:
        task = f" ({state['task']})" if state.get("task") else ""
        raise ResolveError(
            f"Resolve is in use by '{state.get('title')}'{task} for {_ago(now - state.get('since', now))}, "
            f"last command {_ago(now - state.get('last_used', now))} ago", code="resolve_busy", hint=_HINT)
    if not holder:
        queue = state["waiting"]
        if queue and queue[0].get("holder") != me["holder"]:
            raise ResolveError(f"Resolve is reserved for '{queue[0].get('title')}', next in line",
                               code="resolve_busy", hint=_HINT)
        state["since"] = now
        queued = next((w.get("task") for w in queue if w.get("holder") == me["holder"]), None)
        if queued or state.get("task_of") != me["holder"]:  # a turn that expired and comes back keeps its label
            state["task"], state["task_of"] = queued, me["holder"]
    state.update(me)
    state["last_used"] = now
    state["waiting"] = [w for w in state["waiting"] if w.get("holder") != me["holder"]]


# ---- what is open in Resolve ------------------------------------------------------------
def _named(obj):
    if obj is None:
        return None
    out = {}
    for key, method in (("id", "GetUniqueId"), ("name", "GetName")):
        get = getattr(obj, method, None)
        value = get() if callable(get) else None
        out[key] = value if isinstance(value, str) and value else None
    return out


def snapshot(resolve):
    """{"project": {id, name}, "timeline": {id, name}} as open right now, or None if it cannot be read."""
    try:
        project = resolve.GetProjectManager().GetCurrentProject()
        return {"project": _named(project), "timeline": _named(project.GetCurrentTimeline() if project else None)}
    except Exception:  # noqa: BLE001 - reading the reference must never break a command
        return None


def _differs(before, now):
    if before is None or now is None:
        return before is not now
    key = "id" if before.get("id") and now.get("id") else "name"
    return before.get(key) != now.get(key)


def check_moved(command, reference, now):
    """Raise moved_under_you if Resolve no longer shows what this session left open."""
    if not reference or not now or command in OPENS_PROJECT:
        return
    for kind in ("project", "timeline"):
        if kind == "timeline" and command in OPENS_TIMELINE:
            continue
        before, after = reference.get(kind), now.get(kind)
        if _differs(before, after):
            raise ResolveError(
                f"The current {kind} changed since this session's last command: it was "
                f"'{(before or {}).get('name')}', now '{(after or {}).get('name')}'. Nothing was done",
                code="moved_under_you",
                hint=f"Somebody else (the user, a script, another tool) switched it. Reopen yours with: {PROG} "
                     f"{'project open NAME' if kind == 'project' else 'timeline set NAME'}; or accept what is open "
                     "now with: turn take")


# ---- one command ----------------------------------------------------------------------
def _parent_depth():
    """Nesting depth of the `turn run` this process was started from, or None. The token alone is not enough:
    the lock it names must still be held, so a program left over from a finished run has no special right."""
    depth, _, token = os.environ.get(TOKEN_ENV, "").partition(":")
    if not token or not depth.isdigit():
        return None
    path = _lock_path(int(depth))
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            current = f.read()
    except OSError:
        return None
    return int(depth) if current == token and _held(path) else None


class Gate:
    """Around one command. With `needs_turn` it takes the turn and the command lock (waiting for another command of
    the same session to finish), otherwise it only renews the turn of a session that already has it."""

    def __init__(self, command, needs_turn=True):
        self.command, self.needs_turn = command, needs_turn
        self.fd = self.me = self.token = None
        self.depth, self.nested = 0, False

    def __enter__(self):
        if not enabled():
            return self
        if not self.needs_turn:
            touch()
            return self
        self.me = identity()
        parent = _parent_depth()
        if parent is not None:
            self.nested, self.depth = True, parent + 1
        while True:
            with _state() as state:
                if not self.nested:
                    _claim(state, self.me)
                self.fd = _try_lock(_lock_path(self.depth))
                if self.fd is not None:
                    self.token = secrets.token_hex(16)
                    os.ftruncate(self.fd, 0)
                    os.write(self.fd, self.token.encode())
                    return self
            time.sleep(POLL)

    def __exit__(self, *exc):
        if not enabled():
            return
        if self.fd is None:
            if not self.needs_turn:
                touch()
            return
        try:
            with _state() as state:
                if state.get("holder") and (self.nested or state["holder"] == self.me["holder"]):
                    state["last_used"] = time.time()  # the countdown starts when the command ends
        except OSError as e:  # the command itself is done: an error here would invite doing it twice
            print(f"warning: could not renew the turn: {e}", file=sys.stderr)
        finally:
            os.close(self.fd)  # not LOCK_UN: a program started by `turn run` may still share the lock
            self.fd = None

    def env(self):
        """Environment for a program started while holding this gate."""
        env = dict(os.environ)
        if self.fd is not None:
            env[TOKEN_ENV] = f"{self.depth}:{self.token}"
        return env

    def check(self, resolve):
        """Before a command that needs the turn. Skipped inside `turn run`, whose script may switch things itself."""
        if self.fd is None or self.nested:
            return
        now = snapshot(resolve)
        with _state(write=False) as state:
            reference = state["refs"].get(self.me["holder"])
        check_moved(self.command, reference, now)

    def remember(self, resolve, succeeded):
        """After the command: what is open now is the new reference. A failed command keeps the old one, so that
        whatever it left switched is noticed by the next write."""
        if self.fd is None or self.nested:
            return
        now = snapshot(resolve)
        if now is None:
            return
        try:
            with _state() as state:
                if succeeded or self.me["holder"] not in state["refs"]:
                    state["refs"][self.me["holder"]] = {**now, "at": time.time()}
        except OSError as e:  # the command itself is done: do not turn it into a failure
            print(f"warning: could not record what is open: {e}", file=sys.stderr)


def touch():
    """Renew the turn if this session has it. Never fails: reading commands must work whatever happens here."""
    if not enabled():
        return
    try:
        me = identity()
        with _state() as state:
            if state.get("holder") == me["holder"]:
                state.update(me)
                state["last_used"] = time.time()
    except OSError as e:  # e.g. a sandbox that may not write to the state folder
        print(f"warning: could not renew the turn: {e}", file=sys.stderr)


def waiting_for_me():
    """Who is waiting for the turn this session holds (empty otherwise)."""
    if not enabled():
        return []
    try:
        if not os.path.exists(os.path.join(state_dir(), "turn.json")):
            return []
        with _state(write=False) as state:
            if not state["waiting"] or state.get("holder") != identity()["holder"]:
                return []
            now = time.time()
            return [{"title": w["title"], "task": w["task"], "waiting_for": w["waiting_for"]} for w in _line(state, now)]
    except OSError:
        return []


# ---- the `turn` commands ---------------------------------------------------------------
def _line(state, now):
    """The queue as shown to everybody."""
    return [{"position": i, "ticket": w.get("ticket"), "title": w.get("title"), "agent": w.get("agent"),
             "task": w.get("task"), "waiting_for": _ago(now - w.get("since", now))}
            for i, w in enumerate(state["waiting"], 1)]


def status():
    if not enabled():
        return {"enabled": False, "note": "RESOLVE_CLI_TURN=off or no flock on this system: nothing is blocked"}
    me = identity()
    with _state(write=False) as state:
        running = _held(_lock_path())
        holder = state.get("holder")
        now = time.time()
        out = {"enabled": True, "free": not holder and not running, "yours": holder == me["holder"],
               "command_running": running, "holder": None, "waiting": _line(state, now),
               "you": {"title": me["title"], "agent": me["agent"]}}
        if holder:
            reference = state["refs"].get(holder) or {}
            out["holder"] = {
                "title": state.get("title"), "agent": state.get("agent"), "task": state.get("task"),
                "held_for": _ago(now - state.get("since", now)), "idle_for": _ago(now - state.get("last_used", now)),
                "frees_in": None if running else
                _ago(max(state.get("last_used", 0) + EXPIRY, state.get("hold_until") or 0) - now),
                "project": (reference.get("project") or {}).get("name"),
                "timeline": (reference.get("timeline") or {}).get("name"),
            }
    return out


def _clean(value):
    """Titles and tasks come from other sessions: no control characters on the user's terminal."""
    return "".join(c for c in str(value) if c.isprintable())


def render(data):
    """status() as the screen `turn watch` shows."""
    lines = ["GREEN ROOM - DaVinci Resolve", ""]
    if not data["enabled"]:
        return "\n".join(lines + [data["note"]])
    holder, line = data["holder"], data["waiting"]
    if holder:
        lines.append(f"\U0001F534 {_clean(holder['title'])}")
        if holder["task"]:
            lines.append(f"   {_clean(holder['task'])}")
        if holder["project"]:
            lines.append("   " + " / ".join(_clean(v) for v in (holder["project"], holder["timeline"]) if v))
        lines.append(f"   for {holder['held_for']}, last command {holder['idle_for']} ago")
    elif data["command_running"]:
        lines.append("\U0001F534 a command is still running")
    else:
        lines.append("\U0001F7E2 free" + (f", reserved for '{_clean(line[0]['title'])}'" if line else ""))
    lines.append("")
    if not line:
        lines.append("Nobody in line")
    for w in line:
        ticket = f"#{w['ticket']} " if w["ticket"] else ""
        task = f" - {_clean(w['task'])}" if w["task"] else ""
        lines.append(f"{w['position']}. {ticket}{_clean(w['title'])}{task} ({w['waiting_for']})")
    return "\n".join(lines)


def take(task=None, minutes=None):
    """Take the turn (or relabel it). Forgets what was open: the caller records it again."""
    me = identity()
    with _state() as state:
        _claim(state, me)
        if task is not None:
            state["task"] = task
        if minutes:
            state["hold_until"] = time.time() + minutes * 60
        state["refs"].pop(me["holder"], None)
        return {"turn": "yours", "task": state.get("task"), **({"held_for_minutes": minutes} if minutes else {})}


def label(task):
    """Name the job of the turn this session already has."""
    if not enabled():
        return
    me = identity()
    with _state() as state:
        if state.get("holder") == me["holder"]:
            state["task"] = task


def record(snap):
    """Store `snap` (from snapshot()) as what this session has open."""
    me = identity()
    with _state() as state:
        state["refs"][me["holder"]] = {**snap, "at": time.time()}


def release(force=False):
    me = identity()
    with _state() as state:
        holder = state.get("holder")
        queued = any(w.get("holder") == me["holder"] for w in state["waiting"])
        state["waiting"] = [w for w in state["waiting"] if w.get("holder") != me["holder"]]
        if queued and holder != me["holder"] and not force:
            return {"released": False, "left_line": True}
        if not holder:
            return {"released": False, "note": "the turn was already free"}
        if holder != me["holder"] and not force:
            raise ResolveError(f"The turn belongs to '{state.get('title')}', not to this session", code="resolve_busy",
                               hint="Only if the user asks for it: turn release --force --yes")
        title = state.get("title")
        _free(state)
        state["task_of"] = None
        _settle(state, time.time())
        return {"released": True, "was": title}


def _leave(holder):
    with _state() as state:
        state["waiting"] = [w for w in state["waiting"] if w.get("holder") != holder]


def wait(timeout=None, poll=1.0, task=None, joined=None):
    """Take a ticket, join the line and return when the turn is this session's to use. It is not taken here: the
    first command takes it, within OFFER seconds. `joined(ticket, position, holder_title)` is called once in line."""
    if not enabled():
        return {"your_turn": True, "enabled": False}
    me = identity()
    began = time.time()
    ticket = None
    created = False  # only the call that took the ticket may give it up
    try:
        while True:
            with _state() as state:
                if state.get("holder") == me["holder"]:
                    return {"your_turn": True, "note": "this session already has the turn"}
                mine = next((w for w in state["waiting"] if w.get("holder") == me["holder"]), None)
                if ticket is None:
                    if mine is None:
                        created = True
                        number = max((w.get("ticket") or 0 for w in state["waiting"]), default=0) + 1
                        mine = {**me, "since": began, "ticket": number}
                        state["waiting"].append(mine)
                    if task is not None:
                        mine["task"] = task
                    ticket = mine.get("ticket") or 0
                    _settle(state, time.time())
                    if joined:
                        holder = state.get("title") if state.get("holder") else None
                        joined(ticket, state["waiting"].index(mine) + 1, holder)
                elif mine is None:
                    raise ResolveError("This session is no longer in line", code="wait_cancelled",
                                       hint="Run turn wait again to take a new ticket")
                if not state.get("holder") and state["waiting"][0]["holder"] == me["holder"] \
                        and not _held(_lock_path()):
                    return {"your_turn": True, "ticket": ticket, "waited_seconds": int(time.time() - began),
                            "note": f"run a command (or turn take) within {OFFER} s, then open your project and timeline"}
            if timeout is not None and time.time() - began >= timeout:
                raise ResolveError(f"Still not this session's turn after {timeout:g} s", code="wait_timeout",
                                   hint="Run turn status to see who has it")
            time.sleep(poll)
    except (ResolveError, KeyboardInterrupt):
        if created:
            _leave(me["holder"])
        raise
