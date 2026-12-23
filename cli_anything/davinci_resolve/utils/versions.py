"""Which Resolve version is running, and what needs which version.

Every command is always registered (so --help, schema and doctor work with Resolve closed or hung);
the check happens when it runs, after connecting. Versions are int tuples compared with >=.

On this scripting bridge a missing method reads as None instead of raising AttributeError, so
`hasattr` is True for anything: use `callable(getattr(obj, name, None))` (see `has_method`).
"""
import re

from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError

V21_1 = (21, 1, 0)
V21_1_2 = (21, 1, 2)
V21_2 = (21, 2, 0)
V21_2_1 = (21, 2, 1)
V21_2_2 = (21, 2, 2)

# Whole commands: command path (or a group prefix) -> first Resolve version that has the API.
MIN_VERSIONS = {
    "effects search": V21_1_2,
    "item effects": V21_1_2,
    "timeline move-items": V21_1_2,
    "timeline add-transition": V21_1,
    "timeline add-transitions": V21_1,
    "timeline insert-gap": V21_1_2,
    "timeline flatten-multicam": V21_2,
    "timeline frames": V21_2,
    "render workstations": V21_2_1,
    "render get-workstation": V21_2_1,
    "render set-workstation": V21_2_1,
    "item set-start": V21_2_1,
    "item set-end": V21_2_1,
    "item decompose": V21_2_1,
    "item by-id": V21_2_1,
    "timeline by-id": V21_2_1,
    "media rename-bin": V21_2_1,
    "timeline remove-silence": V21_1_2,
    "item loudness": V21_1_2,
    "compound": V21_2_2,
}

# Options of commands that otherwise work everywhere: (command path, parameter name) -> version.
OPTION_MIN_VERSIONS = {
    ("render add", "at_source_resolution"): V21_2_1,
    ("render add", "disable_sizing_blanking"): V21_2_1,
    ("render add", "flat_pass"): V21_2_1,
    ("media props", "skip_empty"): V21_2_1,
    ("timeline import", "no_set_project_settings"): V21_2_1,
}


def text(version):
    return ".".join(map(str, version)) if version else None


def min_version(command):
    """Minimum version tuple of a whole command, or None when it runs on every version."""
    words = command.split()
    for end in range(len(words), 0, -1):
        found = MIN_VERSIONS.get(" ".join(words[:end]))
        if found:
            return found
    return None


def running_version(resolve):
    """(major, minor, patch) of the running app, or None if it cannot be read."""
    getter = getattr(resolve, "GetVersion", None)
    fields = getter() if callable(getter) else None
    numbers = []
    if isinstance(fields, (list, tuple)):
        for field in fields[:3]:
            if not isinstance(field, (int, float)):
                break
            numbers.append(int(field))
    if len(numbers) < 2:
        getter = getattr(resolve, "GetVersionString", None)
        string = getter() if callable(getter) else None
        match = re.match(r"\s*(\d+)\.(\d+)(?:\.(\d+))?", string) if isinstance(string, str) else None
        if not match:
            return None
        numbers = [int(g) for g in match.groups() if g is not None]
    return tuple((numbers + [0, 0])[:3])


def _unsupported(what, needed, running):
    return ResolveError(
        f"'{what}' needs DaVinci Resolve {text(needed)} or later; running {text(running) or 'an unreadable version'}",
        code="unsupported", hint=f"Update DaVinci Resolve to {text(needed)}+. Run: doctor", exit_code=1)


def require(resolve, needed, what):
    running = running_version(resolve)
    if running is None or running < needed:
        raise _unsupported(what, needed, running)


def check_command(resolve, command):
    needed = min_version(command)
    if needed:
        require(resolve, needed, command)


def require_option(resolve, command, param):
    require(resolve, OPTION_MIN_VERSIONS[(command, param)], f"{command} --{param.replace('_', '-')}")


def unavailable(resolve):
    """Commands and options the running version does not have."""
    running = running_version(resolve)
    rows = dict(MIN_VERSIONS)
    rows.update({f"{c} --{p.replace('_', '-')}": v for (c, p), v in OPTION_MIN_VERSIONS.items()})
    return [f"{name} (needs {text(v)})" for name, v in rows.items() if running is None or running < v]


def has_method(obj, name):
    return callable(getattr(obj, name, None))


def method(owners, name, what, needed=V21_2_1):
    """The first of `owners` (objects, None skipped) that really has method `name`, bound. Second guard
    behind the version table: a build that reports the version but lacks the call gives `unsupported`."""
    for owner in owners:
        if owner is not None and has_method(owner, name):
            return getattr(owner, name)
    raise ResolveError(f"'{what}': this Resolve has no method {name} (needs {text(needed)} or later)",
                       code="unsupported", hint="Run: doctor")
