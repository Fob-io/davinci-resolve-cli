"""What the scripting API cannot do, done with the keyboard (macOS only): the one place that sends keys to Resolve.

Every key goes out only while Resolve really is the frontmost app. `automix` (edit.py) and `undo`/`redo` use it.
"""
import plistlib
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


def screen_locked():
    """Whether this Mac shows the lock screen. System Events still names the app underneath as frontmost then."""
    done = subprocess.run(["/usr/sbin/ioreg", "-n", "Root", "-d1", "-a"], capture_output=True, timeout=30)
    users = plistlib.loads(done.stdout).get("IOConsoleUsers", [])
    return any(u.get("CGSSessionScreenIsLocked") and u.get("kCGSSessionOnConsoleKey", True) for u in users)


def require_unlocked(what):
    if screen_locked():
        raise ResolveError(f"The screen is locked: {what} would type into the lock screen, no key was sent",
                           code="screen_locked", hint="Unlock the Mac and retry")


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
    require_unlocked("the key")
    for delay in ("0.7", "1.5"):  # the second try gives a slow window switch more time
        sent = osascript('tell application "DaVinci Resolve" to activate', f"delay {delay}",
                         'tell application "System Events"', 'if frontmost of process "Resolve" then',
                         key, 'return "sent"', "end if", "end tell")
        if sent == "sent":
            return
    raise ResolveError("Resolve did not come to the front: no key was sent", code="keys_failed")


def bring_to_front():
    """Resolve's menus only report their real state while it is the frontmost app."""
    osascript('tell application "DaVinci Resolve" to activate', "delay 0.7")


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


_HISTORY = ('tell application "System Events" to tell process "Resolve"',
            'set out to {}',
            'repeat with mi in (menu items of menu 1 of menu item "History" of menu 1 of menu bar item "Edit" of menu bar 1)',
            'set m to value of attribute "AXMenuItemMarkChar" of mi',
            'if m is missing value then set m to ""',
            'try', 'set n to name of mi', 'on error', 'set n to ""', 'end try',
            'if n is not missing value and n is not "" then set end of out to (m as text) & "|" & n',
            'end repeat', 'set AppleScript\'s text item delimiters to linefeed', 'return out as text', 'end tell')


def history():
    """Edit > History as [(action name, is_current)], newest first, or None if the menu cannot be read.
    The entry with the check mark is what Undo would take back; the one above it is what Redo would redo."""
    try:
        text = osascript(*_HISTORY)
    except ResolveError:
        return None
    rows = [line.partition("|") for line in text.splitlines() if "|" in line]
    rows = [(name, mark.strip() != "") for mark, _, name in rows if name != "Open History Window"]
    return rows or None


def next_action_name(action):
    """Name of the action the next undo/redo would touch ("Enable 1 item"), or None when unknown."""
    rows = history()
    if not rows:
        return None
    current = next((i for i, (_, marked) in enumerate(rows) if marked), None)
    if current is None:
        return None
    if action == "undo":
        return rows[current][0]
    return rows[current - 1][0] if current > 0 else None


def _possible(action, prefix):
    """(possible, label) for the next undo/redo. Edit > History is the authority (the checked entry is the current state:
    undo needs an older entry below it, redo a newer one above); the Edit menu entry only when History cannot be read.
    With neither readable nothing is sent: it would be pressing keys blind."""
    rows = history()
    current = next((i for i, (_, marked) in enumerate(rows or []) if marked), None)
    if rows and current is not None:
        if action == "undo":
            return current < len(rows) - 1, rows[current][0]
        return current > 0, rows[current - 1][0] if current > 0 else None
    entry = edit_menu_entry(prefix)
    if entry is None:
        raise ResolveError("Neither Edit > History nor the Edit menu can be read: no key was sent", code="menu_unreadable",
                           hint="Allow this terminal under System Settings > Privacy & Security > Accessibility")
    return entry[1], entry[0]


def _history(resolve, action, steps, dry_run):
    require_macos(action)
    if not 1 <= steps <= 50:
        raise ResolveError("--steps must be between 1 and 50", code="bad_steps")
    prefix, key = ("Undo", UNDO_KEY) if action == "undo" else ("Redo", REDO_KEY)
    if dialogs():
        raise ResolveError("A dialog is open in Resolve: close it and retry", code="dialog_open")
    page = resolve.GetCurrentPage()
    if page != "edit":  # Cmd+Z does nothing on the Deliver page, and the timeline is the Edit page's
        resolve.OpenPage("edit")
    try:
        return _history_run(resolve, action, prefix, key, steps, dry_run)
    finally:
        if page and page != "edit":
            resolve.OpenPage(page)


def _history_run(resolve, action, prefix, key, steps, dry_run):
    bring_to_front()
    possible, label = _possible(action, prefix)
    if not possible:
        raise ResolveError(f"Nothing to {action}", code="nothing_to_do")
    if dry_run:
        return {"dry_run": True, "action": action, "steps": steps, "next": label}
    done = []
    for _ in range(steps):
        possible, label = _possible(action, prefix)
        if not possible:
            break
        press(key)
        done.append(label)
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
    """Cmd+Z in Resolve, N times. Undoes anything on the stack, also actions made by hand in the UI; some changes made through
    the scripting API may not be on it. Read the timeline again afterwards."""
    return _history(resolve, "undo", steps, dry_run)


def redo(resolve, steps=1, dry_run=False):
    """Cmd+Shift+Z in Resolve, N times (same cautions as undo)."""
    return _history(resolve, "redo", steps, dry_run)
