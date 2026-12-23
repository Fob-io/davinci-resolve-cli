---
name: "cli-anything-davinci-resolve"
description: "Drive DaVinci Resolve Studio from the shell: projects, media pool bins/import, timelines, markers, export, render queue. JSON output for agents."
---

# cli-anything-davinci-resolve

Thin CLI over the Resolve scripting API. Resolve holds all state; the CLI only keeps who has the turn.

`cli-anything-davinci-resolve [--json] <group> <command> [args]`: `--json` goes BEFORE the group.

This page lists the signatures: run a command directly, `--help` only if its line is not enough. Before a destructive command you do not know, search [REFERENCE.md](REFERENCE.md) for its name (limits, what it does not move, how to restore); do not read that file whole.

## Sharing Resolve with other sessions (before changing anything)
One Resolve, one current timeline: only the session with **the turn** may write. The first write takes it.
- Multi-step job: `turn take --task "..."`, then open your project and timeline, even if they look open already. A one-off edit on what is already open: just run it. End, or long pause: `turn release` (at the first safe point when results show `"waiting"`).
- `resolve_busy`: nothing was done. Run `turn wait --task "..."` in the background and continue when it ends (60 s for your first command). Reading works meanwhile. Never `release --force` unless the user asks, never go around it (raw API, MCP, `RESOLVE_CLI_TURN=off`).
- `moved_under_you`: project or timeline was switched; do not retry. Read `status`, then go back, or `turn take` if what is open is right.
- After a lost turn, re-read the timeline. Your own API scripts: `turn run -- python3 script.py`. After `render start`: `render wait JOB_ID`.

## Conventions
- Tracks: `video:1` / `V1`. Items: `--item N` (1-based, transitions count) or `--item @FRAME`.
- Frames: `start`/`end` from `timeline items`, `move-items --to`, `item set-start|set-end`, `copy-grade --src-from` are absolute; `rel_start`, `@FRAME`, `--at`, `cut --from/--to`, markers and In/Out count from the timeline start.
- Errors: exit 1 (2 = Resolve not answering), `{"error","error_code","hint"}`; follow the hint.
- Destructive commands need `--yes`. `--dry-run` sends nothing. Do not kill a multi-step edit (cut, insert-gap, automix, move-items, append, subs apply, decompose).

## Commands
`[...]` is optional. Frames and values are written `X`. Commands that change something also take `--dry-run`.

<!-- commands:begin -->
- `analysis`: detect-cuts refresh-luts status
- `api`: call describe search
- `color`: apply-drx copy-grade export-lut group-add group-assign group-clips group-delete group-remove groups node-set nodes reset set-cdl version-add version-delete version-load version-rename versions
- `compound`: info marker-add markers open rename
- `doctor`: Check the scripting bridge, Resolve and the optional tools...
- `effects`: search
- `fusion`: add-comp add-tool bbox comps connect delete-comp delete-tool dump export-comp get-input inputs keyframe load-comp rename-comp save-tool set-input tools

### item
All take `--item N [--track video:1] [--timeline NAME]` (`by-id`: `--timeline` only).
- `ai ACTION [--mode F|B|BI]`: Resolve AI tools on the item (Studio)
- `by-id UNIQUE_IDS...`: Timeline items with these unique IDs
- `color [COLOR_NAME] [--clear]`: Read, set or clear the timeline clip color
- `decompose [--linked] [--move-map X] --yes`: Replace a compound clip with the clips inside it...
- `effects`: add delete enable list move
- `enable [--off]`: Enable (or disable) a clip
- `export-frame PATH [--offset X]`: Export one frame of the item as an image
- `fades [--fade-in X] [--fade-out X]`: Read or set audio fades
- `flags [--add X] [--clear X]`: List, add or clear flags
- `loudness [--standard X]`: Measure an audio item: integrated LUFS and true peak...
- `marker-add FRAME [--color X] [--name X] [--note X] [--duration X] [--custom X]`: Add a marker at FRAME (offset inside the item)
- `marker-delete [--frame X] [--color X] [--custom X] --yes`: Delete markers on the item by frame, color or custom data
- `markers`: Markers on the timeline item
- `props [--key X] [--set X]`: Read (Pan, Tilt, ZoomX, Opacity, CropLeft...) or write...
- `set-end FRAME [--subframe] [--no-linked] [--overwrite]`: Move the item's end to FRAME (absolute, like 'end' in...
- `set-start FRAME [--subframe] [--no-linked] [--overwrite]`: Move the item's start to FRAME (absolute, like 'start' in...
- `speed [--set X]`: Read or set the retime speed
- `take-add CLIP [--start X] [--end X]`: Add media pool clip CLIP as a take
- `take-delete INDEX --yes`: Delete take INDEX
- `take-finalize`: Finalize the selected take
- `take-select INDEX`: Select take INDEX
- `takes`: List takes
- `keys`: redo undo
- `launch [--timeout X]`: Open DaVinci Resolve if needed and wait until it answers
- `layout`: delete export import list load save update

### marker
- `add FRAME [--shift] [--color X] [--name X] [--note X] [--duration X] [--custom-data X]`: Add a marker at FRAME
- `delete [FRAME] [--name X]`: Delete the marker at FRAME, or all markers named --name
- `list`: All timeline markers
- `set-color FRAME COLOR`: Recolor the marker at FRAME, keeping name, note, duration...

### media
- `analyze ACTION [--clip X] [--bin X] [--faces] [--better] [--slate-color X] [--speakers] --yes`: Run an analysis on a clip or bin (async: poll with...
- `clips [--bin X]`: Clips in a bin
- `import PATHS... [--bin X] [--create]`: Import files into the media pool
- `marker-add CLIP FRAME [--color X] [--name X] [--note X] [--duration X] [--custom X]`: Add a marker on a media pool clip
- `marker-delete CLIP [--frame X] [--color X] [--custom X] --yes`: Delete markers on a media pool clip
- `markers CLIP`: Markers on a media pool clip
- `metadata [--key X] [--clip X] [--bin X] [--recursive]`: Read clip metadata (GetMetadata) for a clip or a bin
- `new-bin NAME [--parent X]`: Create a bin
- `props [--key X] [--skip-empty] [--clip X] [--bin X] [--recursive]`: Read clip properties (GetClipProperty) for a clip or a bin
- `relink --bin X --to X [--recursive]`: Relink the clips of one bin to files in another folder...
- `rename-bin PATH NEW_NAME`: Rename the bin at PATH (e.g
- `replace CLIP PATH [--keep-subclip]`: Point media-pool CLIP at the file PATH; timeline items keep...
- `set-color COLOR [--overwrite] [--clip X] [--bin X] [--recursive]`: Set the clip color; an existing different color is kept...
- `set-metadata KEY VALUE [--overwrite] [--clip X] [--bin X] [--recursive]`: Set a metadata field; non-empty existing values are kept...
- `set-prop KEY VALUE [--overwrite] [--clip X] [--bin X] [--recursive]`: Set a clip property; non-empty existing values are kept...
- `transcript CLIP`: Native transcription of one clip
- `tree`: Bin tree with clip counts
- `project`: archive cd databases delete export folders get-setting import info list mkdir new open rename reopen-last rmdir save set-setting use-database

### render
- `add TARGET_DIR [--preset X] [--name X] [--at-source-resolution] [--disable-sizing-blanking] [--flat-pass off|clip-settings|always-on]`: Queue the current timeline for rendering
- `burnin-load NAME`: Load a burn-in preset
- `burnin-presets`: Burn-in presets
- `busy`: Is a render running?
- `delete JOB_ID`: Remove a job from the queue
- `formats [FMT]`: Render formats, or the codecs of FMT (e.g
- `get-workstation JOB_ID`: Workstation assigned to render job JOB_ID
- `jobs`: Render queue with status
- `preset-delete NAME --yes`: Delete a render preset
- `preset-export NAME PATH`: Export a render preset to a file
- `preset-import PATH`: Import a render preset file
- `preset-load NAME`: Load a render preset
- `preset-save NAME [--update]`: Save the current render settings as a preset
- `presets`: Render presets
- `set-workstation JOB_ID HOSTNAME`: Assign job JOB_ID to HOSTNAME ("" = local, "*" = any remote)
- `start [JOB_IDS...]`: Start rendering (all queued jobs, or the given ids)
- `wait JOB_ID [--interval X] [--timeout X]`: Block until render job JOB_ID completes; progress goes to...
- `workstations`: Remote rendering workstations
- `repl`: Interactive session (default when no subcommand is given)
- `schema`: list show
- `settings`: get preset-apply preset-delete preset-save presets set
- `status`: Resolve version, current page, project and timeline
- `stills`: album-create album-use albums delete export grab import list
- `storage`: import ls reveal volumes

### subs
- `apply PLAN`: Rebuild the whole subtitle track from a JSON PLAN...
- `check-voice WAV [--threshold X]`: Offset between subtitle starts and voice onsets
- `cleanup --yes`: Remove from the media pool only the bsd-*.srt files this...
- `export-voice [--track X] [--out X] [--method auto|files|render]`: Voice track as 16 kHz mono WAV, aligned to the timeline...
- `generate [--max-chars X] [--voice-track X]`: Resolve's internal auto-captions (fallback)
- `generate-status`: Progress of the auto-caption job
- `list`: Subtitles on the subtitle track
- `transcribe WAV [--model X]`: Word timings in absolute frames with stable-ts; writes...

### timeline
- `add-track TRACK_TYPE`: Add a track (a subtitle track must exist before generating...
- `add-transition [--timeline X] [--track X] --item X [--edge start|end|both] [--duration X] [--type X] [--category simple|fusion|ofx] [--align left|center|right] [--with-audio] [--audio-type X]`: Video or audio transition on an item: crossfade at a cut,...
- `add-transitions [--timeline X] --track X [--type X] [--category simple|fusion|ofx] [--duration X] [--align left|center|right]`: The same transition on every cut of a track, e.g
- `append CLIP_NAME [--track X] [--start X] [--end X] [--frames X] [--at X] [--kind video|audio|both] [--timeline X] [--bin X]`: Append a media-pool clip (by name) to a timeline,...
- `audit-cuts [--timeline X] [--track X] [--threshold X] [--min-pause X]`: Heads, tails and inner pauses of each spoken clip
- `automix [--wait X] [--track X]`: AI Audio Assistant auto mix (Control+M, macOS): takes the...
- `by-id UNIQUE_ID`: The timeline with this unique ID
- `copy-mix --from X --to X [--track X] [--offset X]`: Copy clip volumes between two timelines, matching clips by...
- `cut --from X --to X [--backup X] --yes`: Ripple cut: remove frames [FROM, TO) from every track and...
- `delete NAME --yes`: Delete a timeline (its clips stay in the media pool)
- `delete-clips --track X --item X [--ripple] --yes`: Delete clips from the current timeline
- `delete-track TRACK_TYPE INDEX --yes`: Delete a track and its clips
- `dump [--timeline X] [--all] [--no-text] [--no-markers]`: Whole structure in one call: tracks, items (kind, start,...
- `duplicate NEW_NAME [--timeline X] [--tracks X]`: Duplicate a timeline under NEW_NAME, optionally keeping...
- `export PATH [--format X]`: Export the current timeline
- `flatten-multicam [--timeline X] [--track X] [--item X] [--grade retain|copy]`: Multicam item(s) become plain clips of their active angle...
- `frames PATH [--at X] [--cuts] [--max-dimension X] [--per-sheet X]`: Grid image of timeline frames, labelled with frame and...
- `fusion-clip [--track X] --item X`: Turn the given items into one Fusion clip (CreateFusionClip)
- `import PATH [--name X] [--no-set-project-settings]`: Create a timeline from an AAF/EDL/XML/FCPXML/DRT/ADL/OTIO...
- `info`: Current timeline frame range and track counts
- `inout [MARK_IN] [MARK_OUT] [--clear]`: Show, set (frames relative to timeline start) or clear...
- `insert KIND NAME`: Insert a generator or title at the playhead
- `insert-gap [--timeline X] --at X --frames X [--exclude X] [--backup X] --yes`: Open empty space: items from --at on, subtitles included,...
- `insert-title NAME [--track X] [--at X] [--duration X] [--kind fusion-title|title|generator|fusion-generator] [--text X] [--mode compound|native|ripple]`: Place a title or generator (e.g
- `items [--type video|audio|subtitle] [--track X] [--full] [--text] [--timeline X]`: Items on a track, each with a kind: clip, still, compound,...
- `list`: All timelines in the project
- `move-items [--track X] --item X --to X [--to-track X] [--timeline X]`: Move clips and their linked items; refuses taken...
- `new NAME [--width X] [--height X] [--fps X] [--mismatch none|scaleToFit|scaleToCrop|stretch]`: Create an empty timeline, optionally with its own...
- `playhead [TIMECODE]`: Show the playhead timecode, or move it to TIMECODE (e.g
- `remove-silence --track X --item X [--timeline X] [--threshold X] [--min-frames X] [--pre-head X] [--post-tail X] [--crossfade] [--backup X] --yes`: Cut the silences out of an audio clip and close the gaps...
- `rename NEW_NAME [--timeline X]`: Rename a timeline
- `set NAME`: Make NAME the current timeline
- `smart-reframe [--timeline X] [--track X] [--item X] [--wait X]`: Smart Reframe on one item or all of a track, waiting for...
- `snapshot [--timeline X]`: Duplicate the timeline as the next free 'NAME vN' (named...
- `track-enable TRACK_TYPE INDEX STATE`: Enable or disable a track
- `track-lock TRACK_TYPE INDEX [--off]`: Lock (or unlock) a track
- `track-name TRACK_TYPE INDEX NAME`: Rename a track
- `tracks`: All tracks with name, enabled and locked state
- `versions [NAME]`: Timelines named 'NAME', 'NAME v2', 'NAME v3'
- `turn`: release run status take wait watch
<!-- commands:end -->

## Traps
- `timeline cut` and `insert-gap` edit every track and write a `.drt` backup first; `move-items` does not move timeline markers or unlinked subtitles.
- `automix` replaces every clip level and renumbers audio tracks: only right after the cut.
- `remove-silence` defaults cut quiet speech: see REFERENCE.md for safer values.
- A command that fails exits 1; one that succeeds prints what it did. Confirm once (`timeline items`, or one image with `timeline frames OUT.png --cuts`), do not re-read everything.
