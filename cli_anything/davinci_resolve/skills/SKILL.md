---
name: "cli-anything-davinci-resolve"
description: "Drive DaVinci Resolve Studio from the shell: projects, media pool bins/import, timelines, markers, export, render queue. JSON output for agents."
---

# cli-anything-davinci-resolve

Thin CLI over the Resolve scripting API. Resolve holds all state; the CLI only keeps who has the turn (below).

## Sharing Resolve with other sessions (read before changing anything)
One Resolve, one current timeline: only the session with **the turn** may write. The first write takes it.
- At the start of a job: `turn take --task "what you are doing"`, **then open your project and timeline** (`project open`, `timeline set`), even if they look open already.
- At the end, or before a long pause without Resolve: `turn release`. When results show `"waiting"`, release at the first safe point.
- `error_code: "resolve_busy"`: nothing was done. Run `turn wait --task "what you will do"` in the background (that is your ticket in the Green Room queue; `turn release` leaves it) and continue when it ends (you then have 60 s for your first command); reading commands work meanwhile. Never `turn release --force` unless the user asks. Never work around it with another tool (raw API, MCP, `RESOLVE_CLI_TURN=off`).
- `error_code: "moved_under_you"`: somebody (often the user) switched project or timeline; nothing was done. Do not just retry. Read `status`, then go back (`timeline set` / `project open`) or, if what is open is what you should work on, `turn take`.
- After a `resolve_busy` or a lost turn, read the timeline again: item numbers and frames may be stale.
- Scripts that use the scripting API directly: `turn run --task "..." -- python3 script.py`.
- `render start` returns at once: follow it with `render wait JOB_ID`, which keeps the turn while it renders.
- `turn status` shows who has it and who waits (tickets, tasks). `turn watch` is the live view for the user: tell them about it, do not run it yourself without `--once`.

## Prerequisites
- DaVinci Resolve Studio running, Preferences > System > General > External scripting = Local.
- Python 3.10-3.13 venv (`pip install git+https://github.com/Fob-io/davinci-resolve-cli.git`). Python 3.14 cannot load Resolve's library.

## Usage
`cli-anything-davinci-resolve [--json] <group> <command> [args]` — `--json` goes BEFORE the group.
No subcommand = REPL. Errors: exit 1 (2 only when Resolve does not answer), `{"error", "error_code", "hint"}` with `--json`; wrong options too (`usage`).

**Tracks**: `video:1`, `audio:2` or `V1`, `A2`. **Items**: `--item N` (1-based position, transitions count) or `--item @FRAME` (the item covering that frame, transitions ignored) on every command that takes items.
**Frames**: `start`/`end` in `timeline items`, `move-items --to`, `item set-start|set-end` and `copy-grade --src-from` are absolute; `rel_start`, `@FRAME`, `--at`, `cut --from/--to`, marker frames and In/Out count from the timeline start.

## Command groups
- `status` — version, page, project, timeline
- `project` — list, info, open, new, save, get-setting, set-setting
- `media` — tree, clips [--bin], new-bin [--parent], import PATHS [--bin]; bulk on a clip or bin: props, set-prop, metadata, set-metadata, set-color, transcript
- `timeline` — list, new, set, info, items [--track audio:1 --full], playhead [TIMECODE], append CLIP, export PATH [--format drt|fcpxml_1_10|edl|aaf...]
- `marker` — list, add FRAME [--color --name --note --duration --custom-data], set-color FRAME COLOR (keeps the rest), delete FRAME
- `timeline move-items --track video:1 --item N... --to FRAME [--to-track N]` (21.1.2+): leftmost item lands on FRAME, linked items follow; a taken destination, or one before the timeline start, is refused. Timeline markers and unlinked subtitles do NOT move; transitions may be lost.
- `render` — presets, add DIR [--preset --name], jobs, start [IDS], delete ID, busy
- `stills` — list, grab [--label --at], export DIR [--prefix --format --label|--index|--all], delete [--yes]
- `color` — nodes --item N [--track --timeline --layer]
- `fusion` — comps, tools, inputs TOOL, get-input TOOL INPUT, set-input TOOL INPUT VALUE (all take --item N [--track video:1 --timeline --comp])
- `api` — the whole scripting API (~500 methods): `search REGEX`, `describe Class.Method` (both offline, read from the stub shipped with Resolve), `call Class.Method [--args JSON] [selectors] [--yes]`

## Example
```bash
cli-anything-davinci-resolve --json project new "Episode 5"
cli-anything-davinci-resolve media import ~/clips/a.mov --bin Footage
cli-anything-davinci-resolve timeline new "Cut v1" && cli-anything-davinci-resolve timeline set "Cut v1"
cli-anything-davinci-resolve timeline append a.mov
cli-anything-davinci-resolve render add ~/Exports --preset "H.264 Master" --name ep5
cli-anything-davinci-resolve render start && cli-anything-davinci-resolve render busy
```

## Generic API (`api`)
Use the dedicated commands above when one exists; use `api` for everything else.
```bash
cli-anything-davinci-resolve api search "^Timeline\.Export"
cli-anything-davinci-resolve api describe Timeline.AddMarker
cli-anything-davinci-resolve --json api call Timeline.AddMarker --args '[100, "Red", "fix", "", 1]'
cli-anything-davinci-resolve --json api call TimelineItem.GetName --track video:1 --item 1
cli-anything-davinci-resolve api call MediaPool.AppendToTimeline --args '[[{"$clip": "a.mov"}]]'
cli-anything-davinci-resolve api call Timeline.Export --args '["/tmp/t.drt", {"$const": "EXPORT_DRT"}]'
```
- Receiver selectors: `--timeline NAME` (Timeline, TimelineItem), `--track video:1 --item N` (TimelineItem), `--clip NAME` (MediaPoolItem; add `--bin PATH` when several clips share the name), `--bin PATH` (Folder). Resolve, ProjectManager, Project, MediaPool, MediaStorage, Gallery need none.
- Argument refs inside `--args`: `{"$clip": name}`, `{"$timeline": name}`, `{"$bin": path}`, `{"$const": "EXPORT_DRT"}` (any Resolve constant).
- Results that are Resolve objects come back as `{"_object": name}`.
- Methods that delete, replace, decompose or flatten something, or close the project without saving, need `--yes`: `api describe` says `destructive`. `api call` has no backup and no check of the result.
- The stub omits some legacy methods the app still accepts (e.g. `Project.GetSetting`): `call` allows them and adds `"in_stub": false`. Receivers also exist for `Graph` (`--track --item --layer`) and `GalleryStillAlbum` (`--album`). Not addressable: Effect, ColorGroup, Photo*, FusionComp/tools (use `fusion`).

## Bulk clip commands
Select with `--clip NAME` (whole pool) or `--bin PATH` (`/` = root, `--recursive` for sub-bins); exactly one.
```bash
cli-anything-davinci-resolve --json media set-color Blue --bin "Footage/Day1"
cli-anything-davinci-resolve --json media set-metadata Comments "scene 7" --bin / --recursive
cli-anything-davinci-resolve --json media props --key "Clip Name" --key FPS --bin Footage
```
- Every `set-*` skips a clip that already has a different non-empty value, unless `--overwrite`. Output: `counts` {set, unchanged, skipped, failed} and a per-clip `results` list.
- Every write is read back; `failed` means Resolve said OK but kept the old value.
- `timeline playhead 01:00:10:00` verifies the result: Resolve accepts impossible timecodes (it turned 99:99:99:99 into 100:40:42:09), so the CLI restores the old position and errors.

## Stills, Fusion, color
```bash
cli-anything-davinci-resolve stills grab --at 01:00:10:00 --label v1
cli-anything-davinci-resolve stills export ~/stills --prefix v1 --label v1     # image + .drx grade, folder is created
cli-anything-davinci-resolve stills delete --label v1 --yes
cli-anything-davinci-resolve color nodes --item 3
# copy a grade by matching media file name; skips already graded (>1 node); --dry-run first
cli-anything-davinci-resolve color copy-grade --src-track video:3 --src-from 44009 --dst-track video:1 --clip-color Lime --dry-run
cli-anything-davinci-resolve color apply-drx grade.drx --track video:1 --item 3
cli-anything-davinci-resolve color set-cdl --track video:1 --item 3 --slope "1.1 1 0.9"
cli-anything-davinci-resolve fusion set-input Transform1 Size 1.5 --item 2
```
- `stills grab` retries (GrabStill fails silently right after a playhead move) and labels the still it got back, not an album position. `stills delete` needs `--yes`.
- Fusion `SetInput` returns None even when ignored: `fusion set-input` reads the value back and errors if it did not change. Values are JSON (`1.5`, `true`, `"text"`). Create a comp with `fusion add-comp`, add tools with `fusion add-tool ID`.

## Agent guidance
- Inspect before mutating: `status`, `project list`, `timeline list`, `media tree`.
- `project open` saves the current saved project first (an unsaved-changes dialog would block scripts).
- `project new` also saves, otherwise the project is not listed.
- Marker frames are timeline-relative. `render add` needs a non-empty timeline.
- Preset "H.264 Master" writes `.mov`.

## Subtitles (`subs`) and timeline helpers

Covers every Resolve call the better-subs-davinci skill makes, so no `run_script` is needed.

| Need | Command |
|---|---|
| Open Resolve and wait | `launch` |
| fps, start frame, In/Out, subtitle track count | `timeline info` |
| Set/read/clear In/Out (frames relative to start) | `timeline inout [IN OUT] [--clear]` |
| Tracks / add subtitle track / enable | `timeline tracks`, `timeline add-track subtitle`, `timeline track-enable audio 2 off` |
| Subtitles now on the track | `subs list` |
| Voice WAV, 16 kHz mono | `subs export-voice [--track 1] [--out F] [--method auto\|files\|render]` (auto = ffmpeg on source files; multicam/compound clips have no file path, so it renders the track from Resolve, other audio tracks muted meanwhile) |
| Word timings (stable-ts, never installs) | `subs transcribe WAV` |
| Resolve auto-captions (fallback) | `subs generate`, then `subs generate-status` |
| Rebuild whole track from one SRT | `subs apply PLAN.json` |
| Sub-vs-voice offsets (report only) | `subs check-voice WAV [--threshold 4]` |
| Remove imported bsd-*.srt | `subs cleanup --yes` |
| Fuchsia review markers | `marker add FRAME --color Fuchsia --shift`, `marker delete --name "Controlla sub"` |

`subs apply` plan: `{"timeline","maxc","ranges":[[start,end,[[text,n_words],...]],...],"ext_words":[[w,a,e],...]|null,"replace":bool,"confirmed":bool}` (absolute frames). It refuses on wrong timeline, overlapping blocks, word-count mismatch, subs under 8 frames, or existing subs without `confirmed`; it backs up the old track to a temp SRT. If the track read back is not the planned one, the old subtitles are put back, the project is not saved and it exits 1 (`apply_failed`; `rollback_failed` = the old ones did not go back either: the error names the backup SRT).

## More groups (all destructive commands need `--yes`)
- `fusion`: `add-comp [--file X.comp]`, `export-comp`, `rename-comp`, `load-comp`, `delete-comp`, `add-tool ID`, `delete-tool`, `connect SRC DST INPUT`, `keyframe TOOL INPUT FRAME VALUE`.
- `item` (timeline item): `props [--set K=V]`, `speed`, `enable [--off]`, `fades`, `color`, `flags`, `export-frame`, `takes`, `take-add CLIP`, `take-select|take-delete N`, `take-finalize`, `ai magic-mask|stabilize|smart-reframe`, `markers`/`marker-add`/`marker-delete`.
- `media markers|marker-add|marker-delete CLIP`, `media analyze transcribe|intellisearch|slate|classify-audio ...` (async; poll `analysis status KIND`).
- `timeline snapshot` (next free "NAME vN"), `versions`, `duplicate NAME [--tracks V1,A1]` (with --tracks the copy keeps only those, others deleted top-down), `rename`, `delete`, `insert title|generator ...`, `delete-track`, `track-lock`, `track-name`, `delete-clips`.
- `color`: `versions`, `version-add|load|rename|delete`, `node-set` (label/color/enable/LUT), `reset`, `export-lut`, `groups`, `group-add|assign|remove|delete|clips`, plus `copy-grade`, `apply-drx`, `set-cdl`.
- `render presets|preset-load|preset-save|preset-delete|preset-import|preset-export|formats|burnin-presets|burnin-load`; `settings get|set K=V|presets|preset-apply|preset-save|preset-delete`; `layout list|load|save|update|delete|export|import`.
- `project folders|cd|mkdir|rmdir|delete|rename|export|import|archive|databases|use-database` (`use-database` closes the open project: it is saved first, or the switch is refused); `storage volumes|ls|import|reveal`; `stills albums|album-create|album-use|import`; `analysis detect-cuts|status|refresh-luts`.

## Agent helpers

- `doctor`: checks Python, scripting API, Resolve, ffmpeg, stable-ts. Exit 0 ok, 1 required check failed, 2 Resolve unreachable.
- `schema list` / `schema show <command...>`: parameters, types, defaults and `mutating` flag of every command.
- `--dry-run` on every command that changes something: prints the command and its parameters, sends nothing to Resolve (commands with their own check, like `color copy-grade`, keep theirs).
- Errors with `--json`: `{"error", "error_code", "hint"}`. Exit 1 = bad request or failed call, 2 = Resolve/API unreachable. Codes: `resolve_unavailable`, `api_not_found`, `python_unsupported`, `no_project`, `no_timeline`, `not_found`, `render_failed`, `usage` (wrong or missing option), `bad_track`, `backup_failed` (nothing was changed), `timeout`, `unsupported` (Resolve too old), `would_overwrite`, `import_failed`, `resolve_busy`, `moved_under_you`, `wait_timeout`, `screen_locked`, `internal` (unexpected exception), `error`.
- `render wait JOB_ID [--interval S] [--timeout S]`: blocks until the job completes; progress on stderr, exit 1 if it fails.
- `timeline insert-title NAME [--kind fusion-title|title|generator|fusion-generator] [--track N] [--at F] [--duration D] [--text T] [--mode compound|native|ripple]`: default `native` (21.1.2+) puts a REAL editable title or generator on any video track at any frame without ripple: inserted past the end, moved into place, markers out there put back; refuses an occupied range (`track_occupied`); takes `--text`. `--mode compound` wraps it in a compound clip instead (only when a compound is wanted: the title is then edited inside it). `--mode ripple` is the raw native insert: Resolve picks the destination itself and a ripple insert can shift or trim OTHER tracks even when locked (observed), so it is verified and rolled back, and refused mid-clip (`insert_would_split`). Pool compounds/Fusion clips (e.g. a background template) go in with `timeline append NAME --track video:N --at F --frames D`; `media clips` now shows each clip's `type`.
- Hang protection: every command ends with `error_code: "timeout"` (exit 2) if Resolve does not answer in `--call-timeout` seconds (default 120, `status` 20, long commands like project open/import get a multiple, `0` = off, env `RESOLVE_CLI_TIMEOUT`). Commands that edit in several steps (cut, insert-gap, automix, move-items, append, subs apply, decompose, ...) are never cut short, because stopping halfway would leave the timeline half edited: run them with your own time limit in mind, and do not kill them. `doctor` probes Resolve in a killable child process and reports it as hung instead of hanging itself.
- `timeline dump [--timeline NAME] [--all] [--no-text] [--no-markers]`: tracks, items and markers of one or all timelines in one call (works without switching timeline). Items have `kind`: clip, still, compound, fusion_clip, nested_timeline, title (with `text`), generator, adjustment, transition, subtitle. `timeline items --text` adds title text. Transition/adjustment detection is heuristic (no media + overlap/name), not verified on a real transition.
- `project open "Folder/Sub/Name"` opens by path from the root (no dependence on `project cd`); LoadProject is retried 4 times (3 s apart). `timeline list` now has start/end frame, duration_frames, fps.

## Editing helpers

- `timeline append CLIP [--track video:3|audio:2] [--start F] [--end F | --frames N] [--at REL_FRAME] [--kind video|audio|both] [--timeline NAME] [--bin PATH]`: creates missing tracks, refuses an occupied `--at` (`track_occupied`) and a clip name found more than once (pass `--bin`), exact still length (mark in/out), exact timeline length even when the clip fps differs (closest wins, `exact` in the result), switches to a non-current timeline and back. Frames: `--start/--end` are source frames, `--frames/--at` timeline frames (`--at` relative to timeline start).
- `media import FILES --bin A/B --create`: creates the nested bins first. `media replace CLIP PATH`: ReplaceClip, timeline items keep working.
- `item props --set AudioVolume=-18 --set AudioPitchSemiTones=-3`: volume in dB and pitch in semitones.
- `timeline delete-clips --track video:3 --item 1 --item 2 --yes` (several at once, `--ripple` optional); `timeline fusion-clip --track video:1 --item 1 --item 2`.
- Fusion: input names accept both the scripting id (`StyledText`) and the display name (`Styled Text`); `fusion inputs` lists `{id, name}`. `fusion dump` (inputs that differ from default + connections), `fusion save-tool TOOL PATH` (.setting macro), `fusion bbox TOOL` (real content box of a tool's output, e.g. Text+ width in pixels).
- `doctor` flags `page=None`: usually a dialog is open in Resolve (e.g. "project was modified, reload"); appends then return nothing until it is closed.

## Effects, tracks, titles

- `effects search TEXT [--category ofx|fusion|audio] [--media-type video|photo|audio]` searches the catalogue (id or name); `item effects list|add|delete|enable|move --category ofx ... --track video:1 --item N` (index is per category; `add` takes the id from `effects search`; `delete` needs `--yes`).
- `timeline track-enable` re-enables a track on any page (Resolve ignores enabling unless the Edit page is open; the CLI switches to Edit for the write and goes back). `subs export-voice --method render` now puts every audio track back as it was, after leaving Deliver.
- Resolve 21.2: `AppendToTimeline` with a `recordFrame` returns dead handles (all getters None) though the clip is placed; `timeline append` finds the new items by diffing the timeline.
- Compound clips (nests) can be decomposed only on Resolve 21.2.1+ (`item decompose ... --yes`); on older versions do it by hand in Resolve.

## Cut, transitions, frame check

- `timeline cut --from F --to T --yes [--backup FILE.drt]`: ripple cut of the current timeline. Removes frames [F, T) (relative to the timeline start, like marker frames) from EVERY track and closes the gap; subtitles are split and shifted, markers inside are deleted, later ones move. Writes a .drt backup first (default `~/.cli-anything-davinci-resolve/backups`), checks every item afterwards, and on error says how to restore. Refuses locked tracks, drop-frame timelines and a cut through a transition (the hint is the `delete-clips` command that removes it). Use it instead of deleting clips and moving the rest by hand.
- `timeline add-transition --item N [--track video:1|audio:1] [--edge start|end|both] [--duration F] [--type NAME] [--with-audio] [--align left|center|right]`: at a cut it makes a crossfade, on a free edge a fade in/out. Video default "Cross Dissolve", audio "Cross Fade 0 dB" (also "Cross Fade -3 dB", "Cross Fade +3 dB"). **Audio fades: use this on the audio track**, not the clip's fade handle. `--with-audio` does the linked audio too. Transitions count as items on the track (`timeline items` shows them), so item numbers shift after adding one. Remove with `timeline delete-clips`.
- `timeline frames OUT.png [--at F ...] [--cuts] [--max-dimension 2000] [--per-sheet 36]`: rendered frames of the current timeline in a labelled grid (frame + timecode). Use `--cuts` to check an edit in one image.

- `timeline add-transitions --track audio:1 --type "Cross Fade +3 dB" --duration 2`: the same transition on every cut of a track (last cut first; cuts that already have one are skipped). `timeline copy-mix --from A --to B [--track audio:1] [--offset F]`: copies clip volumes, matching clips by start frame (not the crossfades). `timeline audit-cuts [--track audio:1] [--threshold -45]`: read-only; per spoken clip head/tail silence, inner pauses and frames to move the cut, measured on the SOURCE audio with ffmpeg (RMS in dBFS of 10 ms windows, mono 16 kHz; clip volume and effects are not counted, one window above the threshold counts as voice). A clip that cannot be measured is flagged and the rest goes on. A clip synced to external audio may be measured on the camera file's own sound.
- `timeline flatten-multicam [--track video:1] [--item N|@F] [--grade retain|copy]`: multicam items become plain clips of the active angle (linked audio stays multicam and stays linked). `timeline smart-reframe [--track] [--item]`: one item or the whole track, waits for each job. Both exit 1 if any item fails (`partial_failure`); flatten writes a .drt first. `timeline items --timeline NAME` reads a timeline without making it current. `timeline new NAME [--width --height --fps --mismatch scaleToCrop]`. `timeline append TIMELINE_NAME` nests a timeline as one clip when no media-pool clip has that name. `project reopen-last` (the project last opened with `project open`).
- `item decompose --linked` also decomposes the partner item; the result's `note` warns that effects on the compound are lost and all inner tracks come in.
- `keys undo|redo [--steps N] [--dry-run]` (macOS): Cmd+Z / Cmd+Shift+Z sent to Resolve (brought to the front first; keys never go to another app). The action is named from Edit > History (the checked entry is what undo takes back, the one above it what redo does): `--dry-run` only reports it; nothing is sent if there is nothing to undo or the menus cannot be read. Afterwards it returns the timeline state: re-read items. It undoes anything on the project's stack, work done by hand too, so check what is on top first. Tested live: an item property written through the API is undone and redone correctly. All keystroke functions live in `core/keys.py` (automix uses the same).
- `timeline insert-gap --at F --frames N [--exclude audio:3] [--backup FILE.drt] --yes`: writes a .drt, then opens empty space; items from F on, subtitles included, move right (last first, one MoveItems each, clip count checked), markers follow, excluded tracks (e.g. music) stay; refuses if an item crosses F or a track is locked. Transitions are not moved on their own: a `warning` says if some were lost. `media relink --bin PATH --to FOLDER [--recursive]`: relinks only that bin's clips and verifies each File Path (never scans the whole pool). `item decompose ... --move-map video:3=video:4 --move-map audio:2=audio:3`: puts the new items on other tracks of the same type after the decompose; the map and the tracks are checked before the compound is touched, chains like `2=3 3=4` are fine, and a .drt is written first.
- `timeline add-transition`: a centred transition that does not fit falls back to left, then right (unless --align is given); an existing transition is skipped (`skipped_existing`), not an error.
- `timeline automix [--wait S] [--track audio:N]` (macOS): AI Audio Assistant "Auto Mix" on the current timeline, sets the volume of every audio clip (manual volumes are replaced) and is meant to add Cross Fade +3 dB (2 frames) between clips of a track (none was added in the live runs). Run it right after the cut, before SFX and music, or it rewrites their levels. A .drt is written first (`backup`). Exit 1 (`no_change`) if no volume or crossfade changed. Auto Mix moves clips to new "... Copy" tracks and renumbers the audio tracks, with or without `--track`: read the timeline again before using track numbers. It also overwrites SFX and ambience levels. `--track` locks the other audio tracks for the run; after a `timeout` they stay locked, because the mix may still be running. After `--track`, `keys undo` takes back the track unlocks first, not the mix (restore the `.drt` in `backup`); without `--track` one undo takes back the whole mix. No API exists, so it sends Control+M and Return: Resolve jumps to the front for a few seconds; keys are sent only while Resolve is frontmost and the screen is unlocked (`screen_locked` otherwise). Needs Control+M bound to AI Audio Assistant and Accessibility permission for the terminal. Uses the delivery standard last chosen in the dialog.

## Version requirements (Resolve)

Every command is listed on every version; the check runs when the command runs and fails with `error_code: "unsupported"` (exit 1), naming the required and running version. `schema list` / `schema show` give `min_version` (commands and options); `doctor` warns (non-blocking, `version support`) about what the running version lacks. `--dry-run` does not connect, so it does not check the version.

- **21.1+**: `timeline add-transition`, `timeline add-transitions`. **21.2+**: `timeline frames`, `timeline flatten-multicam`.
- **21.1.2+**: `timeline insert-title --mode native`, `timeline insert-gap`, `effects search`, `item effects list|add|delete|enable|move`.
- **21.1.2+**: `timeline remove-silence --track audio:N --item N [--timeline NAME] [--threshold -25] [--min-frames F] [--pre-head F] [--post-tail F] [--crossfade] [--backup PATH] --yes`: RippleDeleteSilence, silent parts of an audio clip go, the gaps close, the linked video follows, later items shift. Writes a .drt backup first and fails with `clip_vanished` (plus the restore command) if the clip disappears (seen once in about eight runs), or with `no_change` if nothing was removed. Run on a duplicate timeline for a first pass. The defaults (-25 dB, no margins) cut into quiet speech: for a voice recorded low start from `--threshold -38 --min-frames 12 --pre-head 4 --post-tail 8` and listen. `item loudness --track audio:N --item N [--standard "EBU R128"]`: integrated LUFS and true peak (`integrated_lufs` is null when nothing was measured).
- **21.2.2+**: `compound info|markers|marker-add|rename|open --track video:1 --item N [--timeline NAME]` on a compound clip item (`not_compound` otherwise). `info` lists inner tracks and items; `marker-add --frame F --name X [--color --note --duration --custom-data]`; `open` opens the compound as a timeline tab (needed before locking tracks, deleting gaps or clips inside it; go back with `timeline set NAME`). To flatten it use `item decompose`.
- **21.2.1+** commands:
  - `render workstations`; `render get-workstation JOB_ID`; `render set-workstation JOB_ID HOSTNAME` (`""` local, `"*"` any remote; `"?"` is what Resolve uses for an unknown system). `render jobs` shows the job field `RemoteWorkstation`.
  - `item set-start FRAME` / `item set-end FRAME` `--track video:1 --item N [--timeline NAME] [--subframe] [--no-linked] [--overwrite]`: precision trim; FRAME in the units of `timeline items` start/end. Extending over a neighbour (linked items' tracks included) OVERWRITES it and is refused (`would_overwrite`) without `--overwrite`. Fractional FRAME needs `--subframe` and an audio track (video moves by whole frames only).
  - `item decompose --track video:1 --item N [--timeline NAME] [--linked] --yes`: replace a compound clip with its contents.
  - `timeline by-id ID`; `item by-id ID... [--timeline NAME]` (`not_found` if nothing matches, `missing` lists the unmatched ids).
  - `media rename-bin PATH NEW_NAME` (fails on a locked folder).
- **21.2.1+** options (refused on older versions, never sent unless given): `render add --at-source-resolution/--no-at-source-resolution` (needs render mode 'Individual clips': `api call Project.SetCurrentRenderMode --args '[0]'`), `--disable-sizing-blanking/--no-disable-sizing-blanking`, `--flat-pass off|clip-settings|always-on`; `media props --skip-empty` (not with `--key`); `timeline import PATH --no-set-project-settings`.
- `timeline import PATH [--name N]` (all versions; `--name` not for .drt). On 21.2.1+ Resolve by default ADAPTS THE PROJECT SETTINGS to the imported timeline: pass `--no-set-project-settings` to keep them.
- `project databases` / `use-database` work on every version: 21.2.1 "project library" calls are used when present, else the old database calls; output keeps `DbType`/`DbName`/`IpAddress`. The mapping Local=Disk, Network=PostgreSQL is an unconfirmed assumption; `Cloud` passes through.
- API notes for 21.2.1 (relevant to `api call`): `GetLeftOffset`/`GetRightOffset`/`SetLeftOffset`/`SetRightOffset` are now declared "only for items with media" (use `GetStart`/`GetEnd`/`SetStart`/`SetEnd` for the others); the source end frame getter is now described as the frame AFTER the last used one.
- The 21.2.1 features come from a diff of the API stub and have not been run against a live 21.2.1.
