"""Timelines, track items, markers, interchange import/export."""
import math
import os
import re
import shlex
import time

from cli_anything.davinci_resolve.core.media import named_clips, only_clip
from cli_anything.davinci_resolve.utils import versions as gate  # `versions` is a function here
from cli_anything.davinci_resolve.utils.resolve_backend import (
    ResolveError, current_project, current_timeline,
)

MARKER_COLORS = (
    "Blue", "Cyan", "Green", "Yellow", "Red", "Pink", "Purple", "Fuchsia",
    "Rose", "Lavender", "Sky", "Mint", "Lemon", "Sand", "Cocoa", "Cream",
)


def _all(resolve):
    project = current_project(resolve)
    return [project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1)]


def find_timeline(project, name=None):
    """Timeline by name, or the current one when `name` is None."""
    if name is None:
        timeline = project.GetCurrentTimeline()
        if timeline is None:
            raise ResolveError("No current timeline. Pass --timeline NAME")
        return timeline
    for i in range(1, project.GetTimelineCount() + 1):
        if project.GetTimelineByIndex(i).GetName() == name:
            return project.GetTimelineByIndex(i)
    raise ResolveError(f"Timeline '{name}' not found")


TRACK_KINDS = ("video", "audio", "subtitle")
_TRACK_LETTERS = {"v": "video", "a": "audio", "s": "subtitle"}
_TRACK = re.compile(r"(?:(video|audio|subtitle|[vas])(?::?([1-9]\d*))?|([1-9]\d*))", re.IGNORECASE)


def parse_track(track, kinds=TRACK_KINDS, default_kind=None):
    """The one parser of track labels: 'video:2', 'V2' and 'video' (= video:1); a bare '2' only with `default_kind`.
    Returns (type, number) or raises bad_track."""
    match = _TRACK.fullmatch(str(track or "").strip())
    if match:
        word = (match[1] or default_kind or "").lower()
        kind = _TRACK_LETTERS.get(word, word)
        if kind in kinds:
            return kind, int(match[2] or match[3] or 1)
    raise ResolveError(f"Bad track '{track}': use {' or '.join(f'{k}:N' for k in kinds)}", code="bad_track")


def is_transition(item):
    return "TransitionType" in (item.GetProperty() or {})


BACKUP_DIR = os.path.join("~", ".cli-anything-davinci-resolve", "backups")


def backup_timeline(resolve, tl, path=None):
    """Write a .drt of the timeline (default folder BACKUP_DIR) and return its path; raises before anything is changed."""
    path = os.path.abspath(os.path.expanduser(path or os.path.join(
        BACKUP_DIR, f"{tl.GetName()}-{time.strftime('%Y%m%d-%H%M%S')}.drt".replace(os.sep, "_"))))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not tl.Export(path, resolve.EXPORT_DRT) or not os.path.exists(path):
        raise ResolveError(f"Backup to '{path}' failed: nothing was changed", code="backup_failed")
    return path


def restore_hint(path):
    return f"Restore with: timeline import {shlex.quote(path)}"


class AtFrame(int):
    """--item @FRAME: the item on the track that covers this timeline-relative frame (transitions never match),
    so the number does not depend on how many transitions the track holds."""


def find_item(project, timeline_name, track, index):
    """TimelineItem at 1-based position `index` on `track` ('video:1'), or covering frame `index` if an AtFrame."""
    if not track or index is None or (not index and not isinstance(index, AtFrame)):
        raise ResolveError("TimelineItem needs --track video:1 and --item N (1-based) or --item @FRAME")
    track_type, track_no = parse_track(track)
    tl = find_timeline(project, timeline_name)
    items = tl.GetItemListInTrack(track_type, track_no) or []
    if isinstance(index, AtFrame):
        frame = tl.GetStartFrame() + int(index)
        hits = [x for x in items if x.GetStart() <= frame < x.GetEnd() and not is_transition(x)]
        if not hits:
            raise ResolveError(f"No item on {track} covers frame {int(index)}", code="no_item")
        return hits[0]
    if not 1 <= index <= len(items):
        raise ResolveError(f"Track {track} has {len(items)} items, no item {index}")
    return items[index - 1]


def list_timelines(resolve):
    current = current_project(resolve).GetCurrentTimeline()
    rows = []
    for t in _all(resolve):
        row = {"name": t.GetName(), "current": bool(current and t.GetName() == current.GetName()),
               "start_frame": t.GetStartFrame(), "end_frame": t.GetEndFrame()}
        row["duration_frames"] = (row["end_frame"] - row["start_frame"]) if None not in (row["start_frame"], row["end_frame"]) else None
        row["fps"] = t.GetSetting("timelineFrameRate")
        rows.append(row)
    return rows


MISMATCH = ("none", "scaleToFit", "scaleToCrop", "stretch")


def create(resolve, name, width=None, height=None, fps=None, mismatch=None):
    """Empty timeline. With width/height/fps/mismatch it gets its own settings (useCustomSettings) instead of the project's."""
    if name in [t.GetName() for t in _all(resolve)]:
        raise ResolveError(f"Timeline '{name}' already exists")
    if (width is None) != (height is None):
        raise ResolveError("Pass --width and --height together", code="bad_size")
    if mismatch is not None and mismatch not in MISMATCH:
        raise ResolveError(f"--mismatch must be one of {list(MISMATCH)}", code="bad_mismatch")
    pool = current_project(resolve).GetMediaPool()
    tl = pool.CreateEmptyTimeline(name)
    if tl is None:
        raise ResolveError(f"CreateEmptyTimeline('{name}') failed")
    settings = {}
    if width is not None:
        settings.update(timelineResolutionWidth=str(width), timelineResolutionHeight=str(height))
    if fps is not None:
        settings["timelineFrameRate"] = f"{fps:g}"  # "25", not "25.0"
    if mismatch is not None:
        settings["timelineInputResMismatchBehavior"] = mismatch
    if settings:
        failed = [k for k, v in {"useCustomSettings": "1", **settings}.items() if not tl.SetSetting(k, v)]
        if failed:
            removed = pool.DeleteTimelines([tl])
            raise ResolveError(f"Resolve refused these settings: {failed}. The empty timeline '{name}' "
                               + ("was removed again" if removed else "is still there: delete it"), code="settings_failed")
    return {"timeline": name, **({"settings": settings} if settings else {})}


def set_current(resolve, name):
    match = [t for t in _all(resolve) if t.GetName() == name]
    if not match:
        raise ResolveError(f"Timeline '{name}' not found")
    if not current_project(resolve).SetCurrentTimeline(match[0]):
        raise ResolveError(f"SetCurrentTimeline('{name}') failed")
    return {"timeline": name}


def info(resolve):
    tl = current_timeline(resolve)
    return {
        "name": tl.GetName(),
        "start_frame": tl.GetStartFrame(),
        "end_frame": tl.GetEndFrame(),
        "start_timecode": tl.GetStartTimecode(),
        "fps": float(tl.GetSetting("timelineFrameRate")),
        "video_tracks": tl.GetTrackCount("video"),
        "audio_tracks": tl.GetTrackCount("audio"),
        "subtitle_tracks": tl.GetTrackCount("subtitle"),
        "mark_in_out": tl.GetMarkInOut() or {},
    }


def mark_in_out(resolve, mark_in=None, mark_out=None, clear=False):
    """Read (no args), set (frames relative to timeline start) or clear the In/Out range."""
    tl = current_timeline(resolve)
    if clear:
        tl.ClearMarkInOut()
    elif mark_in is not None or mark_out is not None:
        if mark_in is None or mark_out is None:
            raise ResolveError("Pass both IN and OUT")
        if not tl.SetMarkInOut(mark_in, mark_out):
            raise ResolveError(f"SetMarkInOut({mark_in}, {mark_out}) failed")
    return {"mark_in_out": tl.GetMarkInOut() or {}}


def tracks(resolve):
    tl = current_timeline(resolve)
    return [
        {"type": t, "index": i, "name": tl.GetTrackName(t, i), "enabled": tl.GetIsTrackEnabled(t, i), "locked": tl.GetIsTrackLocked(t, i)}
        for t in ("video", "audio", "subtitle") for i in range(1, tl.GetTrackCount(t) + 1)
    ]


def add_track(resolve, track_type):
    tl = current_timeline(resolve)
    if not tl.AddTrack(track_type):
        raise ResolveError(f"AddTrack('{track_type}') failed")
    return {"type": track_type, "count": tl.GetTrackCount(track_type)}


def set_track_state(resolve, tl, track_type, index, enabled):
    """SetTrackEnable with read-back. Resolve ignores enabling a track (not disabling) unless the Edit page is
    open, so on another page the Edit page is opened for the write and the original page restored."""
    tl.SetTrackEnable(track_type, index, enabled)
    if tl.GetIsTrackEnabled(track_type, index) == enabled:
        return
    page = resolve.GetCurrentPage()
    if page != "edit":
        resolve.OpenPage("edit")
        try:
            for _ in range(4):  # the Edit page loads asynchronously
                time.sleep(1)
                tl.SetTrackEnable(track_type, index, enabled)
                if tl.GetIsTrackEnabled(track_type, index) == enabled:
                    return
        finally:
            if page:
                resolve.OpenPage(page)
    raise ResolveError(f"SetTrackEnable({track_type}:{index}, {enabled}) was ignored (current page: {page})",
                       code="track_enable_ignored", hint="Open the Edit page in Resolve and retry")


def set_track_enabled(resolve, track_type, index, enabled):
    set_track_state(resolve, current_timeline(resolve), track_type, index, enabled)
    return {"type": track_type, "index": index, "enabled": enabled}


_MEDIA_KINDS = {"still": "still", "fusion": "fusion_clip", "compound": "compound", "timeline": "nested_timeline"}
_TEXT_TOOLS = ("TextPlus", "Text3D")
_TRANSITION_WORDS = ("dissolve", "dip to", "push", "slide", "wipe", "iris", "fade", "smooth cut", "band", "barn", "clock",
                     "cross", "blur", "zoom", "spin", "flip", "mosaic", "page", "radial", "split")


def _text_of(item):
    """StyledText of a Text+/Text3D title, else None (a Fusion comp that cannot be read gives None, never an error)."""
    try:
        comp = item.GetFusionCompByIndex(1)
        for tool in (comp.GetToolList() or {}).values():
            if (tool.GetAttrs() or {}).get("TOOLS_RegID") in _TEXT_TOOLS:
                return tool.GetInput("StyledText")
    except Exception:
        pass
    return None


def _kind(item, track_type, neighbours):
    """What a timeline item is: clip, still, compound, fusion_clip, nested_timeline, title, generator,
    adjustment, transition or subtitle. Older versions do not report TransitionType: there a transition is told
    from a generator by overlap with the neighbouring items, then by name."""
    if track_type == "subtitle":
        return "subtitle"
    source = item.GetMediaPoolItem()
    if source:
        media_type = (source.GetClipProperty("Type") or "").lower()
        return next((k for w, k in _MEDIA_KINDS.items() if w in media_type), "clip")
    if is_transition(item):
        return "transition"
    name = (item.GetName() or "").lower()
    if "adjustment" in name:
        return "adjustment"
    if item.GetFusionCompCount():
        return "title" if _text_of(item) is not None else "generator"
    start, end = item.GetStart(), item.GetEnd()
    if any(o.GetStart() < end and o.GetEnd() > start for o in neighbours if o is not item):
        return "transition"
    return "transition" if any(w in name for w in _TRANSITION_WORDS) else "generator"


def _item_row(item, full, track_type="video", neighbours=(), text=False, base=0):
    start, end = item.GetStart(), item.GetEnd()
    duration = item.GetDuration()
    row = {"name": item.GetName(), "kind": _kind(item, track_type, neighbours), "start": start, "end": end,
           "rel_start": start - base if start is not None else None,
           "duration": duration if duration is not None else (end - start if None not in (start, end) else None)}
    if row["kind"] == "subtitle":
        row["text"] = row["name"]
    elif text and row["kind"] == "title":
        row["text"] = _text_of(item)
    if full:
        source = item.GetMediaPoolItem()
        row.update(
            source=source.GetName() if source else None,
            left_offset=item.GetLeftOffset(),
            right_offset=item.GetRightOffset(),
            source_start=item.GetSourceStartFrame(),
            source_end=item.GetSourceEndFrame(),
            enabled=item.GetClipEnabled(),
        )
    return row


def _track_rows(tl, track_type, track, full, text):
    listed = tl.GetItemListInTrack(track_type, track) or []
    base = tl.GetStartFrame() or 0
    return [_item_row(i, full, track_type, listed, text, base) for i in listed]


def items(resolve, track_type=None, track=1, full=False, text=False, timeline_name=None):
    """`track` is a number of type `track_type` (default video) or a label like "audio:1"."""
    kind, track = parse_track(track, default_kind=track_type or "video")
    if track_type not in (None, kind):
        raise ResolveError(f"--type {track_type} and --track {kind}:{track} disagree: pass only the track", code="bad_track")
    track_type = kind
    tl = find_timeline(current_project(resolve), timeline_name) if timeline_name else current_timeline(resolve)
    if not 1 <= track <= tl.GetTrackCount(track_type):
        raise ResolveError(f"No {track_type} track {track}")
    return _track_rows(tl, track_type, track, full, text)


def dump(resolve, timeline_name=None, every=False, text=True, markers=True):
    """Whole structure in one call: per timeline its tracks with items (kind, start, duration, title text) and markers.
    Works on non-current timelines without switching to them."""
    project = current_project(resolve)
    if every:
        timelines = _all(resolve)
    else:
        timelines = [find_timeline(project, timeline_name) if timeline_name else current_timeline(resolve)]
    current = project.GetCurrentTimeline()
    out = []
    for tl in timelines:
        row = {"name": tl.GetName(), "current": bool(current and tl.GetName() == current.GetName()),
               "fps": tl.GetSetting("timelineFrameRate"), "start_frame": tl.GetStartFrame(), "end_frame": tl.GetEndFrame(),
               "start_timecode": tl.GetStartTimecode(), "tracks": []}
        for track_type in ("video", "audio", "subtitle"):
            for index in range(1, tl.GetTrackCount(track_type) + 1):
                row["tracks"].append({"type": track_type, "index": index, "name": tl.GetTrackName(track_type, index),
                                      "enabled": tl.GetIsTrackEnabled(track_type, index),
                                      "locked": tl.GetIsTrackLocked(track_type, index),
                                      "items": _track_rows(tl, track_type, index, False, text)})
        if markers:
            row["markers"] = [{"frame": f, **m} for f, m in sorted((tl.GetMarkers() or {}).items())]
        out.append(row)
    return {"project": project.GetName(), "width": project.GetSetting("timelineResolutionWidth"),
            "height": project.GetSetting("timelineResolutionHeight"), "timelines": out}


def playhead(resolve, timecode=None):
    """Read the playhead timecode, or move it when `timecode` is given.

    Resolve returns True even for impossible values (it normalizes 99:99:99:99 to some
    other time), so the result is read back and the old position restored on mismatch.
    """
    tl = current_timeline(resolve)
    if timecode is not None:
        before = tl.GetCurrentTimecode()
        ok = tl.SetCurrentTimecode(timecode)
        after = tl.GetCurrentTimecode()
        if not ok or after.replace(";", ":") != timecode.replace(";", ":"):
            tl.SetCurrentTimecode(before)
            raise ResolveError(
                f"Cannot move playhead to '{timecode}' (Resolve gave '{after}': outside the timeline or invalid). "
                f"Playhead restored to {before}"
            )
    return {"timecode": tl.GetCurrentTimecode()}


def export(resolve, path, fmt):
    tl = current_timeline(resolve)
    const = getattr(resolve, f"EXPORT_{fmt.upper()}", None)
    if const is None:
        available = sorted(a[7:].lower() for a in dir(resolve) if a.startswith("EXPORT_") and a[7:].isupper())
        raise ResolveError(f"Unknown format '{fmt}'. Available: {available}")
    path = os.path.abspath(os.path.expanduser(path))
    if not tl.Export(path, const) or not os.path.exists(path):
        raise ResolveError(f"Export to '{path}' failed: no file was written")
    return {"exported": path, "format": fmt}


def import_file(resolve, path, name=None, no_set_project_settings=False):
    """MediaPool.ImportTimelineFromFile. On 21.2.1+ Resolve adapts the project settings to the timeline unless opted out."""
    options = {}
    if no_set_project_settings:
        gate.require_option(resolve, "timeline import", "no_set_project_settings")
        options["setProjectSettings"] = False
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        raise ResolveError(f"Timeline file not found: {path}")
    if os.path.isdir(path):  # Resolve exports FCPXML as a folder holding Info.fcpxml
        inner = os.path.join(path, "Info.fcpxml")
        if not os.path.isfile(inner):
            raise ResolveError(f"'{path}' is a folder, not a timeline file")
        path = inner
    if name:
        if path.lower().endswith(".drt"):
            raise ResolveError("--name is not valid for a .drt import")
        options["timelineName"] = name
    pool = current_project(resolve).GetMediaPool()
    full = os.path.abspath(path)
    made = pool.ImportTimelineFromFile(full, options) if options else pool.ImportTimelineFromFile(full)
    if made is None:
        raise ResolveError(f"ImportTimelineFromFile('{full}') failed (unsupported file, or name already used?)",
                           code="import_failed")
    return {"imported": made.GetName(), "from": full}


def timeline_row(tl):
    return {"id": tl.GetUniqueId(), "name": tl.GetName(), "start_frame": tl.GetStartFrame(), "end_frame": tl.GetEndFrame()}


def by_id(resolve, unique_id):
    project = current_project(resolve)
    # owning class not confirmed (probably Project)
    get = gate.method([project, project.GetMediaPool(), resolve], "GetTimelineFromUniqueId", "timeline by-id")
    found = get(unique_id)
    if found is None:
        raise ResolveError(f"No timeline with unique ID '{unique_id}'", code="not_found")
    return timeline_row(found)


def items_by_id(resolve, unique_ids, timeline=None):
    project = current_project(resolve)
    tl = find_timeline(project, timeline) if timeline else project.GetCurrentTimeline()
    # owning class not confirmed (probably Timeline)
    get = gate.method([tl, project, project.GetMediaPool(), resolve], "GetItemsByUniqueIds", "item by-id")
    found = get(list(unique_ids))
    if isinstance(found, dict):
        found = found.values()
    items = [x for x in found or [] if x is not None]
    if not items:
        raise ResolveError(f"No item with unique ID {list(unique_ids)}", code="not_found")
    rows = [{"id": x.GetUniqueId(), "name": x.GetName(), "track": ":".join(map(str, x.GetTrackTypeAndIndex() or [])) or None,
             "start": x.GetStart(), "end": x.GetEnd()} for x in items]
    return {"items": rows, "missing": [i for i in unique_ids if i not in {r["id"] for r in rows}]}


def list_markers(resolve):
    markers = current_timeline(resolve).GetMarkers() or {}
    return [{"frame": f, **m} for f, m in sorted(markers.items())]


def add_marker(resolve, frame, color, name, note="", duration=1, shift=False, custom_data=""):
    """With `shift`, an occupied frame moves the marker to the next free one instead of failing."""
    if color not in MARKER_COLORS:
        raise ResolveError(f"Invalid color '{color}'. Valid: {list(MARKER_COLORS)}")
    name = name or "Marker"  # Resolve 21.2.2 refuses a marker without a name
    tl = current_timeline(resolve)
    if shift:
        taken = tl.GetMarkers() or {}
        while frame in taken:
            frame += 1
    if not tl.AddMarker(frame, color, name, note, duration, custom_data):
        raise ResolveError(f"AddMarker at frame {frame} failed (marker already there?)")
    return {"frame": frame, "color": color, "name": name}


def set_marker_color(resolve, frame, color):
    """The API cannot recolor a marker: delete it and add it back, restoring the original if that fails."""
    if color not in MARKER_COLORS:
        raise ResolveError(f"Invalid color '{color}'. Valid: {list(MARKER_COLORS)}")
    tl = current_timeline(resolve)
    old = (tl.GetMarkers() or {}).get(frame)
    if old is None:
        raise ResolveError(f"No marker at frame {frame}")
    rest = (old.get("name", ""), old.get("note", ""), int(old.get("duration", 1)), old.get("customData", ""))
    if not tl.DeleteMarkerAtFrame(frame):
        raise ResolveError(f"DeleteMarkerAtFrame({frame}) failed")
    if not tl.AddMarker(frame, color, *rest):
        if tl.AddMarker(frame, old["color"], *rest):
            raise ResolveError(f"AddMarker in {color} failed at frame {frame}; original restored")
        raise ResolveError(f"Marker at frame {frame} LOST, re-add it: color={old['color']} "
                           f"name, note, duration, customData={rest!r}")
    return {"frame": frame, "color": color, "was": old["color"]}


def _rows(tl):
    """{(track type, index): items} of every track."""
    return {(kind, n): list(tl.GetItemListInTrack(kind, n) or [])
            for kind in ("video", "audio", "subtitle") for n in range(1, tl.GetTrackCount(kind) + 1)}


def _at(rows, where, start):
    return next((x for x in rows.get(where, []) if x.GetStart() == start), None)


def move_items(resolve, track, items, to, to_track=None, timeline_name=None):
    """Move items so the leftmost lands on frame `to` (units of GetStart), linked items following.

    Timeline.MoveItems has lost and shuffled clips when given whole groups, so each item moves alone:
    first parked past the end of the timeline, then to its place, checked after every move.
    """
    project = current_project(resolve)
    tl = find_timeline(project, timeline_name)
    move = gate.method([tl], "MoveItems", "timeline move-items")
    chosen = [find_item(project, timeline_name, track, n) for n in items]
    wanted = {x.GetUniqueId() for x in chosen}
    linked = {y.GetUniqueId() for x in chosen for y in (x.GetLinkedItems() or [])}
    kind, index = parse_track(track)
    if to_track is not None:
        _, to_track = parse_track(to_track, (kind,), kind)
        if to_track > tl.GetTrackCount(kind):
            raise ResolveError(f"No track {kind}:{to_track} (add it with 'timeline add-track')", code="bad_track")
    delta = to - min(x.GetStart() for x in chosen)

    rows = _rows(tl)
    group = []  # (track now, start now, length, track wanted)
    for where, row in rows.items():
        for x in row:
            if x.GetUniqueId() in wanted | linked:
                start = x.GetStart()
                target = (kind, to_track) if to_track and x.GetUniqueId() in wanted else where
                group.append((where, start, x.GetEnd() - start, target))
    base = tl.GetStartFrame()
    early = min(start + delta for _, start, _, _ in group)
    if early < base:
        raise ResolveError(f"An item would land on frame {early:g}, before the timeline start ({base})", code="bad_range",
                           hint="--to is absolute, like 'start' in timeline items (not rel_start)")
    moving = wanted | linked
    for where, start, length, target in group:
        for other in rows.get(target, []):
            if other.GetUniqueId() not in moving and other.GetStart() < start + delta + length and other.GetEnd() > start + delta:
                raise ResolveError(f"Destination is taken: {target[0]}:{target[1]} '{other.GetName()}' "
                                   f"({other.GetStart():g}-{other.GetEnd():g})", code="would_overwrite")

    total = sum(map(len, rows.values()))
    first = min(start for _, start, _, _ in group)
    park = max([tl.GetEndFrame()] + [start + delta + length for _, start, length, _ in group]) + 1000  # clear of both ends
    steps = [(where, start, where, park + start - first) for where, start, _, _ in group]
    steps += [(where, park + start - first, target, start + delta) for where, start, _, target in group]
    for done, (where, start, target, frame) in enumerate(steps):
        item = _at(_rows(tl), where, start)
        position = {"startFrame": frame}
        if target != where:
            position["trackIndex"] = target[1]
        ok = item is not None and move([item], position, False)
        after = _rows(tl)
        if not ok or _at(after, target, frame) is None or sum(map(len, after.values())) != total:
            raise ResolveError(
                f"Move stopped after {done} of {len(steps)} steps ({where[0]}:{where[1]} {start:g} -> "
                f"{target[0]}:{target[1]} {frame:g}); {sum(map(len, after.values()))} items, expected {total}. "
                f"Parked items start at frame {park:g}: check with 'timeline dump' before doing anything else")
    return {"moved": len(group), "offset": delta, "track": f"{kind}:{to_track or index}"}


def insert_gap(resolve, at, frames, exclude=(), timeline_name=None, yes=False, backup=None):
    """Open `frames` of empty space at timeline-relative frame `at`: every item starting at or after it moves right,
    last first, one MoveItems each, the clip count checked after every move. Markers at or after `at` follow.
    Tracks in `exclude` (e.g. a music track "audio:3") stay put. Transitions move with their clips (they are not moved
    on their own) and a lost one is reported at the end. Nothing may cross `at`: cut there first. A .drt comes first."""
    if not yes:
        raise ResolveError("insert-gap moves most of the timeline. Re-run with --yes to confirm")
    if frames < 1 or at < 0:
        raise ResolveError("--at must be >= 0 and --frames >= 1", code="bad_range")
    project = current_project(resolve)
    tl = find_timeline(project, timeline_name)
    move = gate.method([tl], "MoveItems", "timeline insert-gap", gate.V21_1_2)
    everything = _rows(tl)
    skip = {parse_track(label) for label in exclude}
    unknown = [f"{t}:{n}" for t, n in sorted(skip) if (t, n) not in everything]
    if unknown:
        raise ResolveError(f"--exclude names tracks the timeline does not have: {unknown}", code="bad_track")
    base = tl.GetStartFrame()
    point = base + at
    rows = {where: row for where, row in everything.items() if where not in skip}
    locked = [f"{t}:{n}" for (t, n) in rows if tl.GetIsTrackLocked(t, n)]
    if locked:
        raise ResolveError(f"Locked tracks cannot move: {locked}", code="track_locked")
    crossing = [f"{t}:{n} '{x.GetName()}'" for (t, n), row in rows.items() for x in row
                if x.GetStart() < point < x.GetEnd() and not is_transition(x)]
    if crossing:
        raise ResolveError(f"These items cross frame {at}: {crossing}. Cut there first", code="item_crosses")

    def count(now):
        """(clips, transitions). A move may drop a crossfade: that is reported, it must not stop the shift halfway."""
        fades = sum(is_transition(x) for row in now.values() for x in row)
        return sum(map(len, now.values())) - fades, fades

    # subtitles first: if Resolve refuses to move them, it does so before any clip has moved
    todo = sorted(((x.GetStart(), where, x) for where, row in rows.items() for x in row
                   if x.GetStart() >= point and not is_transition(x)), key=lambda t: (t[1][0] != "subtitle", -t[0]))
    markers = tl.GetMarkers() or {}
    clips, transitions = count(everything)
    path = backup_timeline(resolve, tl, backup)
    hint = restore_hint(path)
    moved = 0
    for start, where, item in todo:
        goal = start + frames
        current = item.GetStart()
        if current == goal:  # a linked partner that followed an earlier move
            moved += 1
            continue
        if current != start or not move([item], {"startFrame": goal}, False):
            raise ResolveError(f"Move stopped after {moved} of {len(todo)} items at {where[0]}:{where[1]} frame {start - base:g}: "
                               f"check with 'timeline dump' before anything else. {hint}", code="move_failed", hint=hint)
        now, _ = count(_rows(tl))
        if now != clips or item.GetStart() != goal:
            raise ResolveError(f"After moving {where[0]}:{where[1]} frame {start - base:g} the timeline has "
                               f"{now} clips, expected {clips}. {hint}", code="count_changed", hint=hint)
        moved += 1
    _, now_transitions = count(_rows(tl))
    result = {"moved": moved, "gap": {"at": at, "frames": frames}, "excluded": sorted(f"{t}:{n}" for t, n in skip), "backup": path}
    if now_transitions != transitions:
        result["warning"] = f"Transitions: {transitions} before, {now_transitions} now: check the audio crossfades"
    shifted = {(f + frames if f >= at else f): m for f, m in markers.items()}
    if shifted != markers:
        _restore_markers(tl, shifted)
        result["markers_moved"] = sum(f >= at for f in markers)
    return result


def delete_marker(resolve, frame=None, name=None):
    """Delete the marker at `frame`, or every marker called `name` (other markers stay)."""
    if (frame is None) == (name is None):
        raise ResolveError("Pass exactly one of FRAME or --name")
    tl = current_timeline(resolve)
    if frame is not None:
        if not tl.DeleteMarkerAtFrame(frame):
            raise ResolveError(f"No marker at frame {frame}")
        return {"deleted": [frame]}
    frames = [f for f, m in (tl.GetMarkers() or {}).items() if m.get("name") == name]
    gone = [f for f in frames if tl.DeleteMarkerAtFrame(f)]
    if len(gone) != len(frames):
        raise ResolveError(f"Deleted {gone}, failed on {sorted(set(frames) - set(gone))}")
    return {"deleted": sorted(gone)}


_RELOAD_HINT = "If Resolve shows a 'project was modified, reload' dialog, close it and retry. Run: doctor"
_DURATION_RETRY = (0, 1, -1, 2, -2, 3, -3, 4, -4)  # AppendToTimeline can be 1-2 frames off when the clip fps differs from the timeline's


def append_clip(resolve, clip_name, track=None, start=None, end=None, frames=None, at=None, kind=None, timeline=None,
                bin_path=None):
    """Append a media-pool clip (searched in all bins, or only in `bin_path`) to a timeline.

    start/end: source frames (end inclusive). frames: exact length on the timeline (end is derived from it
    and retried when the clip fps differs from the timeline's). at: timeline-relative record frame.
    kind: video, audio or both. Missing tracks up to --track are created first.
    """
    project = current_project(resolve)
    if end is not None and frames is not None:
        raise ResolveError("Pass --end or --frames, not both")
    tl = find_timeline(project, timeline)
    current = project.GetCurrentTimeline()
    pool = project.GetMediaPool()
    clips = named_clips(pool, clip_name, bin_path)
    if not clips and bin_path is None:  # a timeline name nests that timeline as one clip (video + audio items)
        source = next((t for t in _all(resolve) if t.GetName() == clip_name), None)
        item = source.GetMediaPoolItem() if source is not None else None
        if item is None:
            raise ResolveError(f"Clip '{clip_name}' not found in the media pool, and no timeline has that name")
        clips = [item]
    clip = only_clip(clips, clip_name)
    if current is None or tl.GetName() != current.GetName():  # AppendToTimeline returns None on a timeline that is not current
        project.SetCurrentTimeline(tl)
    try:
        return _append(resolve, project, pool, tl, clip, clip_name, track, start, end, frames, at, kind)
    finally:
        if current is not None and tl.GetName() != current.GetName():
            project.SetCurrentTimeline(current)


def _append(resolve, project, pool, tl, clip, clip_name, track, start, end, frames, at, kind):
    info = {"mediaPoolItem": clip}
    track_type, track_no = parse_track(track, ("video", "audio")) if track else (None, None)
    if kind not in ("video", "audio", "both", None):
        raise ResolveError("--kind must be video, audio or both")
    if track_type:
        while tl.GetTrackCount(track_type) < track_no:  # a missing track would silently put the clip on track 1
            if not tl.AddTrack(track_type):
                raise ResolveError(f"AddTrack('{track_type}') failed while creating {track}")
        info["trackIndex"] = track_no
    media_type = {"video": 1, "audio": 2}.get(kind) or (2 if track_type == "audio" else None)
    if media_type:
        info["mediaType"] = media_type
    tl_fps = float(tl.GetSetting("timelineFrameRate"))
    src_fps = float(clip.GetClipProperty("FPS") or tl_fps)
    first = start or 0
    target = (track_type or ("audio" if kind == "audio" else "video"), track_no or 1)
    if at is not None:
        info["recordFrame"] = tl.GetStartFrame() + at
        # a video range comes out one frame shorter than --end says, so the length is not overestimated here
        known = frames or (round((end - first) * tl_fps / src_fps) if end is not None else 1)
        _require_free(tl, target, at, max(known, 1))
    if clip.GetClipProperty("Type") == "Still":
        # AppendToTimeline ignores startFrame/endFrame for stills: the length comes from mark in/out, in source frames
        if frames:
            clip.SetMarkInOut(0, math.ceil(frames * src_fps / tl_fps - 1e-6) - 1)
        return _appended(_append_call(tl, pool, info), clip_name, frames, tl_fps)
    if frames is None:
        if start is not None:
            info["startFrame"] = start
        if end is not None:
            info["endFrame"] = end
        return _appended(_append_call(tl, pool, info), clip_name, None, tl_fps)
    base = first + round(frames * src_fps / tl_fps) - 1
    # A source length rarely maps to an exact number of timeline frames, so probe one frame off at a time
    # and keep the closest (exact when the fps allow it). An attempt can come out too long: with a neighbour right
    # after the free space the attempts are made past the end of the timeline, never over that neighbour.
    probe = info
    if at is not None and _busy(tl, target, at, frames + 2 * len(_DURATION_RETRY)):
        probe = {**info, "recordFrame": int(max(x.GetEnd() for row in _rows(tl).values() for x in row)) + 1000}
    best = None
    for adjust in _DURATION_RETRY:
        added = _append_call(tl, pool, {**probe, "startFrame": first, "endFrame": base + adjust})
        if not added:
            break
        off = max(abs(_dur(a) - frames) for a in added)
        if best is None or off < best[0]:
            best = (off, adjust)
        if off == 0 and probe is info:
            return _appended(added, clip_name, frames, tl_fps)
        tl.DeleteClips(added, False)  # wrong length, or only a probe: remove the attempt
        if off == 0:
            break
    if best is None:
        raise ResolveError(f"AppendToTimeline('{clip_name}') returned nothing", code="append_failed", hint=_RELOAD_HINT)
    added = _append_call(tl, pool, {**info, "startFrame": first, "endFrame": base + best[1]})
    return _appended(added, clip_name, frames, tl_fps)


def _ids(tl):
    """Every item of the timeline, subtitles too: what is not in here after an insert is new, and may be deleted."""
    return {x.GetUniqueId() for row in _rows(tl).values() for x in row}


def _append_call(tl, pool, info):
    """AppendToTimeline for one clip; returns the items that appeared on the timeline.

    The returned handles are not used: with a recordFrame, Resolve 21.2 returns dead handles (every getter
    gives None) although the clip is placed, so the new items are found by diffing the timeline.
    """
    before = _ids(tl)
    pool.AppendToTimeline([info])
    return [x for row in _rows(tl).values() for x in row if x.GetUniqueId() not in before]


def _dur(item):
    return item.GetDuration() if item.GetDuration() is not None else item.GetEnd() - item.GetStart()


def _items(added):
    """AppendToTimeline can return None entries (e.g. the audio half of a clip)."""
    return [a for a in added or [] if a]


def _appended(added, clip_name, frames, tl_fps):
    added = _items(added)
    if not added:
        raise ResolveError(f"AppendToTimeline('{clip_name}') failed", code="append_failed", hint=_RELOAD_HINT)
    return {"appended": clip_name, "exact": frames is None or all(_dur(a) == frames for a in added), "items": [
        {"track": ":".join(map(str, a.GetTrackTypeAndIndex())), "start": a.GetStart(), "end": a.GetEnd(), "duration": _dur(a)}
        for a in added]}


# ---- timeline versions: named duplicates "<base> v2", "<base> v3"... -------------
def _version_names(resolve, base):
    prefix = f"{base} v"
    return sorted(
        (t.GetName() for t in _all(resolve) if t.GetName() == base or (t.GetName().startswith(prefix) and t.GetName()[len(prefix):].isdigit())),
        key=lambda n: int(n[len(base) + 2:]) if n != base else 1,
    )


def versions(resolve, base=None):
    base = base or current_timeline(resolve).GetName()
    root = re.sub(r" v\d+$", "", base)  # "<base> v3" belongs to "<base>"
    return {"base": root, "versions": _version_names(resolve, root)}


def _keep(tracks):
    """"V1,A1" -> {("video", 1), ("audio", 1)}."""
    return {parse_track(part) for part in tracks.split(",")}


def duplicate(resolve, new_name, source=None, tracks=None):
    """DuplicateTimeline; with `tracks` the copy keeps only those, the rest deleted from the top down so
    the numbering of the tracks still to delete does not shift."""
    project = current_project(resolve)
    src = find_timeline(project, source)
    keep = _keep(tracks) if tracks else None
    if keep:
        missing = [f"{k}:{n}" for k, n in sorted(keep) if n > src.GetTrackCount(k)]
        if missing:
            raise ResolveError(f"The timeline has no track {', '.join(missing)}", code="bad_track")
    copy = src.DuplicateTimeline(new_name)
    if copy is None:
        raise ResolveError(f"DuplicateTimeline('{new_name}') failed (name already used?)")
    result = {"source": src.GetName(), "timeline": copy.GetName()}
    if keep:
        deleted = []
        for kind in ("video", "audio", "subtitle"):
            for n in range(copy.GetTrackCount(kind), 0, -1):
                if (kind, n) not in keep:
                    if not copy.DeleteTrack(kind, n):
                        raise ResolveError(f"DeleteTrack({kind}, {n}) failed on the copy '{new_name}': delete it and retry",
                                           code="delete_track_failed")
                    deleted.append(f"{kind}:{n}")
        result["deleted_tracks"] = deleted
    return result


def snapshot(resolve, source=None):
    """Duplicate `source` (default current) as the next free '<base> vN'."""
    project = current_project(resolve)
    src = find_timeline(project, source)
    info = versions(resolve, src.GetName())
    base = info["base"]
    last = max((int(n[len(base) + 2:]) if n != base else 1 for n in info["versions"]), default=1)
    return duplicate(resolve, f"{base} v{last + 1}", src.GetName())


def rename(resolve, new_name, source=None):
    tl = find_timeline(current_project(resolve), source)
    old = tl.GetName()
    if not tl.SetName(new_name):
        raise ResolveError(f"SetName('{new_name}') failed (name already used?)")
    return {"old": old, "new": new_name}


def delete_timeline(resolve, name, yes=False):
    if not yes:
        raise ResolveError("timeline delete removes the timeline (clips stay in the media pool). Re-run with --yes")
    project = current_project(resolve)
    tl = find_timeline(project, name)
    if not project.GetMediaPool().DeleteTimelines([tl]):
        raise ResolveError(f"DeleteTimelines('{name}') failed")
    return {"deleted": name}


def insert(resolve, kind, name):
    """Insert a generator / title / fusion title at the playhead."""
    fns = {"generator": "InsertGeneratorIntoTimeline", "fusion-generator": "InsertFusionGeneratorIntoTimeline",
           "title": "InsertTitleIntoTimeline", "fusion-title": "InsertFusionTitleIntoTimeline",
           "ofx-generator": "InsertOFXGeneratorIntoTimeline"}
    if kind not in fns:
        raise ResolveError(f"kind must be one of {list(fns)}")
    if getattr(current_timeline(resolve), fns[kind])(name) is None:
        raise ResolveError(f"{fns[kind]}('{name}') failed (unknown name?)")
    return {"inserted": name, "kind": kind}


def delete_track(resolve, track_type, index, yes=False):
    if not yes:
        raise ResolveError("delete-track removes the track and its clips. Re-run with --yes to confirm")
    if not current_timeline(resolve).DeleteTrack(track_type, index):
        raise ResolveError(f"DeleteTrack({track_type}, {index}) failed")
    return tracks(resolve)


def track_lock(resolve, track_type, index, locked):
    if not current_timeline(resolve).SetTrackLock(track_type, index, locked):
        raise ResolveError(f"SetTrackLock({track_type}, {index}) failed")
    return {"track": f"{track_type}:{index}", "locked": locked}


def track_name(resolve, track_type, index, name):
    if not current_timeline(resolve).SetTrackName(track_type, index, name):
        raise ResolveError(f"SetTrackName({track_type}, {index}) failed")
    return {"track": f"{track_type}:{index}", "name": name}


def fusion_clip(resolve, track, items):
    project = current_project(resolve)
    chosen = [find_item(project, None, track, n) for n in items]
    made = current_timeline(resolve).CreateFusionClip(chosen)
    if not made:
        raise ResolveError("CreateFusionClip failed (items on the same track and contiguous?)")
    return {"fusion_clip": made.GetName(), "from": len(chosen)}


def delete_clips(resolve, track, items, ripple=False, yes=False):
    if not yes:
        raise ResolveError("delete-clips removes clips from the timeline. Re-run with --yes to confirm")
    project = current_project(resolve)
    chosen = [find_item(project, None, track, n) for n in items]
    if not current_timeline(resolve).DeleteClips(chosen, ripple):
        raise ResolveError("DeleteClips failed")
    return {"deleted": len(chosen)}


def _timecode(tl, frame):
    """Non-drop timecode of an absolute timeline frame."""
    fps = round(float(tl.GetSetting("timelineFrameRate")))
    h, rest = divmod(frame, fps * 3600)
    m, rest = divmod(rest, fps * 60)
    sec, ff = divmod(rest, fps)
    return f"{h:02d}:{m:02d}:{sec:02d}:{ff:02d}"


def _layout(tl):
    """Position of every item on every track, subtitles included, plus the timeline end."""
    rows = {(t, n): [(x.GetStart(), x.GetEnd(), x.GetName()) for x in tl.GetItemListInTrack(t, n) or []]
            for t in ("video", "audio", "subtitle") for n in range(1, tl.GetTrackCount(t) + 1)}
    rows["end"] = tl.GetEndFrame()
    return rows


_INSERTERS = {"fusion-title": "InsertFusionTitleIntoTimeline", "title": "InsertTitleIntoTimeline",
              "generator": "InsertGeneratorIntoTimeline", "fusion-generator": "InsertFusionGeneratorIntoTimeline"}


def _restore_marks(tl, marks):
    video = marks.get("video") or marks.get("all") or {}
    if "in" in video and "out" in video:
        tl.SetMarkInOut(video["in"], video["out"])


def _restore_markers(tl, markers):
    """A ripple insert drags the markers past it along: put them back where `markers` has them."""
    for frame, marker in (tl.GetMarkers() or {}).items():
        if markers.get(frame) != marker:
            tl.DeleteMarkerAtFrame(frame)
    there = tl.GetMarkers() or {}
    lost = {f: m for f, m in markers.items() if f not in there and not tl.AddMarker(
        f, m["color"], m.get("name", ""), m.get("note", ""), int(m.get("duration", 1)), m.get("customData", ""))}
    if lost:
        raise ResolveError(f"Markers LOST, re-add them: {lost}", code="markers_lost")


def _busy(tl, track, at, length):
    """Items of `track` (type, number) that touch the timeline-relative frames [at, at + length)."""
    start = tl.GetStartFrame() + at
    return [x for x in tl.GetItemListInTrack(*track) or [] if x.GetStart() < start + length and x.GetEnd() > start]


def _require_free(tl, track, at, length):
    busy = _busy(tl, track, at, length)
    if busy:
        raise ResolveError(f"{track[0]}:{track[1]} is not empty between frames {at} and {at + length} ({len(busy)} item(s))",
                           code="track_occupied", hint="Pick another track or range")


def _refuse_drop_frame(tl, what):
    if str(tl.GetSetting("timelineDropFrameTimecode")) == "1":
        raise ResolveError(f"{what} does not support drop-frame timelines: the playhead cannot be placed exactly",
                           code="drop_frame")


def insert_native(resolve, name, track=1, at=0, duration=None, kind="fusion-title", text=None):
    """A real, editable title or generator on video:`track` at frame `at`, without rippling anything.

    A native insert ripples whatever lies after it, so it is made past the end of the timeline, where there
    is nothing, and then moved into place. Markers out there do get dragged along and are put back.
    """
    if kind not in _INSERTERS:
        raise ResolveError(f"kind must be one of {sorted(_INSERTERS)}")
    tl = current_timeline(resolve)
    move = gate.method([tl], "MoveItems", "timeline insert-title --mode native", gate.V21_1_2)
    _refuse_drop_frame(tl, "insert-title --mode native")
    while tl.GetTrackCount("video") < track:
        if not tl.AddTrack("video"):
            raise ResolveError(f"AddTrack('video') failed while creating video:{track}")
    start = tl.GetStartFrame()
    length = duration or 150
    _require_free(tl, ("video", track), at, length)
    layout = _layout(tl)
    end = int(max([layout["end"]] + [b for key, row in layout.items() if key != "end" for _, b, _ in row])) - start
    markers, ids = tl.GetMarkers() or {}, _ids(tl)
    playhead_before, inout_before = tl.GetCurrentTimecode(), tl.GetMarkInOut() or {}
    resolve.OpenPage("edit")
    inserted = None
    try:
        tl.SetMarkInOut(end, end + length - 1)
        tl.SetCurrentTimecode(_timecode(tl, start + end))
        fn = getattr(tl, _INSERTERS[kind])
        for _ in range(4):
            inserted = fn(name)
            if inserted is not None:
                break
            time.sleep(1)
    finally:
        tl.ClearMarkInOut()
        _restore_marks(tl, inout_before)
        tl.SetCurrentTimecode(playhead_before)
    if inserted is None:
        raise ResolveError(f"Insert of '{name}' failed: unknown name, or the destination track is locked", code="insert_failed")

    def mine():
        return [x for row in _rows(tl).values() for x in row if x.GetUniqueId() not in ids]

    try:
        _restore_markers(tl, markers)
        if not move([inserted], {"trackIndex": track, "startFrame": start + at}, False):
            raise ResolveError("MoveItems failed", code="move_failed")
        placed = _at(_rows(tl), ("video", track), start + at)
        if placed is None or _dur(placed) != length:
            raise ResolveError(f"The new item is not on video:{track} at frame {at} for {length} frames", code="move_failed")
        if text is not None:
            done = _set_text(placed, text)
            if done is None:
                raise ResolveError(f"'{name}' has no Text+/Text3D tool to set text on", code="no_text_tool")
            if not done:
                raise ResolveError("The text read back differs from the one set", code="text_mismatch")
        row = sorted(layout.get(("video", track), []) + [(start + at, placed.GetEnd(), placed.GetName())])
        after = _layout(tl)
        if {k: v for k, v in after.items() if k != "end"} != {**{k: v for k, v in layout.items() if k != "end"}, ("video", track): row}:
            raise ResolveError("Other items changed while inserting", code="layout_changed")
    except ResolveError as err:
        left = mine()
        if left:
            tl.DeleteClips(left, False)
        gone = not mine()
        raise ResolveError(f"{err}. " + ("The new item was removed again" if gone else "The new item is still there: remove it"),
                           code=err.code)
    return {"title": placed.GetName(), "track": f"video:{track}", "start": at, "duration": length}


def insert_title(resolve, name, track=1, at=0, duration=None, kind="fusion-title"):
    """Put a title or generator on video track `track` at timeline-relative frame `at` for `duration` frames, no ripple.

    Resolve, not the API caller, chooses the destination track of an insert, and an insert is a ripple edit.
    All other tracks (subtitles too) are locked meanwhile, and the result is checked against the layout and
    end frame from before: if anything but the new item changed, the new item is removed again (ripple delete)
    and the layout verified, so a wrong landing never stays on the timeline. An insert in the middle of an
    existing clip would split it, so that is refused up front.
    """
    if kind not in _INSERTERS:
        raise ResolveError(f"kind must be one of {sorted(_INSERTERS)}")
    tl = current_timeline(resolve)
    _refuse_drop_frame(tl, "insert-title --mode ripple")
    while tl.GetTrackCount("video") < track:
        if not tl.AddTrack("video"):
            raise ResolveError(f"AddTrack('video') failed while creating video:{track}")
    if track != tl.GetTrackCount("video"):
        # measured (Resolve 21.2): a native insert always goes to the TOPMOST video track and fails if that one is locked
        raise ResolveError(f"A native insert can only land on the topmost video track (V{tl.GetTrackCount('video')}), not V{track}",
                           code="not_topmost", hint="Use --mode compound (compound clip, any track), or drag the title by hand")
    start = tl.GetStartFrame()
    layout, ids = _layout(tl), _ids(tl)
    for key, rows in layout.items():
        # other tracks are locked during the insert and stay untouched (measured), so only the target track can be split
        if key == ("video", track) and any(a < start + at < b for a, b, _ in rows):
            raise ResolveError(f"Frame {at} falls inside a clip on video:{track}: a ripple insert would split it",
                               code="insert_would_split", hint="Insert at a cut, or on an empty stretch")
    others = [(t, i) for t in ("video", "audio", "subtitle") for i in range(1, tl.GetTrackCount(t) + 1) if (t, i) != ("video", track)]
    locks = {k: tl.GetIsTrackLocked(*k) for k in others + [("video", track)]}
    playhead_before, inout_before = tl.GetCurrentTimecode(), tl.GetMarkInOut() or {}
    inserted = None
    try:
        for k in others:
            tl.SetTrackLock(*k, True)
        loose = [f"{t}:{n}" for t, n in others if not tl.GetIsTrackLocked(t, n)]
        if loose:  # the insert would ripple or split them
            raise ResolveError(f"Resolve did not lock {loose}: nothing was inserted", code="lock_failed",
                               hint="Use --mode native, or reopen the project and retry")
        tl.SetTrackLock("video", track, False)
        if duration:
            tl.SetMarkInOut(at, at + duration - 1)
        tl.SetCurrentTimecode(_timecode(tl, start + at))
        fn = getattr(tl, _INSERTERS[kind])
        for _ in range(4):  # right after a page switch the Edit page is not ready and the insert returns None
            inserted = fn(name)
            if inserted is not None:
                break
            time.sleep(1)
    finally:
        for k, state in locks.items():
            tl.SetTrackLock(*k, state)
        tl.ClearMarkInOut()
        _restore_marks(tl, inout_before)
        tl.SetCurrentTimecode(playhead_before)
    if inserted is None:
        raise ResolveError(f"Insert of '{name}' failed: unknown name, or Resolve's destination track is locked/unusable",
                           code="insert_failed", hint="Resolve picks the destination itself; for a pool item (compound, "
                           "fusion clip) use: timeline append NAME --track video:N --at F --frames D")
    new_id = inserted.GetUniqueId()
    new = [(t, n, x) for t in ("video", "audio") for n in range(1, tl.GetTrackCount(t) + 1)
           for x in tl.GetItemListInTrack(t, n) or [] if x.GetUniqueId() not in ids]
    mine = [(t, n, x) for t, n, x in new if x.GetUniqueId() == new_id]
    right = len(mine) == 1 and mine[0][:2] == ("video", track) and mine[0][2].GetStart() == start + at \
        and (not duration or _dur(mine[0][2]) == duration)
    after = _layout(tl)
    untouched = lambda d: {k: v for k, v in d.items() if k not in (("video", track), "end")}  # noqa: E731
    if right and untouched(after) == untouched(layout) and after["end"] >= layout["end"] and \
            after[("video", track)] == sorted(layout[("video", track)] + [(start + at, mine[0][2].GetEnd(), mine[0][2].GetName())]):
        return {"title": mine[0][2].GetName(), "track": f"video:{track}", "start": at, "duration": _dur(mine[0][2])}
    where = [(f"{t}:{n}", x.GetStart(), _dur(x)) for t, n, x in mine or new]
    if mine:
        # ripple delete closes the gap the insert opened; keep every other track locked so only the gap closes
        keep = [(t, n) for t in ("video", "audio", "subtitle") for n in range(1, tl.GetTrackCount(t) + 1) if (t, n) != mine[0][:2]]
        try:
            for k in keep:
                tl.SetTrackLock(*k, True)
            tl.DeleteClips([x for _, _, x in mine], True)
        finally:
            for k in keep:
                tl.SetTrackLock(*k, locks.get(k, False))
    restored = _layout(tl) == layout
    raise ResolveError(f"Insert landed on {where}, not video:{track} at {at}, or moved other items. "
                       + ("Removed again, timeline restored." if restored else "Removal did NOT restore the timeline: check it."),
                       code="insert_misplaced" if restored else "insert_misplaced_unrestored")


def insert_compound(resolve, name, track=1, at=0, duration=None, kind="fusion-title", text=None):
    """Title or generator on video track `track` at frame `at`, placed WITHOUT any ripple.

    A ripple insert (insert_title) can shift or trim other tracks and subtitles even when they are locked. Here
    the item is made in a scratch timeline, wrapped in a compound clip and appended at an exact record frame
    (an append never ripples). The result is a compound clip, not a native title: open it to edit the text,
    or pass `text` to set the Text+ StyledText beforehand. The scratch timeline is deleted afterwards.
    """
    import uuid

    if kind not in _INSERTERS:
        raise ResolveError(f"kind must be one of {sorted(_INSERTERS)}")
    project = current_project(resolve)
    target = current_timeline(resolve)
    pool = project.GetMediaPool()
    start = target.GetStartFrame()
    length = duration or 150
    _require_free(target, ("video", track), at, length)
    layout = _layout(target)
    tag = uuid.uuid4().hex[:6]
    scratch = pool.CreateEmptyTimeline(f"zz_cli_scratch_{tag}")
    if scratch is None:
        raise ResolveError("Cannot create the scratch timeline", code="scratch_failed")
    cc_item = None
    try:
        for setting in ("timelineFrameRate", "timelineResolutionWidth", "timelineResolutionHeight"):
            scratch.SetSetting(setting, str(target.GetSetting(setting)))
        project.SetCurrentTimeline(scratch)
        scratch.SetMarkInOut(0, length - 1)
        scratch.SetCurrentTimecode(scratch.GetStartTimecode())
        made = None
        for _ in range(4):
            made = getattr(scratch, _INSERTERS[kind])(name)
            if made is not None:
                break
            time.sleep(1)
        if made is None:
            raise ResolveError(f"Insert of '{name}' into the scratch timeline failed: unknown name?", code="insert_failed")
        if text is not None:
            done = _set_text(made, text)
            if done is None:
                raise ResolveError(f"'{name}' has no Text+/Text3D tool to set text on", code="no_text_tool")
            if not done:
                raise ResolveError("The text read back differs from the one set", code="text_mismatch")
        cc = scratch.CreateCompoundClip(scratch.GetItemListInTrack("video", 1), {"name": f"{name} {tag}"})
        cc_item = cc.GetMediaPoolItem() if cc else None
        if cc_item is None:
            raise ResolveError("CreateCompoundClip failed", code="compound_failed")
        project.SetCurrentTimeline(target)
        result = _append(resolve, project, pool, target, cc_item, cc_item.GetName(), f"video:{track}", None, None,
                         duration, at, "video")
    finally:
        try:
            project.SetCurrentTimeline(target)
            pool.DeleteTimelines([scratch])
        except Exception:  # cleanup must not hide the real error
            pass
    after = _layout(target)
    key = ("video", track)
    # the end may grow when the item goes past the last clip; anything else changing on other tracks is a ripple
    if {k: v for k, v in after.items() if k not in (key, "end") and k[0] != "audio"} != \
            {k: v for k, v in layout.items() if k not in (key, "end") and k[0] != "audio"} or after["end"] < layout["end"]:
        raise ResolveError("Other tracks changed during the append: check the timeline", code="layout_changed")
    return {"clip": cc_item.GetName(), "track": f"video:{track}", "start": at, "result": result}


def _set_text(item, text):
    comp = item.GetFusionCompByIndex(1)
    for tool in (comp.GetToolList() or {}).values() if comp else ():
        if (tool.GetAttrs() or {}).get("TOOLS_RegID") in _TEXT_TOOLS:
            tool.SetInput("StyledText", text)
            return tool.GetInput("StyledText") == text
    return None
