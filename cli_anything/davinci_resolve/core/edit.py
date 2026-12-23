"""Editing the Edit page has and the scripting API does not: ripple cut, transitions, frame sheets."""
import os
import subprocess
import sys
from collections import Counter
import time

from cli_anything.davinci_resolve.core import keys
from cli_anything.davinci_resolve.core.timeline import (
    _restore_markers, _restore_marks, _rows, _timecode, backup_timeline, find_item, find_timeline,
    is_transition as _is_transition, parse_track, restore_hint,
)
from cli_anything.davinci_resolve.utils import versions as gate
from cli_anything.davinci_resolve.utils.resolve_backend import (
    ResolveError, current_project, current_timeline,
)

_AUDIO_TRANSITION = "Cross Fade 0 dB"
_VIDEO_TRANSITION = "Cross Dissolve"


def _spans(rows):
    """{(track type, index): [(start, end, name)]}, sorted."""
    return {key: sorted((x.GetStart(), x.GetEnd(), x.GetName()) for x in row) for key, row in rows.items()}


def _spanning(spans, frame):
    return [f"{t}:{n} '{name}'" for (t, n), row in spans.items() for s, e, name in row if s < frame < e]


# ---- ripple cut ----------------------------------------------------------------

def _razor(tl, base, frame):
    """Split every track at `frame`: a 1-frame insert cuts whatever it lands in, and ripple-deleting
    that one frame closes the hole again. Mark in/out is relative to the start, the playhead is not."""
    tl.SetMarkInOut(frame - base, frame - base)
    tl.SetCurrentTimecode(_timecode(tl, frame))
    made = None
    for _ in range(4):  # right after a page switch the Edit page is not ready and the insert returns None
        made = tl.InsertGeneratorIntoTimeline("Solid Color")
        if made is not None:
            break
        time.sleep(1)
    tl.ClearMarkInOut()
    if made is None:
        raise ResolveError(f"Could not split at frame {frame - base}: the insert failed", code="razor_failed")
    landed = made.GetStart(), made.GetEnd()
    if not tl.DeleteClips([made], True) or landed != (frame, frame + 1):
        raise ResolveError(f"Split at frame {frame - base} went wrong (helper clip on {landed[0] - base}-{landed[1] - base})",
                           code="razor_failed")


def _after_cut(spans, a, b):
    """Where every item must be once [a, b) is gone and the rest has closed up."""
    out = {}
    for key, row in spans.items():
        pieces = [(s, min(e, a), name) for s, e, name in row if s < a]
        pieces += [(max(s, b) - (b - a), e - (b - a), name) for s, e, name in row if e > b]
        out[key] = sorted(pieces)
    return out


def cut(resolve, start, end, yes=False, backup=None):
    """Remove timeline frames [start, end) from every track and close the gap, subtitles and markers included.

    Frames are relative to the timeline start, like marker frames. A .drt of the timeline is written first,
    and the result is compared item by item with what a clean cut must give.
    """
    if not yes:
        raise ResolveError("cut removes material from every track. Re-run with --yes to confirm")
    tl = current_timeline(resolve)
    if str(tl.GetSetting("timelineDropFrameTimecode")) == "1":
        raise ResolveError("Drop-frame timelines are not supported: the playhead cannot be placed exactly")
    base = tl.GetStartFrame()
    length = tl.GetEndFrame() - base
    if not 0 <= start < end <= length:
        raise ResolveError(f"Need 0 <= --from < --to <= {length}", code="bad_range")
    a, b = base + start, base + end
    rows = _rows(tl)
    locked = [f"{t}:{n}" for t, n in rows if tl.GetIsTrackLocked(t, n)]
    if locked:
        raise ResolveError(f"Locked tracks would fall out of sync: {locked}", code="track_locked",
                           hint="Unlock them (timeline track-lock) and retry")
    crossed = {}  # track: [(item number, transition)]
    for (t, n), row in rows.items():
        for i, x in enumerate(row, 1):
            if any(x.GetStart() < f < x.GetEnd() for f in (a, b)) and _is_transition(x):
                crossed.setdefault(f"{t}:{n}", []).append((i, x))
    if crossed:
        named = [f"{label} '{x.GetName()}' ({x.GetStart() - base:g}-{x.GetEnd() - base:g})" for label, found in crossed.items() for _, x in found]
        delete = "; ".join(f"timeline delete-clips --track {label} " + " ".join(f"--item {i}" for i, _ in found) + " --yes"
                           for label, found in crossed.items())
        raise ResolveError(f"The cut would go through a transition: {named}", code="inside_transition",
                           hint=f"Move --from/--to outside it, or delete it first: {delete}")
    before = _spans(rows)
    if not any(s < b and e > a for row in before.values() for s, e, _ in row):
        raise ResolveError(f"Nothing on any track between {start} and {end}", code="empty_range")
    split_subtitles = [name for (t, _), row in before.items() if t == "subtitle"
                       for s, e, name in row if s < a < e or s < b < e]
    markers = tl.GetMarkers() or {}

    path = backup_timeline(resolve, tl, backup)
    restore = restore_hint(path)

    resolve.OpenPage("edit")
    marks = tl.GetMarkInOut() or {}
    try:
        for frame in (b, a):
            if _spanning(_spans(_rows(tl)), frame):
                _razor(tl, base, frame)
        current = _spans(_rows(tl))
        whole = _spanning(current, a) + _spanning(current, b)
        if whole:
            raise ResolveError(f"These items did not split: {whole}. Nothing was removed", code="not_split")
        inside = [x for row in _rows(tl).values() for x in row if x.GetStart() >= a and x.GetEnd() <= b]
        if not tl.DeleteClips(inside, True):
            raise ResolveError("DeleteClips failed", code="delete_failed")
        got, want = _spans(_rows(tl)), _after_cut(before, a, b)
        wrong = [f"{t}:{n}" for t, n in want if got.get((t, n), []) != want[(t, n)]]
        if wrong:
            raise ResolveError(f"Tracks {wrong} are not where a clean cut puts them", code="layout_mismatch")
    except ResolveError as err:
        raise ResolveError(f"{err}. {restore}", code=err.code, hint=restore)
    finally:
        if marks.get("video", {}).get("out", end) < start:
            _restore_marks(tl, marks)
        tl.SetCurrentTimecode(_timecode(tl, a))

    kept = {f: m for f, m in markers.items() if f < start}
    kept.update({f - (end - start): m for f, m in markers.items() if f >= end})
    result = {"removed_frames": end - start, "from": start, "to": end, "items_removed": len(inside),
              "split_subtitles": split_subtitles, "markers_removed": sum(start <= f < end for f in markers),
              "backup": path}
    if (tl.GetMarkers() or {}) != kept:  # a marker on a cut point may not survive the split
        _restore_markers(tl, kept)
        result["markers_repaired"] = True
    return result


# ---- transitions ----------------------------------------------------------------

def add_transition(resolve, timeline, track, item, edge="end", duration=None, name=None, category=None,
                   align=None, with_audio=False, audio_name=None):
    """Transition on an edge of an item: a crossfade where a neighbour touches it, a fade where none does.

    With `with_audio` the linked audio gets an audio crossfade on the same edge.

    Measured on 21.2.1: on a free head only "right" works (also without unused media), on a free tail
    "left" fades inside the clip while "center"/"right" overhang it; `duration` must always be sent.
    """
    project = current_project(resolve)
    tl = find_timeline(project, timeline)
    kind, _ = parse_track(track, ("video", "audio"))
    target = find_item(project, timeline, track, item)
    if _is_transition(target):
        raise ResolveError(f"Item {item} on {track} is a transition: pick the clip next to it")
    gate.method([target], "AddTransition", "timeline add-transition", gate.V21_1)
    targets = [(target, kind)]
    if with_audio:
        linked = [x for x in target.GetLinkedItems() or [] if x.GetTrackTypeAndIndex()[0] == "audio"]
        if kind != "video" or not linked:
            raise ResolveError("--with-audio needs a video item with linked audio")
        targets += [(x, "audio") for x in linked]
    frames = duration or round(float(tl.GetSetting("timelineFrameRate")))
    rows = _rows(tl)

    plan, skipped = [], []  # plan: (clip, kind, options)
    for clip, clip_kind in targets:
        row = [x for x in rows[tuple(clip.GetTrackTypeAndIndex())] if x.GetUniqueId() != clip.GetUniqueId()]
        for side in ("start", "end") if edge == "both" else (edge,):
            point = clip.GetStart() if side == "start" else clip.GetEnd()
            if any(_is_transition(x) and x.GetStart() <= point <= x.GetEnd() for x in row):
                skipped.append(f"{clip.GetName()} {side}")  # already done: not an error
                continue
            neighbour = any(not _is_transition(x) and point == (x.GetEnd() if side == "start" else x.GetStart()) for x in row)
            if clip_kind == "video":
                wanted = {"type": name or _VIDEO_TRANSITION, "category": category or "simple"}
            else:
                wanted = {"type": (name if kind == "audio" else audio_name) or _AUDIO_TRANSITION, "category": "audio"}
            wanted.update(position=side, duration=frames,
                          alignment=align or ("center" if neighbour else "right" if side == "start" else "left"))
            plan.append((clip, clip_kind, wanted))

    made = []
    for clip, clip_kind, options in plan:
        done = clip.AddTransition(options)
        if done is None and not align and options["alignment"] == "center":
            # a centred transition needs unused media on both sides of the cut: fall back to one side
            for side in ("left", "right"):
                options = {**options, "alignment": side}
                done = clip.AddTransition(options)
                if done is not None:
                    break
        if done is None:
            if made:
                tl.DeleteClips([x for x, _, _ in made], False)
            raise ResolveError(
                f"AddTransition failed: '{options['type']}' at the {options['position']} of '{clip.GetName()}' "
                f"({options['alignment']}, {frames} frames). Nothing was added", code="transition_failed",
                hint="Unknown type name, or not enough unused media past the cut (try --align left/right or a shorter --duration)")
        made.append((done, clip_kind, options))
    result = {"added": [{"track": "{}:{}".format(*done.GetTrackTypeAndIndex()), "name": done.GetName(),
                         "start": done.GetStart(), "end": done.GetEnd(), "alignment": options["alignment"]}
                        for done, _, options in made]}
    if skipped:
        result["skipped_existing"] = skipped
    return result


def add_transitions_at_cuts(resolve, timeline, track, duration=None, name=None, category=None, align=None):
    """The same transition on every cut of a track (clips that touch). Done last cut first so the item
    numbers still to do do not shift; a cut that already has a transition is skipped."""
    tl = find_timeline(current_project(resolve), timeline)
    kind, number = parse_track(track, ("video", "audio"))
    items = tl.GetItemListInTrack(kind, number) or []
    cuts, previous = [], None  # 1-based index of the clip that starts at each cut
    for n, x in enumerate(items, 1):
        if _is_transition(x):
            continue
        if previous is not None and previous.GetEnd() == x.GetStart():
            cuts.append(n)
        previous = x
    if not cuts:
        raise ResolveError(f"No cuts on {track} (no two clips touch)", code="empty_range")
    added, skipped = [], 0
    for n in reversed(cuts):
        try:
            one = add_transition(resolve, timeline, track, n, "start", duration, name, category, align)
        except ResolveError as err:
            raise ResolveError(f"{err} ({len(added)} transitions already added: the cuts after item {n})",
                               code=err.code, hint=err.hint)
        added += one["added"]
        skipped += len(one.get("skipped_existing", []))
    return {"track": track, "cuts": len(cuts), "added": len(added), "skipped_existing": skipped,
            "transitions": sorted(added, key=lambda a: a["start"])}


# ---- frame sheets ---------------------------------------------------------------

def frames(resolve, path, at=(), cuts=False, max_dimension=2000, per_sheet=36):
    """Rendered timeline frames in a labelled grid: the chosen ones (relative to the start) and/or every cut."""
    tl = current_timeline(resolve)
    export = gate.method([tl], "ExportThumbnails", "timeline frames", gate.V21_2)
    base = tl.GetStartFrame()
    length = tl.GetEndFrame() - base
    outside = [f for f in at if not 0 <= f < length]
    if outside:
        raise ResolveError(f"Frames {outside} are outside the timeline (0-{length - 1})", code="bad_range")
    chosen = set(at)
    if cuts:
        edges = {0}
        for n in range(1, tl.GetTrackCount("video") + 1):
            for x in tl.GetItemListInTrack("video", n) or []:
                if not _is_transition(x):
                    edges |= {x.GetStart() - base, x.GetEnd() - base}
        chosen |= {f for f in edges if f < length}
    if not chosen:
        raise ResolveError("Pass --at F (repeatable) and/or --cuts")
    stem, ext = os.path.splitext(os.path.abspath(path))
    if ext.lower() not in (".png", ".jpg", ".jpeg"):
        raise ResolveError("The output must end in .png or .jpg")
    chosen = sorted(chosen)
    chunks = [chosen[i:i + per_sheet] for i in range(0, len(chosen), per_sheet)]
    sheets = []
    for n, chunk in enumerate(chunks, 1):
        out = stem + ext if len(chunks) == 1 else f"{stem}-{n}{ext}"
        result = export([{"frameOffset": f, "label": f"{f}  {_timecode(tl, base + f)}"} for f in chunk],
                        {"outputType": "file", "filePath": out, "maxDimension": max_dimension}) or {}
        if not result.get("success"):
            raise ResolveError(f"ExportThumbnails failed: {result.get('error')}")
        sheets.append({"path": out, "columns": result.get("columns"), "rows": result.get("rows"), "frames": chunk})
    return {"sheets": sheets}


# ---- AI Audio Assistant ---------------------------------------------------------
# The one thing here with no scripting API: it is driven with the keyboard (macOS only).

_AUTOMIX_KEY, _RETURN_KEY = keys.AUTOMIX_KEY, keys.RETURN_KEY
_osascript, _dialogs, _press, _wait = keys.osascript, keys.dialogs, keys.press, keys.wait


def _volumes(tl):
    return [(n, x.GetName(), x.GetStart(), x.GetProperty("AudioVolume") or 0.0)
            for n in range(1, tl.GetTrackCount("audio") + 1) for x in tl.GetItemListInTrack("audio", n) or []]


def _levels(rows):
    # no track number and no item id: both change when Auto Mix moves a clip to a "... Copy" track
    return Counter(row[1:] for row in rows)


def _transitions(tl):
    return sum(_is_transition(x) for (kind, _), row in _rows(tl).items() if kind == "audio" for x in row)


def _unlock_audio(tl, kept):
    """Unlock every locked audio track except those in `kept` (a Counter of track names)."""
    for n in range(1, tl.GetTrackCount("audio") + 1):
        if tl.GetIsTrackLocked("audio", n):
            name = tl.GetTrackName("audio", n)
            if kept[name] > 0:
                kept[name] -= 1
            else:
                tl.SetTrackLock("audio", n, False)


def automix(resolve, wait=600, track=None):
    """AI Audio Assistant "Auto Mix" on the current timeline (Control+M), with the delivery standard
    the dialog already shows. It sets the volume of every audio clip, replacing manual ones, and adds
    Cross Fade +3 dB (2 frames) between clips of the same track. Run it right after the cut, before SFX
    and music: later it would rewrite their levels too. Resolve may move clips to new "... Copy" tracks and
    reorder the audio tracks: read the timeline again afterwards.

    track="audio:N" mixes only that track: the other audio tracks are locked for the run and unlocked after
    (assumes Auto Mix skips locked tracks: check the result's "clips"). A .drt of the timeline is written first.
    If the mix is still running when `wait` ends, those tracks stay locked: unlocking them would let it change them."""
    keys.require_macos("automix")
    keys.require_unlocked("automix")
    tl = current_timeline(resolve)
    only = None
    if track is not None:
        _, only = parse_track(track, ("audio",))
        if only > tl.GetTrackCount("audio"):
            raise ResolveError(f"--track must be audio:N with N between 1 and {tl.GetTrackCount('audio')}", code="bad_track")
    before = _volumes(tl)
    if only and not any(n == only for n, *_ in before):
        raise ResolveError(f"{track} has no clips", code="empty_range")
    if not before:
        raise ResolveError("The current timeline has no audio clips", code="empty_range")
    if _dialogs():
        raise ResolveError("A dialog is already open in Resolve: close it and retry", code="dialog_open")
    fades = _transitions(tl)
    path = backup_timeline(resolve, tl)
    hint = restore_hint(path)
    page = resolve.GetCurrentPage()
    resolve.OpenPage("edit")
    # by name: Auto Mix moves clips to new "... Copy" tracks and renumbers the others
    kept = Counter(tl.GetTrackName("audio", n) for n in range(1, tl.GetTrackCount("audio") + 1)
                   if tl.GetIsTrackLocked("audio", n))
    locked = [n for n in range(1, tl.GetTrackCount("audio") + 1)
              if only and n != only and not tl.GetIsTrackLocked("audio", n)]
    running = False
    try:
        for n in locked:
            tl.SetTrackLock("audio", n, True)
        loose = [f"audio:{n}" for n in locked if not tl.GetIsTrackLocked("audio", n)]
        if loose:
            raise ResolveError(f"Could not lock {loose}: Auto Mix would change them too. Nothing was mixed", code="lock_failed")
        _press(_AUTOMIX_KEY)
        if not _wait(_dialogs, 10):
            raise ResolveError("Control+M opened no dialog", code="keys_failed",
                               hint="Control+M must be bound to AI Audio Assistant in Resolve's keyboard shortcuts")
        _press(_RETURN_KEY)
        if not _wait(lambda: not _dialogs(), wait):
            running = True
            still = f" Still locked: {', '.join(f'audio:{n}' for n in locked)} (then: timeline track-lock audio N --off)." if locked else ""
            raise ResolveError(f"Still working or waiting for an answer after {wait} s: look at Resolve.{still} {hint}",
                               code="timeout", hint=hint)
        # the mix can land well after the dialog is gone
        _wait(lambda: _levels(_volumes(current_timeline(resolve))) != _levels(before) and not _dialogs(), min(wait, 60))
    finally:
        if locked and not running:
            _unlock_audio(current_timeline(resolve), kept)
    after = _volumes(current_timeline(resolve))
    if page:
        resolve.OpenPage(page)
    unmatched, changed = _levels(before), []
    for n, name, start, v in after:
        if unmatched[name, start, v] > 0:
            unmatched[name, start, v] -= 1
        else:
            changed.append({"track": f"audio:{n}", "name": name, "volume": round(v, 1)})
    added = _transitions(current_timeline(resolve)) - fades
    result = {"timeline": current_timeline(resolve).GetName(), "changed": len(changed), "crossfades_added": added,
              "clips": changed, "backup": path}
    if not changed and not added:
        raise ResolveError("No clip volume or crossfade changed: Auto Mix did nothing (Resolve not focused, or nothing to mix). "
                           "Try --track audio:1, or a timeline duplicate with fewer tracks",
                           code="no_change")
    return result


def copy_mix(resolve, source, target, track="audio:1", offset=0):
    """Copy AudioVolume of every clip of `track` in timeline `source` to the clip of `target` that starts on the same
    frame (+ offset, timeline-relative). Transitions are not copied: use add-transitions on the target."""
    project = current_project(resolve)
    a, b = find_timeline(project, source), find_timeline(project, target)
    _, number = parse_track(track, ("audio",))

    def clips(tl):
        base = tl.GetStartFrame()
        row = tl.GetItemListInTrack("audio", number) or []
        return {x.GetStart() - base: x for x in row if not _is_transition(x)}

    src, dst = clips(a), clips(b)
    copied, missing, unchanged = [], [], 0
    for start, clip in sorted(src.items()):
        mate = dst.get(start + offset)
        if mate is None:
            missing.append(start)
            continue
        volume = clip.GetProperty("AudioVolume")
        if volume is None or mate.GetProperty("AudioVolume") == volume:
            unchanged += 1
            continue
        if not mate.SetProperty("AudioVolume", volume):
            raise ResolveError(f"SetProperty AudioVolume failed on '{mate.GetName()}' at frame {start + offset}")
        copied.append({"start": start + offset, "volume": volume})
    unmatched_target = sorted(set(dst) - {s + offset for s in src})
    if not copied and not unchanged:
        raise ResolveError("No clip of the target starts on the same frame as one of the source", code="no_match",
                           hint="Different cuts? Try --offset")
    return {"copied": len(copied), "unchanged": unchanged, "source_without_match": missing,
            "target_without_match": unmatched_target, "volumes": copied}


# ---- remove silence --------------------------------------------------------------

def remove_silence(resolve, timeline, track, item, threshold=-25.0, min_frames=None, pre_head=0, post_tail=0,
                   crossfade=False, yes=False, backup=None):
    """TimelineItem.RippleDeleteSilence on an audio clip: silent parts go, the rest closes up, linked video follows.

    A .drt backup comes first. Resolve once deleted the whole clip on one run in about eight, so the
    track is compared before and after: a vanished clip, or a True that changed nothing, is an error.
    """
    if not yes:
        raise ResolveError("remove-silence ripple-deletes parts of the clip and shifts later items. Re-run with --yes to confirm")
    kind, number = parse_track(track)
    if kind != "audio":
        raise ResolveError("remove-silence works on an audio item: pass --track audio:N", code="not_audio")
    if not -100.0 <= threshold <= 10.0:
        raise ResolveError("--threshold must be between -100 and 10 dB", code="bad_threshold")
    project = current_project(resolve)
    tl = find_timeline(project, timeline)
    clip = find_item(project, timeline, track, item)
    run = gate.method([clip], "RippleDeleteSilence", "timeline remove-silence", gate.V21_1_2)
    options = {"threshold": threshold, "preHead": pre_head, "postTail": post_tail, "crossFadeAudio": crossfade}
    if min_frames is not None:
        options["minimumToStrip"] = min_frames
    name = clip.GetName()
    touched = {(kind, number)} | {tuple(x.GetTrackTypeAndIndex()) for x in clip.GetLinkedItems() or []}
    locked = [f"{t}:{n}" for t, n in sorted(touched) if tl.GetIsTrackLocked(t, n)]
    if locked:
        raise ResolveError(f"Locked tracks would fall out of sync: {locked}", code="track_locked",
                           hint="Unlock them (timeline track-lock) and retry")

    def spans():
        return [(x.GetStart(), x.GetEnd()) for x in tl.GetItemListInTrack(kind, number) or []]

    before = spans()
    path = backup_timeline(resolve, tl, backup)
    restore = restore_hint(path)
    if not run(options):
        raise ResolveError(f"RippleDeleteSilence returned False for '{name}' (no silence found, or not an audio clip). {restore}",
                           code="silence_failed", hint=restore)
    after = spans()
    if after == before:
        raise ResolveError(f"Resolve reported success but nothing changed on {track}: no silence below {threshold:g} dB in '{name}'?",
                           code="no_change", hint="Try another --threshold or a shorter --min-frames")
    if len(after) < len(before):
        raise ResolveError(f"'{name}' disappeared from {track} ({len(before)} items before, {len(after)} after). {restore}",
                           code="clip_vanished", hint=restore)
    return {"clip": name, "track": track, "items_before": len(before), "items_after": len(after), "options": options,
            "backup": path}
