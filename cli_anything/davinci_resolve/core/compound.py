"""Compound clips (Resolve 21.2.2 CompoundClip API): read the inner tracks, markers, rename, open as a timeline."""
import shlex

from cli_anything.davinci_resolve.core.timeline import find_item
from cli_anything.davinci_resolve.utils import versions
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError, current_project

TRACK_TYPES = ("video", "audio", "subtitle")


def _compound(resolve, timeline, track, item):
    clip = find_item(current_project(resolve), timeline, track, item)
    getter = versions.method([clip], "GetCompoundClip", "compound", versions.V21_2_2)
    compound = getter()
    if compound is None:
        raise ResolveError(f"'{clip.GetName()}' ({track} item {item}) is not a compound clip", code="not_compound")
    return compound


def info(resolve, timeline, track, item):
    """Name, id, range and every inner track with its items (start/end as the compound reports them)."""
    c = _compound(resolve, timeline, track, item)
    tracks = {}
    for kind in TRACK_TYPES:
        for n in range(1, (c.GetTrackCount(kind) or 0) + 1):
            tracks[f"{kind}:{n}"] = {
                "name": c.GetTrackName(kind, n), "enabled": c.GetIsTrackEnabled(kind, n),
                "items": [{"index": i, "name": x.GetName(), "start": x.GetStart(), "end": x.GetEnd()}
                          for i, x in enumerate(c.GetItemListInTrack(kind, n) or [], 1)]}
    return {"name": c.GetName(), "id": c.GetUniqueId(), "start_frame": c.GetStartFrame(), "end_frame": c.GetEndFrame(),
            "start_timecode": c.GetStartTimecode(), "marks": c.GetMarkInOut(), "tracks": tracks}


def markers(resolve, timeline, track, item):
    return _compound(resolve, timeline, track, item).GetMarkers() or {}


def marker_add(resolve, timeline, track, item, frame, color, name, note="", duration=1, custom_data=None):
    c = _compound(resolve, timeline, track, item)
    if frame in (c.GetMarkers() or {}):
        raise ResolveError(f"There is already a marker at frame {frame}", code="marker_exists")
    if not c.AddMarker(frame, color, name or "Marker", note, duration, custom_data or ""):
        raise ResolveError(f"AddMarker at frame {frame} failed (frame outside the compound, or bad color '{color}')")
    return {"markers": c.GetMarkers() or {}}


def rename(resolve, timeline, track, item, name):
    c = _compound(resolve, timeline, track, item)
    old = c.GetName()
    if not c.SetName(name) or c.GetName() != name:
        raise ResolveError(f"SetName('{name}') was ignored: the compound is still '{c.GetName()}'")
    return {"renamed": old, "to": name}


def open_in_timeline(resolve, timeline, track, item):
    """Open the compound as a timeline tab (needed to lock tracks, delete gaps or clips inside it)."""
    project = current_project(resolve)
    c = _compound(resolve, timeline, track, item)
    previous = project.GetCurrentTimeline().GetName()
    if not c.OpenInTimeline():
        raise ResolveError("OpenInTimeline failed")
    now = project.GetCurrentTimeline()
    return {"opened": c.GetName(), "current_timeline": now.GetName() if now else None,
            "back": f"timeline set {shlex.quote(previous)}"}
