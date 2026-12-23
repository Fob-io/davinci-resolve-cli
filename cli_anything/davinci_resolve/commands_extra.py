"""CLI commands added on top of the core set: Fusion building, item properties/markers/takes/AI,
grade versions/nodes/groups, timeline versions, presets, settings, project library, media storage,
gallery albums and analysis. Registered onto the existing groups by `register`."""
import json
import signal
import subprocess
import time

import click

from cli_anything.davinci_resolve.core import audit, keys, color, compound, edit, effects, fusion, library, media, presets, render, timeline, titem
from cli_anything.davinci_resolve.core import timeline as timeline_core
from cli_anything.davinci_resolve.utils import turn
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError, connect
from cli_anything.davinci_resolve.utils.watchdog import DEFAULT_TIMEOUT, Guard, seconds_for


def _kv(pairs):
    """('Pan=10', 'Name=x') -> {'Pan': 10, 'Name': 'x'}; values parse as JSON when they can."""
    out = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep:
            raise click.BadParameter(f"'{pair}' is not KEY=VALUE")
        try:
            out[key] = json.loads(raw)
        except ValueError:
            out[key] = raw
    return out


def json_arg(raw, what):
    try:
        return json.loads(raw)
    except ValueError as e:  # also text that is not UTF-8
        raise click.BadParameter(f"{what} is not valid JSON: {e}")


def _yes(fn):
    return click.option("--yes", is_flag=True, help="Confirm the destructive action.")(fn)


class TrackNumber(click.ParamType):
    """A track of a type the command fixes: 2, video:2 or V2, all giving 2."""
    name = "track"

    def __init__(self, kind):
        self.kind = kind

    def convert(self, value, param, ctx):
        if isinstance(value, int):
            return value
        try:
            return timeline_core.parse_track(value, (self.kind,), self.kind)[1]
        except ResolveError as e:
            self.fail(str(e), param, ctx)


class ItemParam(click.ParamType):
    name = "N|@FRAME"

    def convert(self, value, param, ctx):
        if isinstance(value, int):
            return value
        text = str(value).strip()
        try:
            return timeline_core.AtFrame(int(text[1:])) if text.startswith("@") else int(text)
        except ValueError:
            self.fail(f"'{value}' is not N or @FRAME", param, ctx)


def register(cli, run, item_selector, groups):
    sel = item_selector
    comp_opt = click.option("--comp", help="Comp name or 1-based index (default: first).")

    # ---- fusion -----------------------------------------------------------------
    fg = groups["fusion"]

    @fg.command("add-comp")
    @sel
    @click.option("--file", "path", type=click.Path(), help="Import this .comp instead of creating an empty one.")
    @click.pass_context
    def _(ctx, timeline, track, item, path):
        """Add a Fusion comp to the item (empty, or imported from a .comp file)."""
        run(ctx, fusion.add_comp, timeline, track, item, path)

    @fg.command("export-comp")
    @sel
    @click.argument("path", type=click.Path())
    @click.option("--index", type=int, default=1, show_default=True, help="1-based comp index.")
    @click.pass_context
    def _(ctx, timeline, track, item, path, index):
        """Export a comp to a .comp file."""
        run(ctx, fusion.export_comp, timeline, track, item, path, index)

    @fg.command("delete-comp")
    @sel
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, name, yes):
        """Delete comp NAME."""
        run(ctx, fusion.delete_comp, timeline, track, item, name, yes)

    @fg.command("rename-comp")
    @sel
    @click.argument("old")
    @click.argument("new")
    @click.pass_context
    def _(ctx, timeline, track, item, old, new):
        """Rename a comp."""
        run(ctx, fusion.rename_comp, timeline, track, item, old, new)

    @fg.command("load-comp")
    @sel
    @click.argument("name")
    @click.pass_context
    def _(ctx, timeline, track, item, name):
        """Make comp NAME the active one."""
        run(ctx, fusion.load_comp, timeline, track, item, name)

    @fg.command("add-tool")
    @sel
    @comp_opt
    @click.argument("tool_id")
    @click.option("--x", type=float, default=-32768, help="Flow X (default: auto).")
    @click.option("--y", type=float, default=-32768)
    @click.pass_context
    def _(ctx, timeline, track, item, comp, tool_id, x, y):
        """Add a tool by id (Merge, Background, TextPlus, Transform, ...)."""
        run(ctx, fusion.add_tool, timeline, track, item, comp, tool_id, x, y)

    @fg.command("delete-tool")
    @sel
    @comp_opt
    @click.argument("tool")
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, comp, tool, yes):
        """Delete a tool from the comp."""
        run(ctx, fusion.delete_tool, timeline, track, item, comp, tool, yes)

    @fg.command("connect")
    @sel
    @comp_opt
    @click.argument("src")
    @click.argument("dst")
    @click.argument("dst_input")
    @click.pass_context
    def _(ctx, timeline, track, item, comp, src, dst, dst_input):
        """Wire SRC's output into DST's input DST_INPUT (e.g. Merge1 Background)."""
        run(ctx, fusion.connect_tools, timeline, track, item, comp, src, dst, dst_input)

    @fg.command("keyframe")
    @sel
    @comp_opt
    @click.argument("tool")
    @click.argument("input_name")
    @click.argument("frame", type=float)
    @click.argument("value")
    @click.pass_context
    def _(ctx, timeline, track, item, comp, tool, input_name, frame, value):
        """Set VALUE at comp FRAME, animating the input (BezierSpline) if needed."""
        run(ctx, fusion.keyframe, timeline, track, item, comp, tool, input_name, frame, _kv([f"v={value}"])["v"])

    @fg.command("save-tool")
    @sel
    @comp_opt
    @click.argument("tool")
    @click.argument("path", type=click.Path())
    @click.pass_context
    def _(ctx, timeline, track, item, comp, tool, path):
        """Save TOOL with its settings as a .setting macro file at PATH."""
        run(ctx, fusion.save_tool, timeline, track, item, comp, tool, path)

    @fg.command("dump")
    @sel
    @comp_opt
    @click.option("--all", "show_all", is_flag=True, help="Every input, not only the changed or connected ones.")
    @click.pass_context
    def _(ctx, timeline, track, item, comp, show_all):
        """Whole comp in one go: each tool with inputs that differ from default, and its connections."""
        run(ctx, fusion.dump, timeline, track, item, comp, show_all)

    @fg.command("bbox")
    @sel
    @comp_opt
    @click.argument("tool")
    @click.option("--frame", type=float, help="Comp frame to evaluate (default: current).")
    @click.pass_context
    def _(ctx, timeline, track, item, comp, tool, frame):
        """Rendered extent of TOOL's output: canvas size and content box in pixels (e.g. width of a Text+)."""
        run(ctx, fusion.bbox, timeline, track, item, comp, tool, frame)

    # ---- timeline: versions, structure, item operations ----------------------------
    tg = groups["timeline"]

    @tg.command("insert-title")
    @click.argument("name")
    @click.option("--track", type=TrackNumber("video"), default=1, show_default=True, help="Video track (2 or video:2).")
    @click.option("--at", type=int, default=0, show_default=True, help="Timeline-relative start frame.")
    @click.option("--duration", type=int, help="Length in frames (default 150).")
    @click.option("--kind", type=click.Choice(["fusion-title", "title", "generator", "fusion-generator"]), default="fusion-title", show_default=True)
    @click.option("--text", help="Text+ text (compound and native modes).")
    @click.option("--mode", type=click.Choice(["compound", "native", "ripple"]), default="native", show_default=True,
                  help="native: a real editable title on the track, made past the end and moved into place, no ripple. "
                       "compound: made in a scratch timeline, wrapped in a compound clip, appended at an exact frame, never ripples. "
                       "ripple: native Resolve insert; it can shift or trim other tracks and subtitles even when locked.")
    @click.pass_context
    def _(ctx, name, track, at, duration, kind, text, mode):
        """Place a title or generator (e.g. --kind generator "Solid Color") on a track at a frame."""
        if mode == "ripple":
            run(ctx, timeline.insert_title, name, track, at, duration, kind)
        elif mode == "native":
            run(ctx, timeline.insert_native, name, track, at, duration, kind, text)
        else:
            run(ctx, timeline.insert_compound, name, track, at, duration, kind, text)

    @tg.command("cut")
    @click.option("--from", "start", type=int, required=True, help="First frame to remove, relative to the timeline start.")
    @click.option("--to", "end", type=int, required=True, help="First frame to keep after it.")
    @click.option("--backup", type=click.Path(), help="Where to write the .drt backup (default: ~/.cli-anything-davinci-resolve/backups).")
    @_yes
    @click.pass_context
    def _(ctx, start, end, backup, yes):
        """Ripple cut: remove frames [FROM, TO) from every track and close the gap."""
        run(ctx, edit.cut, start, end, yes, backup)

    @tg.command("remove-silence")
    @click.option("--track", required=True, help="Audio track like audio:1.")
    @click.option("--item", type=ItemParam(), required=True, help="Item on the track, N or @FRAME.")
    @click.option("--timeline", help="Timeline name (default: current).")
    @click.option("--threshold", type=float, default=-25.0, show_default=True, help="Silence level in dB (-100 to 10).")
    @click.option("--min-frames", type=click.IntRange(min=1), help="Shortest silence to remove, in frames (default: one second).")
    @click.option("--pre-head", type=click.IntRange(min=0), default=0, show_default=True, help="Frames of silence kept before speech.")
    @click.option("--post-tail", type=click.IntRange(min=0), default=0, show_default=True, help="Frames of silence kept after speech.")
    @click.option("--crossfade", is_flag=True, help="Cross-fade the audio at the new cuts.")
    @click.option("--backup", type=click.Path(), help="Where to write the .drt backup (default: ~/.cli-anything-davinci-resolve/backups).")
    @_yes
    @click.pass_context
    def _(ctx, track, item, timeline, threshold, min_frames, pre_head, post_tail, crossfade, backup, yes):
        """Cut the silences out of an audio clip and close the gaps (RippleDeleteSilence), with backup and vanish check."""
        run(ctx, edit.remove_silence, timeline, track, item, threshold, min_frames, pre_head, post_tail, crossfade, yes, backup)

    @tg.command("add-transition")
    @sel
    @click.option("--edge", type=click.Choice(["start", "end", "both"]), default="end", show_default=True)
    @click.option("--duration", type=click.IntRange(min=1), help="Frames (default: 1 second).")
    @click.option("--type", "name", help="Transition name (default: 'Cross Dissolve' on video, 'Cross Fade 0 dB' on audio).")
    @click.option("--category", type=click.Choice(["simple", "fusion", "ofx"]), help="Video transitions only (default: simple).")
    @click.option("--align", type=click.Choice(["left", "center", "right"]),
                  help="Against the edge: left ends there, right starts there (default: center at a cut, a fade elsewhere).")
    @click.option("--with-audio", is_flag=True, help="Also crossfade the linked audio.")
    @click.option("--audio-type", help="With --with-audio: the audio transition name.")
    @click.pass_context
    def _(ctx, timeline, track, item, edge, duration, name, category, align, with_audio, audio_type):
        """Video or audio transition on an item: crossfade at a cut, fade in/out on a free edge."""
        run(ctx, edit.add_transition, timeline, track, item, edge, duration, name, category, align, with_audio, audio_type)

    @tg.command("add-transitions")
    @click.option("--timeline", help="Default: current.")
    @click.option("--track", required=True, metavar="audio:N|video:N")
    @click.option("--type", "name", help="Transition name (default: 'Cross Dissolve' on video, 'Cross Fade 0 dB' on audio).")
    @click.option("--category", type=click.Choice(["simple", "fusion", "ofx"]), help="Video transitions only.")
    @click.option("--duration", type=click.IntRange(min=1), help="Frames (default: 1 second).")
    @click.option("--align", type=click.Choice(["left", "center", "right"]))
    @click.pass_context
    def _(ctx, timeline, track, name, category, duration, align):
        """The same transition on every cut of a track, e.g. --track audio:1 --type "Cross Fade +3 dB" --duration 2."""
        run(ctx, edit.add_transitions_at_cuts, timeline, track, duration, name, category, align)

    def _batch_selector(fn):
        for opt in reversed((
            click.option("--timeline", help="Default: current."),
            click.option("--track", default="video:1", show_default=True),
            click.option("--item", type=ItemParam(), help="One item (N or @FRAME). Default: every item of the track."),
        )):
            fn = opt(fn)
        return fn

    @tg.command("flatten-multicam")
    @_batch_selector
    @click.option("--grade", type=click.Choice(["retain", "copy"]), default="retain", show_default=True,
                  help="retain: keep the angle's grade. copy: copy the multicam item's grade.")
    @click.pass_context
    def _(ctx, timeline, track, item, grade):
        """Multicam item(s) become plain clips of their active angle (linked audio stays multicam). Resolve 21.2+."""
        run(ctx, titem.flatten_multicam, timeline, track, item, grade)

    @tg.command("smart-reframe")
    @_batch_selector
    @click.option("--wait", type=click.IntRange(min=1), default=300, show_default=True, help="Seconds to wait in total.")
    @click.pass_context
    def _(ctx, timeline, track, item, wait):
        """Smart Reframe on one item or all of a track, waiting for each job (Studio)."""
        run(ctx, titem.smart_reframe_batch, timeline, track, item, wait)

    @tg.command("copy-mix")
    @click.option("--from", "source", required=True, help="Timeline to copy the volumes from.")
    @click.option("--to", "target", required=True, help="Timeline that receives them.")
    @click.option("--track", default="audio:1", show_default=True)
    @click.option("--offset", type=int, default=0, show_default=True, help="Frames added to the source start to find the mate.")
    @click.pass_context
    def _(ctx, source, target, track, offset):
        """Copy clip volumes between two timelines, matching clips by start frame (crossfades: use add-transitions)."""
        run(ctx, edit.copy_mix, source, target, track, offset)

    @tg.command("audit-cuts")
    @click.option("--timeline", help="Default: current.")
    @click.option("--track", default="audio:1", show_default=True)
    @click.option("--threshold", type=float, default=-45.0, show_default=True, help="dBFS below which it is silence.")
    @click.option("--min-pause", type=float, default=0.5, show_default=True, help="Seconds of inner silence to report.")
    @click.pass_context
    def _(ctx, timeline, track, threshold, min_pause):
        """Heads, tails and inner pauses of each spoken clip. Read-only, needs ffmpeg.

        Levels are the RMS in dBFS of 10 ms windows of the SOURCE file, mixed down to mono 16 kHz: clip volume, EQ and effects
        on the timeline are not counted. One window above --threshold is enough to count as voice, so a click or a noisy
        room hides a silence: raise --threshold for a hot microphone. A clip that cannot be measured is flagged, the rest goes on.
        A clip synced to external audio may be measured on the camera file's own sound."""
        run(ctx, audit.audit, timeline, track, threshold, min_pause)

    @tg.command("automix")
    @click.option("--wait", type=click.IntRange(min=1), default=600, show_default=True, help="Seconds to wait for the mix.")
    @click.option("--track", metavar="audio:N", help="Mix only this audio track (the others are locked during the run).")
    @click.pass_context
    def _(ctx, wait, track):
        """AI Audio Assistant auto mix (Control+M, macOS): takes the keyboard for a few seconds.

        Sets every clip volume and adds Cross Fade +3 dB (2 frames) between clips of a track. Run it right
        after the cut, before SFX and music. Exits 1 (no_change) if no volume changed."""
        run(ctx, edit.automix, wait, track)

    @tg.command("frames")
    @click.argument("path", type=click.Path())
    @click.option("--at", type=int, multiple=True, help="Timeline-relative frame (repeatable).")
    @click.option("--cuts", is_flag=True, help="Every video cut.")
    @click.option("--max-dimension", type=click.IntRange(min=200), default=2000, show_default=True, help="Longest side of a sheet.")
    @click.option("--per-sheet", type=click.IntRange(min=1), default=36, show_default=True)
    @click.pass_context
    def _(ctx, path, at, cuts, max_dimension, per_sheet):
        """Grid image of timeline frames, labelled with frame and timecode (PATH .png or .jpg)."""
        run(ctx, edit.frames, path, at, cuts, max_dimension, per_sheet)

    @tg.command("fusion-clip")
    @click.option("--track", default="video:1", show_default=True, help="Track like video:1.")
    @click.option("--item", "items", type=ItemParam(), multiple=True, required=True, help="Item, N or @FRAME (repeatable).")
    @click.pass_context
    def _(ctx, track, items):
        """Turn the given items into one Fusion clip (CreateFusionClip)."""
        run(ctx, timeline.fusion_clip, track, list(items))

    @tg.command("versions")
    @click.argument("name", required=False)
    @click.pass_context
    def _(ctx, name):
        """Timelines named 'NAME', 'NAME v2', 'NAME v3'... (default: current timeline)."""
        run(ctx, timeline.versions, name)

    @tg.command("snapshot")
    @click.option("--timeline", "source", help="Timeline to copy (default: current).")
    @click.pass_context
    def _(ctx, source):
        """Duplicate the timeline as the next free 'NAME vN' (named version snapshot)."""
        run(ctx, timeline.snapshot, source)

    @tg.command("duplicate")
    @click.argument("new_name")
    @click.option("--timeline", "source", help="Timeline to copy (default: current).")
    @click.option("--tracks", help="Keep only these tracks, e.g. V1,A1 (the others are deleted from the copy).")
    @click.pass_context
    def _(ctx, new_name, source, tracks):
        """Duplicate a timeline under NEW_NAME, optionally keeping only some tracks."""
        run(ctx, timeline.duplicate, new_name, source, tracks)

    @tg.command("rename")
    @click.argument("new_name")
    @click.option("--timeline", "source", help="Timeline to rename (default: current).")
    @click.pass_context
    def _(ctx, new_name, source):
        """Rename a timeline."""
        run(ctx, timeline.rename, new_name, source)

    @tg.command("delete")
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, name, yes):
        """Delete a timeline (its clips stay in the media pool)."""
        run(ctx, timeline.delete_timeline, name, yes)

    @tg.command("insert")
    @click.argument("kind", type=click.Choice(["generator", "fusion-generator", "title", "fusion-title", "ofx-generator"]))
    @click.argument("name")
    @click.pass_context
    def _(ctx, kind, name):
        """Insert a generator or title at the playhead."""
        run(ctx, timeline.insert, kind, name)

    @tg.command("delete-track")
    @click.argument("track_type", type=click.Choice(["video", "audio", "subtitle"]))
    @click.argument("index", type=int)
    @_yes
    @click.pass_context
    def _(ctx, track_type, index, yes):
        """Delete a track and its clips."""
        run(ctx, timeline.delete_track, track_type, index, yes)

    @tg.command("track-lock")
    @click.argument("track_type", type=click.Choice(["video", "audio", "subtitle"]))
    @click.argument("index", type=int)
    @click.option("--off", is_flag=True, help="Unlock instead of lock.")
    @click.pass_context
    def _(ctx, track_type, index, off):
        """Lock (or unlock) a track."""
        run(ctx, timeline.track_lock, track_type, index, not off)

    @tg.command("track-name")
    @click.argument("track_type", type=click.Choice(["video", "audio", "subtitle"]))
    @click.argument("index", type=int)
    @click.argument("name")
    @click.pass_context
    def _(ctx, track_type, index, name):
        """Rename a track."""
        run(ctx, timeline.track_name, track_type, index, name)

    @tg.command("insert-gap")
    @click.option("--timeline", help="Default: current.")
    @click.option("--at", type=click.IntRange(min=0), required=True, help="Timeline-relative frame where the space opens.")
    @click.option("--frames", type=click.IntRange(min=1), required=True)
    @click.option("--exclude", multiple=True, metavar="audio:N", help="Track that stays put (repeatable), e.g. the music.")
    @click.option("--backup", type=click.Path(), help="Where to write the .drt backup (default: ~/.cli-anything-davinci-resolve/backups).")
    @_yes
    @click.pass_context
    def _(ctx, timeline, at, frames, exclude, backup, yes):
        """Open empty space: items from --at on, subtitles included, move right (last first, count checked), markers follow."""
        run(ctx, timeline_core.insert_gap, at, frames, exclude, timeline, yes, backup)

    @tg.command("move-items")
    @click.option("--track", default="video:1", show_default=True, help="Track like video:1.")
    @click.option("--item", "items", type=ItemParam(), multiple=True, required=True, help="Item, N or @FRAME (repeatable).")
    @click.option("--to", "to", type=int, required=True, help="New start of the leftmost item: absolute frame, like 'start' in timeline items.")
    @click.option("--to-track", help="Move the selected items to this track of the same type (2 or video:2).")
    @click.option("--timeline", "timeline_name", help="Timeline name (default: current).")
    @click.pass_context
    def _(ctx, track, items, to, to_track, timeline_name):
        """Move clips and their linked items; refuses taken destinations. Markers and unlinked subtitles stay put."""
        run(ctx, timeline.move_items, track, list(items), to, to_track, timeline_name)

    @tg.command("delete-clips")
    @click.option("--track", required=True, help="Track like video:1.")
    @click.option("--item", "items", type=ItemParam(), multiple=True, required=True, help="Item, N or @FRAME (repeatable). Transitions count as items.")
    @click.option("--ripple", is_flag=True, help="Close the gap.")
    @_yes
    @click.pass_context
    def _(ctx, track, items, ripple, yes):
        """Delete clips from the current timeline."""
        run(ctx, timeline.delete_clips, track, items, ripple, yes)

    @cli.group("item")
    def ig():
        """Timeline item properties, speed, fades, flags, markers, takes and AI tools."""

    @ig.command("props")
    @sel
    @click.option("--key", "keys", multiple=True, help="Only these properties (repeatable).")
    @click.option("--set", "sets", multiple=True, help="KEY=VALUE to write (repeatable), e.g. --set ZoomX=1.2.")
    @click.pass_context
    def _(ctx, timeline, track, item, keys, sets):
        """Read (Pan, Tilt, ZoomX, Opacity, CropLeft...) or write properties."""
        if sets:
            run(ctx, titem.set_props, timeline, track, item, _kv(sets))
        else:
            run(ctx, titem.get_props, timeline, track, item, keys)

    @ig.command("speed")
    @sel
    @click.option("--set", "new", help='JSON, e.g. \'{"Percentage": 50}\' (also PitchCorrection, StretchKeyframesToFit, RippleTimeline).')
    @click.pass_context
    def _(ctx, timeline, track, item, new):
        """Read or set the retime speed."""
        run(ctx, titem.speed, timeline, track, item, json_arg(new, "--set") if new else None)

    @ig.command("enable")
    @sel
    @click.option("--off", is_flag=True, help="Disable the clip.")
    @click.pass_context
    def _(ctx, timeline, track, item, off):
        """Enable (or disable) a clip."""
        run(ctx, titem.enable, timeline, track, item, not off)

    def trim_command(edge):
        @ig.command(f"set-{edge}", help=f"Move the item's {edge} to FRAME (absolute, like '{edge}' in timeline items). Resolve 21.2.1+.")
        @sel
        @click.argument("frame", type=float)
        @click.option("--subframe", is_flag=True, help="Allow a fractional FRAME (subframePrecision).")
        @click.option("--no-linked", is_flag=True, help="Leave linked items (e.g. the audio) where they are.")
        @click.option("--overwrite", is_flag=True, help="Allow extending over adjacent clips, which OVERWRITES them.")
        @click.pass_context
        def _(ctx, timeline, track, item, frame, subframe, no_linked, overwrite):
            run(ctx, titem.set_edge, timeline, track, item, edge, frame, subframe, not no_linked, overwrite)

    trim_command("start")
    trim_command("end")

    @ig.command("decompose")
    @sel
    @click.option("--linked", is_flag=True, help="Also decompose the linked items.")
    @click.option("--move-map", multiple=True, metavar="video:3=video:4",
                  help="After the decompose, move the new items from one track to another (repeatable), e.g. video:3=video:4 audio:2=audio:3.")
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, linked, move_map, yes):
        """Replace a compound clip with the clips inside it (DecomposeInPlace). Resolve 21.2.1+."""
        run(ctx, titem.decompose, timeline, track, item, linked, yes, move_map)

    @ig.command("loudness")
    @sel
    @click.option("--standard", default="EBU R128", show_default=True, help="Loudness standard from the timeline's normalize modes.")
    @click.pass_context
    def _(ctx, timeline, track, item, standard):
        """Measure an audio item: integrated LUFS and true peak (AnalyzeAudioLevels)."""
        run(ctx, titem.loudness, timeline, track, item, standard)

    @ig.command("by-id")
    @click.argument("unique_ids", nargs=-1, required=True)
    @click.option("--timeline", help="Timeline name (default: current).")
    @click.pass_context
    def _(ctx, unique_ids, timeline):
        """Timeline items with these unique IDs. Resolve 21.2.1+."""
        run(ctx, timeline_core.items_by_id, unique_ids, timeline)

    @tg.command("by-id")
    @click.argument("unique_id")
    @click.pass_context
    def _(ctx, unique_id):
        """The timeline with this unique ID. Resolve 21.2.1+."""
        run(ctx, timeline.by_id, unique_id)

    @tg.command("import")
    @click.argument("path", type=click.Path())
    @click.option("--name", help="Name of the new timeline (not for .drt).")
    @click.option("--no-set-project-settings", is_flag=True,
                  help="Do not adapt the project settings to the imported timeline (Resolve 21.2.1+, where adapting is the default).")
    @click.pass_context
    def _(ctx, path, name, no_set_project_settings):
        """Create a timeline from an AAF/EDL/XML/FCPXML/DRT/ADL/OTIO file."""
        run(ctx, timeline.import_file, path, name, no_set_project_settings)

    @groups["media"].command("rename-bin")
    @click.argument("path")
    @click.argument("new_name")
    @click.pass_context
    def _(ctx, path, new_name):
        """Rename the bin at PATH (e.g. Footage/Day1). Resolve 21.2.1+."""
        run(ctx, media.rename_bin, path, new_name)

    @groups["render"].command("workstations")
    @click.pass_context
    def _(ctx):
        """Remote rendering workstations. Resolve 21.2.1+."""
        run(ctx, render.workstations)

    @groups["render"].command("get-workstation")
    @click.argument("job_id")
    @click.pass_context
    def _(ctx, job_id):
        """Workstation assigned to render job JOB_ID. Resolve 21.2.1+."""
        run(ctx, render.get_workstation, job_id)

    @groups["render"].command("set-workstation")
    @click.argument("job_id")
    @click.argument("hostname")
    @click.pass_context
    def _(ctx, job_id, hostname):
        """Assign job JOB_ID to HOSTNAME ("" = local, "*" = any remote). Resolve 21.2.1+."""
        run(ctx, render.set_workstation, job_id, hostname)

    @ig.group("effects")
    def effects_group():
        """Fusion / OFX / audio effects on a clip: list, add, delete, enable, move."""

    cat_opt = click.option("--category", type=click.Choice(list(effects.CATEGORIES)), required=True)
    idx_arg = click.argument("index", type=int)

    @effects_group.command("list")
    @sel
    @click.option("--category", type=click.Choice(list(effects.CATEGORIES)), help="Only this category (default: all).")
    @click.pass_context
    def _(ctx, timeline, track, item, category):
        """Effects applied to the clip with category, index (per category), name, id, enabled."""
        run(ctx, effects.list_effects, timeline, track, item, category)

    @effects_group.command("add")
    @sel
    @cat_opt
    @click.argument("effect_id")
    @click.pass_context
    def _(ctx, timeline, track, item, category, effect_id):
        """Apply EFFECT_ID (e.g. 'Resolve FX/Resolve FX Blur/Lens Blur'; find ids with: effects search)."""
        run(ctx, effects.add, timeline, track, item, category, effect_id)

    @effects_group.command("delete")
    @sel
    @cat_opt
    @idx_arg
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, category, index, yes):
        """Remove effect INDEX of the category."""
        run(ctx, effects.delete, timeline, track, item, category, index, yes)

    @effects_group.command("enable")
    @sel
    @cat_opt
    @idx_arg
    @click.option("--off", is_flag=True, help="Disable the effect.")
    @click.pass_context
    def _(ctx, timeline, track, item, category, index, off):
        """Enable (or disable) effect INDEX of the category."""
        run(ctx, effects.enable, timeline, track, item, category, index, not off)

    @effects_group.command("move")
    @sel
    @cat_opt
    @idx_arg
    @click.argument("to", type=int)
    @click.pass_context
    def _(ctx, timeline, track, item, category, index, to):
        """Move effect INDEX to position TO (1-based, same category)."""
        run(ctx, effects.move, timeline, track, item, category, index, to)

    @ig.command("fades")
    @sel
    @click.option("--fade-in", type=int, help="Frames.")
    @click.option("--fade-out", type=int, help="Frames.")
    @click.pass_context
    def _(ctx, timeline, track, item, fade_in, fade_out):
        """Read or set audio fades."""
        run(ctx, titem.fades, timeline, track, item, fade_in, fade_out)

    @ig.command("color")
    @sel
    @click.argument("color_name", required=False)
    @click.option("--clear", is_flag=True)
    @click.pass_context
    def _(ctx, timeline, track, item, color_name, clear):
        """Read, set or clear the timeline clip color."""
        run(ctx, titem.clip_color, timeline, track, item, color_name, clear)

    @ig.command("flags")
    @sel
    @click.option("--add", help="Flag color to add.")
    @click.option("--clear", "clear_flag", help="Flag color to clear, or All.")
    @click.pass_context
    def _(ctx, timeline, track, item, add, clear_flag):
        """List, add or clear flags."""
        run(ctx, titem.flags, timeline, track, item, add, clear_flag)

    @ig.command("export-frame")
    @sel
    @click.argument("path", type=click.Path())
    @click.option("--offset", type=int, default=0, show_default=True, help="Frame offset inside the item.")
    @click.pass_context
    def _(ctx, timeline, track, item, path, offset):
        """Export one frame of the item as an image."""
        run(ctx, titem.export_frame, timeline, track, item, offset, path)

    @ig.command("takes")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """List takes."""
        run(ctx, titem.takes, timeline, track, item)

    @ig.command("take-select")
    @sel
    @click.argument("index", type=int)
    @click.pass_context
    def _(ctx, timeline, track, item, index):
        """Select take INDEX."""
        run(ctx, titem.take_select, timeline, track, item, index)

    @ig.command("take-add")
    @sel
    @click.argument("clip")
    @click.option("--start", type=int)
    @click.option("--end", type=int)
    @click.pass_context
    def _(ctx, timeline, track, item, clip, start, end):
        """Add media pool clip CLIP as a take."""
        run(ctx, titem.take_add, timeline, track, item, clip, start, end)

    @ig.command("take-delete")
    @sel
    @click.argument("index", type=int)
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, index, yes):
        """Delete take INDEX."""
        run(ctx, titem.take_delete, timeline, track, item, index, yes)

    @ig.command("take-finalize")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """Finalize the selected take."""
        run(ctx, titem.take_finalize, timeline, track, item)

    @ig.command("ai")
    @sel
    @click.argument("action", type=click.Choice(["magic-mask", "regenerate-mask", "stabilize", "smart-reframe"]))
    @click.option("--mode", type=click.Choice(["F", "B", "BI"]), help="Magic mask direction.")
    @click.pass_context
    def _(ctx, timeline, track, item, action, mode):
        """Resolve AI tools on the item (Studio)."""
        run(ctx, titem.ai, timeline, track, item, action, mode)

    @ig.command("markers")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """Markers on the timeline item."""
        run(ctx, titem.list_markers, timeline, track, item)

    @ig.command("marker-add")
    @sel
    @click.argument("frame", type=int)
    @click.option("--color", default="Blue", show_default=True)
    @click.option("--name", default="")
    @click.option("--note", default="")
    @click.option("--duration", type=int, default=1, show_default=True)
    @click.option("--custom", help="Custom data string.")
    @click.pass_context
    def _(ctx, timeline, track, item, frame, color, name, note, duration, custom):
        """Add a marker at FRAME (offset inside the item)."""
        run(ctx, titem.add_marker, timeline, track, item, None, frame, color, name, note, duration, custom)

    @ig.command("marker-delete")
    @sel
    @click.option("--frame", type=int)
    @click.option("--color", help="Marker color, or All.")
    @click.option("--custom")
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, frame, color, custom, yes):
        """Delete markers on the item by frame, color or custom data."""
        if not yes:
            raise click.UsageError("marker-delete needs --yes")
        run(ctx, titem.delete_marker, timeline, track, item, None, frame, color, custom)

    # media pool clip markers
    mg = groups["media"]

    @mg.command("replace")
    @click.argument("clip")
    @click.argument("path", type=click.Path())
    @click.option("--keep-subclip", is_flag=True, help="ReplaceClipPreserveSubClip: keep the sub-clip extents.")
    @click.pass_context
    def _(ctx, clip, path, keep_subclip):
        """Point media-pool CLIP at the file PATH; timeline items keep working (same path = re-read it)."""
        run(ctx, media.replace_clip, clip, path, keep_subclip)

    @mg.command("markers")
    @click.argument("clip")
    @click.pass_context
    def _(ctx, clip):
        """Markers on a media pool clip."""
        run(ctx, titem.list_markers, None, None, None, clip)

    @mg.command("marker-add")
    @click.argument("clip")
    @click.argument("frame", type=int)
    @click.option("--color", default="Blue", show_default=True)
    @click.option("--name", default="")
    @click.option("--note", default="")
    @click.option("--duration", type=int, default=1, show_default=True)
    @click.option("--custom")
    @click.pass_context
    def _(ctx, clip, frame, color, name, note, duration, custom):
        """Add a marker on a media pool clip."""
        run(ctx, titem.add_marker, None, None, None, clip, frame, color, name, note, duration, custom)

    @mg.command("marker-delete")
    @click.argument("clip")
    @click.option("--frame", type=int)
    @click.option("--color")
    @click.option("--custom")
    @_yes
    @click.pass_context
    def _(ctx, clip, frame, color, custom, yes):
        """Delete markers on a media pool clip."""
        if not yes:
            raise click.UsageError("marker-delete needs --yes")
        run(ctx, titem.delete_marker, None, None, None, clip, frame, color, custom)

    @mg.command("analyze")
    @click.argument("action", type=click.Choice(
        ["transcribe", "clear-transcript", "classify-audio", "clear-classification", "intellisearch", "slate"]))
    @click.option("--clip")
    @click.option("--bin", "bin_path")
    @click.option("--faces", is_flag=True, help="intellisearch: identify faces.")
    @click.option("--better", is_flag=True, help="intellisearch: better (slower) mode.")
    @click.option("--slate-color", default="Blue", show_default=True)
    @click.option("--speakers", is_flag=True, help="transcribe: speaker detection.")
    @_yes
    @click.pass_context
    def _(ctx, action, clip, bin_path, faces, better, slate_color, speakers, yes):
        """Run an analysis on a clip or bin (async: poll with `analysis status`). clear-* needs --yes."""
        run(ctx, library.analyze, action, clip, bin_path, faces, better, slate_color, speakers, False, yes)

    # ---- color: versions, nodes, groups ---------------------------------------------
    cg = groups["color"]

    @cg.command("versions")
    @sel
    @click.option("--remote", is_flag=True)
    @click.pass_context
    def _(ctx, timeline, track, item, remote):
        """Grade versions of the item."""
        run(ctx, color.versions, timeline, track, item, remote)

    def version_cmd(name, fn, args, confirm=False):
        def cmd(**kw):
            extra = [kw["yes"]] if confirm else []
            run(click.get_current_context(), fn, kw["timeline"], kw["track"], kw["item"],
                *[kw[a] for a in args], kw["remote"], *extra)
        cmd.__doc__ = f"{name.replace('-', ' ').capitalize()} on the item's grade."
        if confirm:
            cmd = _yes(cmd)
        cmd = click.option("--remote", is_flag=True)(cmd)
        for a in reversed(args):
            cmd = click.argument(a)(cmd)
        cmd = sel(cmd)
        cg.command(name)(cmd)

    version_cmd("version-add", color.version_add, ("name",))
    version_cmd("version-load", color.version_load, ("name",))
    version_cmd("version-rename", color.version_rename, ("old", "new"))
    version_cmd("version-delete", color.version_delete, ("name",), confirm=True)

    @cg.command("node-set")
    @sel
    @click.argument("index", type=int)
    @click.option("--label")
    @click.option("--color", "node_color", help="Node color name ('' clears).")
    @click.option("--enable/--disable", "enabled", default=None)
    @click.option("--lut", help="LUT path (relative to Resolve's LUT folder, or absolute).")
    @click.option("--layer", type=int, default=1)
    @click.pass_context
    def _(ctx, timeline, track, item, index, label, node_color, enabled, lut, layer):
        """Edit node INDEX: label, color, enabled, LUT."""
        run(ctx, color.node_set, timeline, track, item, index, label, node_color, enabled, lut, layer)

    @cg.command("reset")
    @sel
    @_yes
    @click.pass_context
    def _(ctx, timeline, track, item, yes):
        """Wipe the item's whole grade (add a version first)."""
        run(ctx, color.reset_grades, timeline, track, item, yes)

    @cg.command("export-lut")
    @sel
    @click.argument("kind", type=click.Choice(["17pt", "33pt", "65pt", "panorama"]))
    @click.argument("path", type=click.Path())
    @click.pass_context
    def _(ctx, timeline, track, item, kind, path):
        """Export the item's grade as a LUT."""
        run(ctx, color.export_lut, timeline, track, item, kind, path)

    @cg.command("groups")
    @click.pass_context
    def _(ctx):
        """Color groups in the project."""
        run(ctx, color.groups)

    @cg.command("group-add")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Create a color group."""
        run(ctx, color.group_add, name)

    @cg.command("group-delete")
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, name, yes):
        """Delete a color group."""
        run(ctx, color.group_delete, name, yes)

    @cg.command("group-assign")
    @sel
    @click.argument("name")
    @click.pass_context
    def _(ctx, timeline, track, item, name):
        """Put the item in color group NAME."""
        run(ctx, color.group_assign, timeline, track, item, name)

    @cg.command("group-remove")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """Take the item out of its color group."""
        run(ctx, color.group_remove, timeline, track, item)

    @cg.command("group-clips")
    @click.argument("name")
    @click.option("--timeline")
    @click.pass_context
    def _(ctx, name, timeline):
        """Clips of a color group in a timeline."""
        run(ctx, color.group_clips, name, timeline)

    # ---- render presets, burn-in, layouts, project settings -------------------------------
    rg = groups["render"]

    @rg.command("presets")
    @click.pass_context
    def _(ctx):
        """Render presets."""
        run(ctx, presets.render_presets)

    @rg.command("preset-load")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Load a render preset."""
        run(ctx, presets.render_preset_load, name)

    @rg.command("preset-save")
    @click.argument("name")
    @click.option("--update", is_flag=True, help="Overwrite the existing preset NAME.")
    @click.pass_context
    def _(ctx, name, update):
        """Save the current render settings as a preset."""
        run(ctx, presets.render_preset_save, name, update)

    @rg.command("preset-delete")
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, name, yes):
        """Delete a render preset."""
        run(ctx, presets.render_preset_delete, name, yes)

    @rg.command("preset-import")
    @click.argument("path", type=click.Path())
    @click.pass_context
    def _(ctx, path):
        """Import a render preset file."""
        run(ctx, presets.render_preset_import, path)

    @rg.command("preset-export")
    @click.argument("name")
    @click.argument("path", type=click.Path())
    @click.pass_context
    def _(ctx, name, path):
        """Export a render preset to a file."""
        run(ctx, presets.render_preset_export, name, path)

    @rg.command("formats")
    @click.argument("fmt", required=False)
    @click.pass_context
    def _(ctx, fmt):
        """Render formats, or the codecs of FMT (e.g. mov)."""
        run(ctx, presets.render_formats, fmt)

    @rg.command("burnin-presets")
    @click.pass_context
    def _(ctx):
        """Burn-in presets."""
        run(ctx, presets.burnin_presets)

    @rg.command("burnin-load")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Load a burn-in preset."""
        run(ctx, presets.burnin_load, name)

    @cli.group("effects")
    def effects_catalogue():
        """Catalogue of effects Resolve can apply."""

    @effects_catalogue.command("search")
    @click.argument("text")
    @click.option("--media-type", type=click.Choice(["video", "photo", "audio"]), help="Restrict to effects for this media.")
    @click.option("--category", type=click.Choice(list(effects.CATEGORIES)))
    @click.option("--limit", type=int, default=50, show_default=True)
    @click.pass_context
    def _(ctx, text, media_type, category, limit):
        """Effects whose id or name contains TEXT (the id is what 'item effects add' takes)."""
        run(ctx, effects.search, text, media_type, category, limit)

    @cli.group("settings")
    def sg():
        """Project settings and project settings presets."""

    @sg.command("get")
    @click.option("--key", "keys", multiple=True)
    @click.pass_context
    def _(ctx, keys):
        """Project settings (all, or --key ...)."""
        run(ctx, presets.settings_get, keys)

    @sg.command("set")
    @click.argument("pairs", nargs=-1, required=True)
    @click.pass_context
    def _(ctx, pairs):
        """Set KEY=VALUE pairs (e.g. timelineFrameRate=30), each read back."""
        run(ctx, presets.settings_set, {k: str(v) for k, v in _kv(pairs).items()})

    @sg.command("presets")
    @click.pass_context
    def _(ctx):
        """Project settings presets."""
        run(ctx, presets.settings_presets)

    @sg.command("preset-apply")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Apply a project settings preset."""
        run(ctx, presets.settings_preset_apply, name)

    @sg.command("preset-save")
    @click.argument("name")
    @click.option("--update", is_flag=True)
    @click.pass_context
    def _(ctx, name, update):
        """Save current project settings as a preset."""
        run(ctx, presets.settings_preset_save, name, update)

    @sg.command("preset-delete")
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, name, yes):
        """Delete a project settings preset."""
        run(ctx, presets.settings_preset_delete, name, yes)

    @cli.group("layout")
    def lg():
        """UI layout presets."""

    @lg.command("list")
    @click.pass_context
    def _(ctx):
        """Layout presets."""
        run(ctx, presets.layouts)

    for action in ("load", "save", "update", "delete", "export", "import"):
        def make_layout(action=action):
            @lg.command(action, help=f"{action.capitalize()} layout preset NAME.")
            @click.argument("name")
            @click.option("--path", type=click.Path(), help="File for export/import.")
            @click.option("--yes", is_flag=True, help="Confirm (needed for delete).")
            def cmd(name, path, yes):
                run(click.get_current_context(), presets.layout_do, action, name, path, yes)
        make_layout()

    # ---- project library: folders, databases, import/export -------------------------------
    pg = groups["project"]

    @pg.command("folders")
    @click.pass_context
    def _(ctx):
        """Current project-manager folder: sub-folders and projects."""
        run(ctx, library.folders)

    @pg.command("cd")
    @click.argument("target")
    @click.pass_context
    def _(ctx, target):
        """Enter a project folder: NAME, '..' (parent) or '/' (root)."""
        run(ctx, library.folder_go, target)

    @pg.command("mkdir")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Create a project folder."""
        run(ctx, library.folder_create, name)

    @pg.command("rmdir")
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, name, yes):
        """Delete a project folder."""
        run(ctx, library.folder_delete, name, yes)

    @pg.command("delete")
    @click.argument("name")
    @_yes
    @click.pass_context
    def _(ctx, name, yes):
        """Delete a project."""
        run(ctx, library.project_delete, name, yes)

    @pg.command("rename")
    @click.argument("new_name")
    @click.pass_context
    def _(ctx, new_name):
        """Rename the current project."""
        run(ctx, library.project_rename, new_name)

    @pg.command("export")
    @click.argument("name")
    @click.argument("path", type=click.Path())
    @click.option("--no-stills", is_flag=True, help="Leave out stills and LUTs.")
    @click.pass_context
    def _(ctx, name, path, no_stills):
        """Export project NAME to a .drp file."""
        run(ctx, library.project_export, name, path, not no_stills)

    @pg.command("import")
    @click.argument("path", type=click.Path())
    @click.option("--name")
    @click.pass_context
    def _(ctx, path, name):
        """Import a .drp project file."""
        run(ctx, library.project_import, path, name)

    @pg.command("archive")
    @click.argument("name")
    @click.argument("path", type=click.Path())
    @click.option("--with-media", is_flag=True)
    @click.pass_context
    def _(ctx, name, path, with_media):
        """Archive project NAME (optionally with its source media)."""
        run(ctx, library.project_archive, name, path, with_media)

    @pg.command("databases")
    @click.pass_context
    def _(ctx):
        """Databases (project libraries on 21.2.1+) and the current one."""
        run(ctx, library.databases)

    @pg.command("use-database")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Switch to database NAME."""
        run(ctx, library.database_use, name)

    # ---- media storage (disk), gallery albums, analysis -----------------------------------
    @cli.group("storage")
    def stg():
        """Browse the disk through Resolve's media storage and import from it."""

    @stg.command("volumes")
    @click.pass_context
    def _(ctx):
        """Mounted volumes."""
        run(ctx, library.storage_volumes)

    @stg.command("ls")
    @click.argument("folder", type=click.Path())
    @click.pass_context
    def _(ctx, folder):
        """Sub-folders and files of FOLDER."""
        run(ctx, library.storage_ls, folder)

    @stg.command("import")
    @click.argument("paths", nargs=-1, required=True, type=click.Path())
    @click.option("--bin", "bin_path", default="")
    @click.pass_context
    def _(ctx, paths, bin_path):
        """Import files/folders into a bin."""
        run(ctx, library.storage_import, list(paths), bin_path)

    @stg.command("reveal")
    @click.argument("path", type=click.Path())
    @click.pass_context
    def _(ctx, path):
        """Show PATH in Resolve's media storage."""
        run(ctx, library.storage_reveal, path)

    sg2 = groups["stills"]

    @sg2.command("albums")
    @click.pass_context
    def _(ctx):
        """Still and PowerGrade albums."""
        run(ctx, library.albums)

    @sg2.command("album-create")
    @click.argument("name")
    @click.option("--powergrade", is_flag=True)
    @click.pass_context
    def _(ctx, name, powergrade):
        """Create an album."""
        run(ctx, library.album_create, name, powergrade)

    @sg2.command("album-use")
    @click.argument("name")
    @click.pass_context
    def _(ctx, name):
        """Make album NAME current."""
        run(ctx, library.album_use, name)

    @sg2.command("import")
    @click.argument("paths", nargs=-1, required=True, type=click.Path())
    @click.option("--album")
    @click.pass_context
    def _(ctx, paths, album):
        """Import still image(s) (with .drx grades) into an album."""
        run(ctx, library.stills_import, list(paths), album)

    @cli.group("analysis")
    def ag():
        """Background AI jobs: scene cuts and progress of transcribe/slate/reframe."""

    @ag.command("detect-cuts")
    @click.pass_context
    def _(ctx):
        """Detect scene cuts on the current timeline (async)."""
        run(ctx, library.detect_scene_cuts)

    @ag.command("status")
    @click.argument("kind", type=click.Choice(["detect-cuts", "transcribe", "slate", "reframe", "subtitles"]))
    @click.pass_context
    def _(ctx, kind):
        """Progress of a background job."""
        run(ctx, library.analysis_status, kind)

    @ag.command("refresh-luts")
    @click.pass_context
    def _(ctx):
        """Re-scan Resolve's LUT folder."""
        run(ctx, library.luts_refresh)


def register_compound(cli, run, item_selector):
    sel = item_selector

    @cli.group("compound")
    def cg():
        """Compound clips (Resolve 21.2.2): inner tracks and items, markers, rename, open as timeline."""

    @cg.command("info")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """Name, range and the items of every inner track."""
        run(ctx, compound.info, timeline, track, item)

    @cg.command("markers")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """Markers inside the compound clip."""
        run(ctx, compound.markers, timeline, track, item)

    @cg.command("marker-add")
    @sel
    @click.option("--frame", type=int, required=True, help="Frame inside the compound, as 'compound markers' reports.")
    @click.option("--color", default="Blue", show_default=True)
    @click.option("--name", required=True)
    @click.option("--note", default="")
    @click.option("--duration", type=click.IntRange(min=1), default=1, show_default=True)
    @click.option("--custom-data")
    @click.pass_context
    def _(ctx, timeline, track, item, frame, color, name, note, duration, custom_data):
        """Add a marker inside the compound clip."""
        run(ctx, compound.marker_add, timeline, track, item, frame, color, name, note, duration, custom_data)

    @cg.command("rename")
    @sel
    @click.argument("name")
    @click.pass_context
    def _(ctx, timeline, track, item, name):
        """Rename the compound clip."""
        run(ctx, compound.rename, timeline, track, item, name)

    @cg.command("open")
    @sel
    @click.pass_context
    def _(ctx, timeline, track, item):
        """Open the compound as a timeline tab, so tracks, locks and gaps inside it can be edited. Switch back with 'timeline set'."""
        run(ctx, compound.open_in_timeline, timeline, track, item)


def register_keys(cli, run):
    """Functions the scripting API lacks, done with keystrokes (macOS). automix lives under `timeline` but uses the same module."""

    @cli.group("keys")
    def kg():
        """Keystroke functions: undo, redo. Resolve is brought to the front first; keys never go to another app."""

    for name, fn, key in (("undo", keys.undo, "Cmd+Z"), ("redo", keys.redo, "Cmd+Shift+Z")):
        def make(name=name, fn=fn, key=key):
            @kg.command(name, help=f"{key} in Resolve, N times. It also {name}es actions made by hand in the UI, and some changes made "
                                   "through the API may not be on the undo stack: check the timeline after. Refuses when there is "
                                   f"nothing to {name}.")
            @click.option("--steps", type=click.IntRange(min=1, max=50), default=1, show_default=True)
            @click.option("--dry-run", is_flag=True, help="Only read Edit > History: say what would happen.")
            @click.pass_context
            def _(ctx, steps, dry_run):
                run(ctx, fn, steps, dry_run)
        make()


def register_turn(cli, fail, emit):
    """`turn`: the traffic light for sessions sharing one Resolve. These do not go through `run`: status, wait and
    release must work while Resolve is closed or busy."""

    def answer(ctx, fn, *args):
        try:
            data = fn(*args)
        except ResolveError as e:
            return fail(ctx, str(e), e.code, e.hint, e.exit_code)
        except OSError as e:
            return fail(ctx, f"{type(e).__name__}: {e}", "internal")
        emit(ctx, data)

    def reach(ctx, fn):
        """fn(resolve), or None if Resolve is closed. Best effort, under the usual timeout."""
        with Guard(seconds_for("status", ctx.obj.get("call_timeout", DEFAULT_TIMEOUT)), "turn", ctx.obj["json"]):
            try:
                resolve = connect()
            except ResolveError:
                return None
            return fn(resolve)

    @cli.group("turn")
    def tg():
        """Who may change Resolve right now, when several sessions share it."""

    @tg.command("status")
    @click.pass_context
    def turn_status(ctx):
        """Who has the turn, for what, since when, and who is waiting."""
        answer(ctx, turn.status)

    @tg.command("take")
    @click.option("--task", help="The job you are doing, shown to the sessions you block.")
    @click.option("--for", "minutes", type=click.FloatRange(min=1, max=720),
                  help="Keep it for this many minutes even without commands (e.g. while the user works by hand).")
    @click.pass_context
    def turn_take(ctx, task, minutes):
        """Take the turn and accept what is open in Resolve now. This is also the answer to moved_under_you."""
        def take():
            if not turn.enabled():
                return {"turn": "off", "note": "nothing is blocked"}
            result = turn.take(task, minutes)
            snap = reach(ctx, turn.snapshot)
            if snap:
                turn.record(snap)
                result.update({k: (snap[k] or {}).get("name") for k in ("project", "timeline")})
            return result
        answer(ctx, take)

    @tg.command("release")
    @click.option("--force", is_flag=True, help="Take the turn away from another session (only if the user asks).")
    @click.option("--yes", is_flag=True, help="Confirm --force.")
    @click.pass_context
    def turn_release(ctx, force, yes):
        """Give the turn back. Do it as soon as your job in Resolve is done."""
        def release():
            if force and not yes:
                raise ResolveError("--force takes the turn away from another session. Add --yes, only if the user asked")
            return turn.release(force)
        answer(ctx, release)

    @tg.command("wait")
    @click.option("--timeout", type=click.FloatRange(min=0), help="Give up after this many seconds (default: never).")
    @click.option("--task", help="The job you will do, shown in the line.")
    @click.pass_context
    def turn_wait(ctx, timeout, task):
        """Take a ticket and block until it is your turn. Run it in the background and carry on when it ends.

        To leave the line: turn release."""
        def joined(ticket, position, holder):
            busy = f", Resolve is with '{turn._clean(holder)}'" if holder else ""
            click.echo(f"green room: ticket {ticket}, position {position}{busy}", err=True)
        def stopped(*_):
            raise KeyboardInterrupt  # a killed background task leaves the line like Ctrl-C does
        signal.signal(signal.SIGTERM, stopped)
        answer(ctx, lambda: turn.wait(timeout, task=task, joined=joined))

    @tg.command("watch")
    @click.option("--every", type=click.FloatRange(min=0.5), default=2, show_default=True, help="Seconds between refreshes.")
    @click.option("--once", is_flag=True, help="Print it once and end.")
    @click.pass_context
    def turn_watch(ctx, every, once):
        """The green room: who has Resolve, for what, and who is next. Ctrl-C to close. It only looks."""
        if ctx.obj["json"]:
            return answer(ctx, turn.status)
        try:
            while True:
                screen = turn.render(turn.status())
                if not once:
                    click.clear()
                click.echo(screen)
                if once:
                    return
                time.sleep(every)
        except KeyboardInterrupt:
            return
        except OSError as e:
            return fail(ctx, f"{type(e).__name__}: {e}", "internal")

    @tg.command("run", context_settings={"ignore_unknown_options": True})
    @click.option("--task", help="The job you are doing, shown to the sessions you block.")
    @click.argument("command", nargs=-1, required=True, type=click.UNPROCESSED)
    @click.pass_context
    def turn_run(ctx, task, command):
        """Run COMMAND (after --) holding the turn: for scripts that drive Resolve's API themselves.

        CLI commands started by it are recognised and do not wait for it. Exit status is COMMAND's."""
        try:
            with turn.Gate("turn run") as gate:
                if task is not None:
                    turn.label(task)
                reach(ctx, gate.check)
                try:
                    code = subprocess.run(list(command), env=gate.env(),
                                          pass_fds=() if gate.fd is None else (gate.fd,)).returncode
                except OSError as e:
                    raise ResolveError(f"Cannot run '{command[0]}': {e}", code="not_found")
                reach(ctx, lambda resolve: gate.remember(resolve, code == 0))
        except ResolveError as e:
            return fail(ctx, str(e), e.code, e.hint, e.exit_code)
        except OSError as e:
            return fail(ctx, f"{type(e).__name__}: {e}", "internal")
        ctx.exit(code if code >= 0 else 128 - code)
