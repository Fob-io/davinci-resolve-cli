"""What the scripting API cannot do, done with the keyboard (macOS only): the one place that sends keys to Resolve.

Every key goes out only while Resolve really is the frontmost app. `automix` (edit.py) and `undo`/`redo` use it.
"""
import subprocess
import sys
import time

from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError, current_timeline

AUTOMIX_KEY = 'keystroke "m" using control down'
RETURN_KEY = "key code 36"
UNDO_KEY = 'keystroke "z" using command down'
REDO_KEY = 'keystroke "z" using {command down, shift down}'


def require_macos(what):
    if sys.platform != "darwin":
        raise ResolveError(f"{what} drives the keyboard and works on macOS only", code="unsupported")


def osascript(*lines):
    done = subprocess.run(["osascript"] + [a for line in lines for a in ("-e", line)],
                          capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise ResolveError(f"osascript failed: {done.stderr.strip()}", code="keys_failed",
                           hint="Allow this terminal under System Settings > Privacy & Security > Accessibility")
    return done.stdout.strip()


def dialogs():
    """Resolve's open dialogs: they are the windows that are not standard windows."""
    return int(osascript('tell application "System Events" to tell process "Resolve" to '
                         'count (windows whose subrole is not "AXStandardWindow")'))


def press(key):
    """Send a key, only if Resolve really is in front: it must never land in another app."""
    sent = osascript('tell application "DaVinci Resolve" to activate', "delay 0.7",
                     'tell application "System Events"', 'if frontmost of process "Resolve" then',
                     key, 'return "sent"', "end if", "end tell")
    if sent != "sent":
        raise ResolveError("Resolve did not come to the front: no key was sent", code="keys_failed")


def wait(done, seconds):
    end = time.monotonic() + seconds
    while True:
        if done():
            return True
        if time.monotonic() > end:
            return False
        time.sleep(1)


def edit_menu_entry(prefix):
    """(title, enabled) of the Edit menu entry starting with `prefix` ("Undo"/"Redo"), or None if it cannot be read."""
    try:
        out = osascript('tell application "System Events" to tell process "Resolve" to get {name, enabled} of '
                        f'(first menu item of menu 1 of menu bar item "Edit" of menu bar 1 whose name starts with "{prefix}")')
    except ResolveError:
        return None
    title, _, enabled = out.rpartition(", ")
    return (title, enabled.strip() == "true") if title else None


def _history(resolve, action, steps, dry_run):
    require_macos(action)
    if not 1 <= steps <= 50:
        raise ResolveError("--steps must be between 1 and 50", code="bad_steps")
    prefix, key = ("Undo", UNDO_KEY) if action == "undo" else ("Redo", REDO_KEY)
    if dialogs():
        raise ResolveError("A dialog is open in Resolve: close it and retry", code="dialog_open")
    entry = edit_menu_entry(prefix)
    if entry is not None and not entry[1]:
        raise ResolveError(f"Nothing to {action}: the Edit menu entry '{entry[0]}' is disabled", code="nothing_to_do")
    if dry_run:
        return {"dry_run": True, "action": action, "steps": steps, "next": entry[0] if entry else None}
    done = []
    for _ in range(steps):
        entry = edit_menu_entry(prefix)
        if entry is not None and not entry[1]:
            break
        press(key)
        done.append(entry[0] if entry else prefix)
        time.sleep(0.3)
    if not done:
        raise ResolveError(f"Nothing to {action}", code="nothing_to_do")
    tl = current_timeline(resolve)  # everything read before the keys is stale: report the state now
    state = {"name": tl.GetName(), "start_frame": tl.GetStartFrame(), "end_frame": tl.GetEndFrame(),
             "items": {f"{kind}:{n}": len(tl.GetItemListInTrack(kind, n) or [])
                       for kind in ("video", "audio", "subtitle") for n in range(1, tl.GetTrackCount(kind) + 1)}}
    return {"action": action, "steps_done": len(done), "steps_asked": steps, "entries": done, "timeline": state,
            "note": "Read the timeline again: item numbers and frames read before are stale"}


def undo(resolve, steps=1, dry_run=False):
    """Cmd+Z in Resolve, N times. Undoes anything on the stack, also Fabio's manual actions; some changes made through
    the scripting API may not be on it. Read the timeline again afterwards."""
    return _history(resolve, "undo", steps, dry_run)


def redo(resolve, steps=1, dry_run=False):
    """Cmd+Shift+Z in Resolve, N times (same cautions as undo)."""
    return _history(resolve, "redo", steps, dry_run)
