"""Agent ergonomics: `doctor`, `schema list|show`, and `--dry-run` on every command that changes things.

`--dry-run` is added here, once, to every command not listed in READ_ONLY (a new command is therefore
guarded by default). Commands that already have their own `--dry-run` (it checks real state, e.g.
color copy-grade) keep it. The generic preview only echoes the command and its parameters:
nothing is sent to Resolve and nothing is validated.
"""
import click

from cli_anything.davinci_resolve.core import doctor as core_doctor
from cli_anything.davinci_resolve.core import render
from cli_anything.davinci_resolve.utils import turn, versions

READ_ONLY = {
    "api describe", "api search", "analysis status", "analysis refresh-luts", "color export-lut", "color groups",
    "color nodes", "color versions", "item effects list", "effects search", "fusion comps", "fusion export-comp", "fusion get-input", "fusion inputs",
    "fusion tools", "item export-frame", "item markers", "item props", "item takes", "layout export", "layout list",
    "media clips", "media markers", "media metadata", "media props", "media transcript", "media tree",
    "project cd", "project databases", "project export", "project folders", "project get-setting", "project info",
    "project list", "render burnin-presets", "render busy", "render formats", "render jobs",
    "render preset-export", "render presets", "render wait", "settings get", "settings presets", "stills albums",
    "stills album-use", "stills export", "stills list", "storage ls", "storage reveal", "storage volumes",
    "subs check-voice", "subs generate-status", "subs list", "subs transcribe",
    "timeline dump", "timeline export", "timeline info", "timeline inout", "timeline items", "timeline list", "timeline playhead",
    "timeline set", "timeline tracks", "timeline versions", "marker list", "status", "launch", "repl", "doctor",
    "schema list", "schema show", "turn status", "turn wait", "render workstations", "render get-workstation", "timeline by-id", "item by-id",
    "compound info", "compound markers", "item loudness", "timeline audit-cuts", "fusion dump", "fusion bbox",
}


# The traffic light (utils/turn.py) sorts every command into one of four sets; a test fails if a new one is in none
# (at run time an unlisted command counts as a write). READ_ONLY above means "changes no project data".
# MOVES_UI: in READ_ONLY, but changes what is open or on screen for everybody, so it needs the turn.
MOVES_UI = {
    "analysis refresh-luts", "launch", "project cd", "storage reveal", "stills album-use", "timeline set",
}
# In READ_ONLY, but writing with some parameters: the turn is needed when the predicate is true.
CONDITIONAL = {
    "item props": lambda p: bool(p.get("sets")),
    "timeline inout": lambda p: p.get("mark_in") is not None or p.get("mark_out") is not None or bool(p.get("clear")),
    "timeline playhead": lambda p: p.get("timecode") is not None,
}
WRITES = {
    "analysis detect-cuts", "api call", "color apply-drx", "color copy-grade", "color group-add",
    "color group-assign", "color group-clips", "color group-delete", "color group-remove", "color node-set",
    "color reset", "color set-cdl", "color version-add", "color version-delete", "color version-load",
    "color version-rename", "compound marker-add", "compound open", "compound rename", "fusion add-comp",
    "fusion add-tool", "fusion connect", "fusion delete-comp", "fusion delete-tool", "fusion keyframe",
    "fusion load-comp", "fusion rename-comp", "fusion save-tool", "fusion set-input", "item ai", "item color",
    "item decompose", "item effects add", "item effects delete", "item effects enable", "item effects move",
    "item enable", "item fades", "item flags", "item marker-add", "item marker-delete", "item set-end",
    "item set-start", "item speed", "item take-add", "item take-delete", "item take-finalize", "item take-select",
    "keys redo", "keys undo", "layout delete", "layout import", "layout load", "layout save", "layout update",
    "marker add", "marker delete", "marker set-color", "media analyze", "media import", "media marker-add",
    "media marker-delete", "media new-bin", "media relink", "media rename-bin", "media replace", "media set-color",
    "media set-metadata", "media set-prop", "project archive", "project delete", "project import", "project mkdir",
    "project new", "project open", "project rename", "project reopen-last", "project rmdir", "project save",
    "project set-setting", "project use-database", "render add", "render burnin-load", "render delete",
    "render preset-delete", "render preset-import", "render preset-load", "render preset-save",
    "render set-workstation", "render start", "settings preset-apply", "settings preset-delete",
    "settings preset-save", "settings set", "stills album-create", "stills delete", "stills grab", "stills import",
    "storage import", "subs apply", "subs cleanup", "subs export-voice", "subs generate", "timeline add-track",
    "timeline add-transition", "timeline add-transitions", "timeline append", "timeline automix",
    "timeline copy-mix", "timeline cut", "timeline delete", "timeline delete-clips", "timeline delete-track",
    "timeline duplicate", "timeline flatten-multicam", "timeline frames", "timeline fusion-clip", "timeline import",
    "timeline insert", "timeline insert-gap", "timeline insert-title", "timeline move-items", "timeline new",
    "timeline remove-silence", "timeline rename", "timeline smart-reframe", "timeline snapshot",
    "timeline track-enable", "timeline track-lock", "timeline track-name",
}
TURN_COMMANDS = {"turn status", "turn take", "turn release", "turn wait", "turn watch", "turn run"}


def needs_turn(path, params):
    """Whether `path` run with `params` may only go ahead for the session that has the turn."""
    if path.startswith("keys "):
        return True  # even their --dry-run brings Resolve to the front and opens the Edit page
    if params.get("dry_run"):
        return False
    if path in MOVES_UI:
        return True
    if path in CONDITIONAL:
        return CONDITIONAL[path](params)
    return path not in READ_ONLY


def _walk(group, prefix=""):
    for name, cmd in sorted(group.commands.items()):
        if isinstance(cmd, click.Group):
            yield from _walk(cmd, f"{prefix}{name} ")
        else:
            yield f"{prefix}{name}", cmd


def _dry_run_callback(path, callback):
    def run(*args, dry_run=False, **kwargs):
        if not dry_run:
            return callback(*args, **kwargs)
        ctx = click.get_current_context()
        from cli_anything.davinci_resolve.davinci_resolve_cli import _emit
        _emit(ctx.find_root(), {"dry_run": True, "command": path, "params": ctx.params | {"dry_run": True},
                                "note": "preview only: nothing was sent to Resolve or validated"})
    run.__name__ = getattr(callback, "__name__", "run")
    return run


def _add_dry_run(cli):
    for path, cmd in _walk(cli):
        if path in READ_ONLY or any(p.name == "dry_run" for p in cmd.params):
            continue
        cmd.params.append(click.Option(["--dry-run"], is_flag=True, help="Preview the command, change nothing."))
        cmd.callback = _dry_run_callback(path, cmd.callback)


def _option_min(path, name):
    return versions.text(versions.OPTION_MIN_VERSIONS.get((path, name)))


def _describe(path, cmd):
    return {
        "command": path,
        "help": (cmd.help or "").strip(),
        "mutating": path not in READ_ONLY,
        "min_version": versions.text(versions.min_version(path)),
        "params": [
            {
                "name": p.name,
                "flags": list(p.opts) if isinstance(p, click.Option) else None,
                "kind": "option" if isinstance(p, click.Option) else "argument",
                "type": p.type.name,
                "required": p.required,
                "multiple": p.multiple or getattr(p, "nargs", 1) != 1,
                "default": p.default if isinstance(p.default, (str, int, float, bool)) else None,
                "choices": list(p.type.choices) if isinstance(p.type, click.Choice) else None,
                "help": getattr(p, "help", None),
                "min_version": _option_min(path, p.name),
            }
            for p in cmd.params if p.name != "help"
        ],
    }


def register(cli, run, emit):
    _add_dry_run(cli)  # before doctor/schema exist; they are read-only anyway

    @cli.command()
    @click.pass_context
    def doctor(ctx):
        """Check the scripting bridge, Resolve and the optional tools (ffmpeg, stable-ts). Exit 2 if Resolve is unreachable."""
        data = core_doctor.report()
        emit(ctx, data)
        ctx.exit(0 if data["ok"] else 2 if not data["reachable"] else 1)

    @cli.group()
    def schema():
        """Command discovery for agents: parameters of every command."""

    @schema.command("list")
    @click.pass_context
    def schema_list(ctx):
        """Every command with its one-line help and whether it changes anything."""
        emit(ctx, [{"command": p, "mutating": p not in READ_ONLY,
                    "min_version": versions.text(versions.min_version(p)), "help": (c.help or "").strip().split("\n")[0]}
                   for p, c in _walk(cli)])

    @schema.command("show")
    @click.argument("command", nargs=-1, required=True)
    @click.pass_context
    def schema_show(ctx, command):
        """Parameters (name, type, required, default, choices) of COMMAND, e.g. schema show timeline delete-clips."""
        wanted = " ".join(command)
        for path, cmd in _walk(cli):
            if path == wanted:
                return emit(ctx, _describe(path, cmd))
        raise click.UsageError(f"No command '{wanted}'. Use: schema list")

    render_group = cli.commands["render"]

    @render_group.command("wait")
    @click.argument("job_id")
    @click.option("--interval", type=float, default=2.0, show_default=True, help="Seconds between polls.")
    @click.option("--timeout", type=float, help="Give up after this many seconds (job keeps running).")
    @click.pass_context
    def render_wait(ctx, job_id, interval, timeout):
        """Block until render job JOB_ID completes; progress goes to stderr. Fails if the job fails."""
        def progress(status):
            click.echo(f"{status.get('JobStatus')} {status.get('CompletionPercentage', 0)}%", err=True)
            turn.touch()  # the render holds no command lock: polling is what keeps the turn alive
        run(ctx, render.wait, job_id, interval, timeout, progress)
