"""Write the command block of skills/SKILL.md from the CLI itself (run it after changing a command)."""
from pathlib import Path

import click

from cli_anything.davinci_resolve.davinci_resolve_cli import cli

SKILL = Path(__file__).resolve().parent.parent / "cli_anything/davinci_resolve/skills/SKILL.md"
BEGIN, END = "<!-- commands:begin -->", "<!-- commands:end -->"
# Full signatures for everyday editing; the other groups are listed by name.
DETAILED = ("timeline", "marker", "media", "item", "render", "subs")


def signature(cmd, skip=()):
    parts = []
    for p in cmd.params:
        if p.name in skip:
            continue
        if isinstance(p, click.Argument):
            name = p.name.upper() + ("..." if p.nargs == -1 else "")
            parts.append(name if p.required else f"[{name}]")
        elif p.name not in ("help", "dry_run"):
            flag = p.opts[0]
            if not p.is_flag:
                flag += " " + ("|".join(map(str, p.type.choices)) if isinstance(p.type, click.Choice) else "X")
            parts.append(flag if p.required or p.name == "yes" else f"[{flag}]")
    return " ".join(parts)


def purpose(cmd):
    text = " ".join((cmd.help or "").split("\n\n")[0].split())
    text = text.split(". ")[0].rstrip(".")
    return text if len(text) <= 60 else text[:60].rsplit(" ", 1)[0] + "..."


def block():
    ctx = click.Context(cli)
    lines = []
    for group_name in cli.list_commands(ctx):
        group = cli.get_command(ctx, group_name)
        if not isinstance(group, click.Group):
            head = f"{group_name} {signature(group)}".strip()
            lines.append(f"- `{head}`: {purpose(group)}")
            continue
        sub = group.list_commands(ctx)
        if group_name not in DETAILED:
            lines.append(f"- `{group_name}`: {' '.join(sub)}")
            continue
        lines.append(f"\n### {group_name}")
        skip = ("timeline", "track", "item") if group_name == "item" else ()
        if skip:
            lines.append("All take `--item N [--track video:1] [--timeline NAME]` (`by-id`: `--timeline` only).")
        for name in sub:
            cmd = group.get_command(ctx, name)
            if isinstance(cmd, click.Group):
                lines.append(f"- `{name}`: {' '.join(cmd.list_commands(ctx))}")
                continue
            head = f"{name} {signature(cmd, skip)}".strip()
            lines.append(f"- `{head}`: {purpose(cmd)}")
    return "\n".join(lines).strip() + "\n"


def render(text):
    start, end = text.index(BEGIN) + len(BEGIN), text.index(END)
    return text[:start] + "\n" + block() + text[end:]


if __name__ == "__main__":
    SKILL.write_text(render(SKILL.read_text()))
