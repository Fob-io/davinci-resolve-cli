"""TimelineItem properties, speed, fades, flags, takes, AI tools, and item/media-pool markers."""
import os

from cli_anything.davinci_resolve.core.media import select_clips
from cli_anything.davinci_resolve.core.timeline import (
    backup_timeline, find_item, find_timeline, is_transition, parse_track, restore_hint,
)
from cli_anything.davinci_resolve.utils import versions
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError, current_project


def _item(resolve, timeline, track, item):
    return find_item(current_project(resolve), timeline, track, item)


def _ok(result, what):
    if not result:
        raise ResolveError(f"{what} failed")


def get_props(resolve, timeline, track, item, keys=()):
    props = _item(resolve, timeline, track, item).GetProperties() or {}
    return {k: props.get(k) for k in keys} if keys else props


def set_props(resolve, timeline, track, item, values):
    """values: {Pan: 10, ZoomX: 1.2, ...}. Each is read back (Resolve can return True and ignore a write)."""
    clip = _item(resolve, timeline, track, item)
    props = clip.GetProperties() or {}
    unknown = [k for k in values if k not in props]
    if unknown:
        raise ResolveError(f"Unknown properties {unknown}. Known: {sorted(props)}")
    _ok(clip.SetProperties(values), f"SetProperties({values})")
    now = clip.GetProperties() or {}
    bad = {k: now.get(k) for k, v in values.items() if abs(float(now.get(k, 0)) - float(v)) > 1e-4}
    if bad:
        raise ResolveError(f"SetProperties was ignored for {bad}")
    return {k: now[k] for k in values}


def speed(resolve, timeline, track, item, new=None):
    clip = _item(resolve, timeline, track, item)
    if new is not None:
        known = {"Percentage", "PitchCorrection", "StretchKeyframesToFit", "RippleTimeline"}
        if not isinstance(new, dict) or set(new) - known:
            raise ResolveError(f"--set takes a JSON object with keys from {sorted(known)}")
        _ok(clip.SetSpeed(new), f"SetSpeed({new})")
        now = clip.GetSpeed()
        now = now or {}
        bad = {k: now[k] for k, v in new.items() if k in now and (abs(float(now[k]) - float(v)) > 1e-3 if k == "Percentage" else now[k] != v)}
        if bad or "Percentage" in new and "Percentage" not in now:
            raise ResolveError(f"SetSpeed was ignored for {bad or 'Percentage'}: speed is {now}")
    return clip.GetSpeed()


def enable(resolve, timeline, track, item, enabled):
    clip = _item(resolve, timeline, track, item)
    _ok(clip.SetClipEnabled(enabled), "SetClipEnabled")
    return {"item": clip.GetName(), "enabled": clip.GetClipEnabled()}


def fades(resolve, timeline, track, item, fade_in=None, fade_out=None):
    clip = _item(resolve, timeline, track, item)
    new = {k: v for k, v in (("FadeIn", fade_in), ("FadeOut", fade_out)) if v is not None}
    if new:
        _ok(clip.SetFades(new), f"SetFades({new})")
        now = clip.GetFades() or {}
        bad = {k: now.get(k) for k, v in new.items() if now.get(k) != v}
        if bad:
            raise ResolveError(f"SetFades was ignored for {bad}")
    return clip.GetFades()


def clip_color(resolve, timeline, track, item, color=None, clear=False):
    clip = _item(resolve, timeline, track, item)
    if clear:
        _ok(clip.ClearClipColor(), "ClearClipColor")
    elif color:
        _ok(clip.SetClipColor(color), f"SetClipColor('{color}')")
    return {"item": clip.GetName(), "color": clip.GetClipColor()}


def flags(resolve, timeline, track, item, add=None, clear=None):
    clip = _item(resolve, timeline, track, item)
    if add:
        _ok(clip.AddFlag(add), f"AddFlag('{add}')")
    if clear:
        _ok(clip.ClearFlags(clear), f"ClearFlags('{clear}')")
    return {"flags": clip.GetFlagList()}


def export_frame(resolve, timeline, track, item, offset, path):
    clip = _item(resolve, timeline, track, item)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    result = clip.ExportFrame(offset, {"outputType": "file", "filePath": os.path.abspath(path)})
    if not result or not result.get("success") or not os.path.exists(os.path.abspath(path)):
        raise ResolveError(f"ExportFrame(offset {offset}) wrote nothing: {(result or {}).get('error')}")
    return {"exported": os.path.abspath(path)}


def takes(resolve, timeline, track, item):
    clip = _item(resolve, timeline, track, item)
    count = clip.GetTakesCount() or 0
    return {"count": count, "selected": clip.GetSelectedTakeIndex(),
            "takes": [clip.GetTakeByIndex(i) for i in range(1, count + 1)]}


def take_select(resolve, timeline, track, item, index):
    clip = _item(resolve, timeline, track, item)
    _ok(clip.SelectTakeByIndex(index), f"SelectTakeByIndex({index})")
    return takes(resolve, timeline, track, item)


def take_delete(resolve, timeline, track, item, index, yes=False):
    if not yes:
        raise ResolveError("take-delete removes a take. Re-run with --yes to confirm")
    clip = _item(resolve, timeline, track, item)
    _ok(clip.DeleteTakeByIndex(index), f"DeleteTakeByIndex({index})")
    return takes(resolve, timeline, track, item)


def take_add(resolve, timeline, track, item, clip_name, start=None, end=None):
    clip = _item(resolve, timeline, track, item)
    (pool_item,) = select_clips(resolve, clip=clip_name)
    _ok(clip.AddTake(pool_item, start, end) if start is not None else clip.AddTake(pool_item), "AddTake")
    return takes(resolve, timeline, track, item)


def take_finalize(resolve, timeline, track, item):
    _ok(_item(resolve, timeline, track, item).FinalizeTake(), "FinalizeTake")
    return {"finalized": True}


def ai(resolve, timeline, track, item, action, mode=None):
    """magic-mask (mode F|B|BI), regenerate-mask, stabilize, smart-reframe."""
    clip = _item(resolve, timeline, track, item)
    if action == "magic-mask":
        if mode not in ("F", "B", "BI"):
            raise ResolveError("magic-mask needs --mode F (forward), B (backward) or BI (both)")
        _ok(clip.CreateMagicMask(mode), "CreateMagicMask")
    elif action == "regenerate-mask":
        _ok(clip.RegenerateMagicMask(), "RegenerateMagicMask")
    elif action == "stabilize":
        _ok(clip.Stabilize(), "Stabilize")
    elif action == "smart-reframe":
        _ok(clip.SmartReframe(), "SmartReframe")
    else:
        raise ResolveError(f"Unknown AI action '{action}'")
    return {"item": clip.GetName(), "action": action}


def _clips_of(resolve, timeline, track, item):
    """One item, or (item None) every non-transition item of the track, in order."""
    project = current_project(resolve)
    if item is not None:
        return [find_item(project, timeline, track, item)]
    row = find_timeline(project, timeline).GetItemListInTrack(*parse_track(track)) or []
    clips = [x for x in row if not is_transition(x)]
    if not clips:
        raise ResolveError(f"No items on {track}", code="empty_range")
    return clips


def flatten_multicam(resolve, timeline, track, item=None, grade="retain"):
    """TimelineItem.FlattenMulticam on one item or all of a track: the multicam item becomes the plain clip of its
    active angle. grade: retain (keep the angle's grade) or copy (copy the multicam item's grade).
    A linked audio item stays multicam and is linked to the clip again. A .drt of the timeline is written first: the other angles are gone after."""
    if grade not in ("retain", "copy"):
        raise ResolveError("--grade must be retain or copy", code="bad_grade")
    name, fallback = (("FLATTEN_MULTICAM_RETAIN_GRADE_FROM_ANGLE", 1) if grade == "retain"
                      else ("FLATTEN_MULTICAM_COPY_GRADE", 0))
    mode = getattr(resolve, name, None)
    mode = mode if isinstance(mode, int) else fallback
    clips = _clips_of(resolve, timeline, track, item)
    versions.method(clips[:1], "FlattenMulticam", "timeline flatten-multicam", versions.V21_2)
    tl = find_timeline(current_project(resolve), timeline)
    links = {c.GetStart(): list(c.GetLinkedItems() or []) for c in clips}  # FlattenMulticam drops them
    path = backup_timeline(resolve, tl)
    done, failed = [], []
    for clip in clips:
        (done if clip.FlattenMulticam(mode) else failed).append(clip.GetName())
    relinked, unlinked = _link_again(tl, track, links)
    if failed:
        raise ResolveError(f"FlattenMulticam failed on {failed}: not multicam items? {len(done)} of {len(clips)} were flattened",
                           code="partial_failure" if done else "flatten_failed", hint=restore_hint(path) if done else None)
    start = tl.GetStartFrame()
    return {"flattened": len(done), "grade": grade, "backup": path, "relinked": relinked,
            "unlinked_at": [f - start for f in unlinked]}


def _link_again(tl, track, links):
    """Restore the links recorded as {start frame: linked items} for the clips of a track."""
    row = {x.GetStart(): x for x in tl.GetItemListInTrack(*parse_track(track)) or []}
    relinked, unlinked = 0, []
    for start, partners in links.items():
        if not partners:
            continue
        clip = row.get(start)
        if clip is not None and tl.SetClipsLinked([clip, *partners], True):
            relinked += 1
        else:
            unlinked.append(start)
    return relinked, unlinked


_REFRAME_BUSY = ("initializ", "analyz")
_REFRAME_BAD = ("failed", "cancel")


def smart_reframe_batch(resolve, timeline, track, item=None, wait=300, tries=4):
    """SmartReframe on one item or every item of a track, waiting for each job to finish.

    The call returns at once; asking for the next one while a job runs returns False, and the status can read
    inactive right after the call, so it waits a moment, polls until no job is initializing or analyzing, and retries."""
    import time
    project = current_project(resolve)
    clips = _clips_of(resolve, timeline, track, item)
    versions.method(clips[:1], "SmartReframe", "timeline smart-reframe")
    end = time.monotonic() + wait

    def settle():
        """Wait for the running job; False if it ended as failed or cancelled."""
        time.sleep(0.4)
        while True:
            status = str(project.GetSmartReframeStatus() or "").lower()
            if not any(word in status for word in _REFRAME_BUSY):
                return not any(word in status for word in _REFRAME_BAD)
            if time.monotonic() > end:
                raise ResolveError(f"Smart Reframe still running after {wait} s: look at Resolve", code="timeout")
            time.sleep(1)

    done, failed = 0, []
    for clip in clips:
        for _ in range(tries):
            if clip.SmartReframe():
                if settle():
                    done += 1
                else:
                    failed.append(clip.GetName())
                break
            settle()
        else:
            failed.append(clip.GetName())
    if failed:
        raise ResolveError(f"SmartReframe failed on {failed}; {done} of {len(clips)} done",
                           code="partial_failure" if done else "reframe_failed")
    return {"reframed": done, "failed": []}


# ---- markers (timeline item or media-pool clip) ------------------------------
def _holder(resolve, timeline, track, item, clip):
    if clip:
        (pool_item,) = select_clips(resolve, clip=clip)
        return pool_item
    return _item(resolve, timeline, track, item)


def list_markers(resolve, timeline, track, item, clip=None):
    return [{"frame": f, **m} for f, m in sorted((_holder(resolve, timeline, track, item, clip).GetMarkers() or {}).items())]


def add_marker(resolve, timeline, track, item, clip, frame, color, name, note="", duration=1, custom=None):
    holder = _holder(resolve, timeline, track, item, clip)
    args = (frame, color, name or "Marker", note, duration) + ((custom,) if custom else ())
    _ok(holder.AddMarker(*args), f"AddMarker(frame {frame}; occupied or bad color?)")
    return list_markers(resolve, timeline, track, item, clip)


def delete_marker(resolve, timeline, track, item, clip, frame=None, color=None, custom=None):
    holder = _holder(resolve, timeline, track, item, clip)
    if sum(x is not None for x in (frame, color, custom)) != 1:
        raise ResolveError("Pass exactly one of --frame, --color (or All) or --custom")
    if frame is not None:
        _ok(holder.DeleteMarkerAtFrame(frame), f"DeleteMarkerAtFrame({frame})")
    elif color is not None:
        _ok(holder.DeleteMarkersByColor(color), f"DeleteMarkersByColor('{color}')")
    else:
        _ok(holder.DeleteMarkerByCustomData(custom), "DeleteMarkerByCustomData")
    return list_markers(resolve, timeline, track, item, clip)


# ---- Resolve 21.2.1: precision trim and in-place decompose ----------------------
_EPS = 1e-3


def _span(x):
    """(start, end) with subframes where the item gives them."""
    start, end = x.GetStart(True), x.GetEnd(True)
    if start is None or end is None:
        start, end = x.GetStart(), x.GetEnd()
    if start is None or end is None:
        raise ResolveError(f"Cannot read the position of '{x.GetName()}'")
    return start, end


def _tracks_of(tl):
    """{unique id: (track label, items on that track)} for every item of the timeline."""
    out = {}
    for kind in ("video", "audio", "subtitle"):
        for n in range(1, tl.GetTrackCount(kind) + 1):
            row = tl.GetItemListInTrack(kind, n) or []
            for x in row:
                out[x.GetUniqueId()] = (f"{kind}:{n}", row)
    return out


def _would_overwrite(tl, targets, edge, frame):
    """Neighbours that extending `edge` of each target to `frame` would overwrite."""
    where = _tracks_of(tl)
    moving = {t.GetUniqueId() for t in targets}
    hit = []
    for target in targets:
        key = target.GetUniqueId()
        if key not in where:
            raise ResolveError("Cannot locate a linked item on the timeline, so overlaps cannot be checked. "
                               "Use --no-linked, or --overwrite to proceed anyway", code="would_overwrite")
        label, row = where[key]
        start, end = _span(target)
        low, high = (frame, start) if edge == "start" else (end, frame)  # newly covered range
        for other in row:
            if other.GetUniqueId() in moving:
                continue
            o_start, o_end = _span(other)
            if high - low > _EPS and o_start < high - _EPS and o_end > low + _EPS:
                hit.append(f"{label} '{other.GetName()}' ({o_start:g}-{o_end:g})")
    return hit


def set_edge(resolve, timeline, track, item, edge, frame, subframe=False, linked=True, overwrite=False):
    """TimelineItem.SetStart / SetEnd (edge 'start' / 'end'); `frame` is in the units of GetStart/GetEnd."""
    project = current_project(resolve)
    tl = find_timeline(project, timeline)
    clip = find_item(project, timeline, track, item)
    name = "SetStart" if edge == "start" else "SetEnd"
    put = versions.method([clip], name, f"item set-{edge}")
    if float(frame).is_integer():
        frame = int(frame)
    elif not subframe:
        raise ResolveError(f"Frame {frame} is fractional: pass --subframe")
    elif parse_track(track)[0] == "video":  # Resolve rounds a video edge, moves it anyway and reports success
        raise ResolveError(f"Video items move by whole frames only; fractional frame {frame} works on audio items")
    start, end = _span(clip)
    if (edge == "start" and frame >= end) or (edge == "end" and frame <= start):
        raise ResolveError(f"New {edge} {frame} would leave no duration (item spans {start:g}-{end:g})")
    if not overwrite:
        targets = [clip] + (list(clip.GetLinkedItems() or []) if linked else [])
        hit = _would_overwrite(tl, targets, edge, frame)
        if hit:
            raise ResolveError(f"Extending would overwrite: {'; '.join(hit)}", code="would_overwrite",
                               hint="Pick a frame inside the gap, or pass --overwrite to replace that material")
    args = [frame]  # optional arguments are sent only when they differ from Resolve's defaults
    if subframe or not linked:
        args.append(subframe)
    if not linked:
        args.append(False)
    ok = put(*args)
    now = getattr(clip, "GetStart" if edge == "start" else "GetEnd")(*([True] if subframe else []))
    if ok is False or now is None or abs(now - frame) > _EPS:
        raise ResolveError(f"{name}({frame}) was not applied: the item reports {edge} {now}")
    new_start, new_end = _span(clip)
    return {"item": clip.GetName(), "start": new_start, "end": new_end}


def decompose(resolve, timeline, track, item, linked=False, yes=False, move_map=()):
    """TimelineItem.DecomposeInPlace: replace a compound clip with the clips inside it."""
    if not yes:
        raise ResolveError("item decompose replaces the compound clip with its contents. Re-run with --yes to confirm")
    project = current_project(resolve)
    tl = find_timeline(project, timeline)
    clip = find_item(project, timeline, track, item)
    run = versions.method([clip], "DecomposeInPlace", "item decompose")
    moves = _check_map(tl, move_map)  # everything that can be refused is refused while the compound is still there
    name, key = clip.GetName(), clip.GetUniqueId()
    before = set(_tracks_of(tl))
    partners = [x for x in (clip.GetLinkedItems() or []) if linked and x.GetUniqueId() != key]
    path = backup_timeline(resolve, tl)
    ok = run(True) if linked else run()
    after = _tracks_of(tl)
    if key in after:
        raise ResolveError(f"DecomposeInPlace did nothing: '{name}' is still on the timeline (returned {ok!r}). "
                           "Is it a compound clip?")
    # a timeline nested as one clip is a video item plus an audio item: the call may only take one of them
    left = []
    for partner in partners:
        if partner.GetUniqueId() in after:
            label = after[partner.GetUniqueId()][0]
            partner.DecomposeInPlace()
            after = _tracks_of(tl)
            if partner.GetUniqueId() in after:
                left.append(f"{label} '{partner.GetName()}'")
    added = [{"track": label, "name": x.GetName(), "start": x.GetStart(), "end": x.GetEnd()}
             for uid, (label, row) in after.items() if uid not in before for x in row if x.GetUniqueId() == uid]
    if not added:
        raise ResolveError(f"'{name}' disappeared but no new item appeared: check the timeline (undo in Resolve). {restore_hint(path)}",
                           hint=restore_hint(path))
    try:
        moved = _move_new(tl, moves, before) if moves else []
    except ResolveError as err:
        raise ResolveError(f"'{name}' was decomposed, but {err}. {restore_hint(path)}", code=err.code, hint=restore_hint(path))
    return {"decomposed": name, "items": added, **({"moved": moved} if moved else {}), "backup": path,
            **({"warning": f"linked items not decomposed: {left}"} if left else {}),
            "note": "Effects and grades set on the compound itself are lost, and every track of the inner timeline "
                    "(B-roll, music) comes in: check the result"}


def _check_map(tl, pairs):
    """("video:2=video:3", "video:3=video:4") -> [("video", 3, 4), ("video", 2, 3)]: checked against the timeline and
    ordered so that a track is emptied before something else moves onto it."""
    pending = {}
    for pair in pairs:
        src, _, dst = pair.partition("=")
        (kind, a), (other, b) = parse_track(src, ("video", "audio")), parse_track(dst, ("video", "audio"))
        if kind != other or a == b or (kind, a) in pending:
            raise ResolveError(f"--move-map takes video:3=video:4 or audio:2=audio:3, each source once, got '{pair}'", code="bad_map")
        if b > tl.GetTrackCount(kind):
            raise ResolveError(f"No track {kind}:{b}: add it first (timeline add-track)", code="bad_track")
        pending[kind, a] = b
    if pending:
        versions.method([tl], "MoveItems", "item decompose --move-map", versions.V21_1_2)
    ordered = []
    while pending:
        ready = [(kind, a) for (kind, a), b in pending.items() if (kind, b) not in pending]
        if not ready:
            raise ResolveError(f"--move-map goes round in a circle: {list(pairs)}", code="bad_map")
        ordered += [(kind, a, pending.pop((kind, a))) for kind, a in ready]
    return ordered


def _move_new(tl, moves, before):
    """Put the items a decompose brought in on the mapped tracks (same frame, other track), one at a time. They are
    listed up front, so an item already moved is never picked up again; transitions follow their clips."""
    new = {(kind, src): [x for x in tl.GetItemListInTrack(kind, src) or [] if x.GetUniqueId() not in before and not is_transition(x)]
           for kind, src, _ in moves}
    leaving = {x.GetUniqueId() for row in new.values() for x in row}
    landing = {}  # (type, number): items that will be there, so two sources sent to one track cannot collide either
    for kind, src, dst in moves:
        there = landing.setdefault((kind, dst), [y for y in tl.GetItemListInTrack(kind, dst) or [] if y.GetUniqueId() not in leaving])
        for x in new[kind, src]:
            busy = [y for y in there if y.GetStart() < x.GetEnd() and y.GetEnd() > x.GetStart()]
            there.append(x)
            if busy:
                raise ResolveError(f"{kind}:{dst} is taken at frame {x.GetStart():g} by '{busy[0].GetName()}': no item was moved",
                                   code="would_overwrite")
    moved = []
    for kind, src, dst in moves:
        if not new[kind, src]:
            moved.append({"warning": f"no new item on {kind}:{src}: nothing moved for {kind}:{src}={kind}:{dst}"})
        for x in sorted(new[kind, src], key=lambda x: -x.GetStart()):
            start = x.GetStart()
            if not tl.MoveItems([x], {"startFrame": start, "trackIndex": dst}, False):
                raise ResolveError(f"MoveItems failed for '{x.GetName()}' ({kind}:{src} -> {dst}); {len(moved)} items already moved",
                                   code="move_failed")
            moved.append({"name": x.GetName(), "from": f"{kind}:{src}", "to": f"{kind}:{dst}", "start": start})
    return moved


def loudness(resolve, timeline, track, item, standard="EBU R128"):
    """Integrated loudness (LUFS) and true peak (dBFS) of an audio item, measured by Resolve."""
    project = current_project(resolve)
    tl = find_timeline(project, timeline)
    clip = find_item(project, timeline, track, item)
    analyze = versions.method([clip], "AnalyzeAudioLevels", "item loudness", versions.V21_1_2)
    modes = [m for m in (tl.GetNormalizeAudioModes() or []) if m not in ("Sample Peak Program", "True Peak")]
    if standard not in modes:
        raise ResolveError(f"Unknown standard '{standard}'. Valid: {modes}", code="bad_standard")
    levels = analyze(standard)
    if not levels or "Integrated" not in levels:
        raise ResolveError(f"AnalyzeAudioLevels('{standard}') returned nothing for '{clip.GetName()}': is it an audio item?")
    measured = levels["Integrated"] > -100.0
    return {"item": clip.GetName(), "standard": standard, "integrated_lufs": levels["Integrated"] if measured else None,
            "true_peak_dbfs": levels.get("TruePeak") if measured else None,
            **({} if measured else {"note": "no level measured (silent or empty clip)"})}
