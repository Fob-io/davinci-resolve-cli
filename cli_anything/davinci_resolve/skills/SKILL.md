---
name: "cli-anything-davinci-resolve"
description: "Drive DaVinci Resolve Studio from the shell: projects, media pool bins/import, timelines, markers, export, render queue. JSON output for agents."
---

# cli-anything-davinci-resolve

Thin CLI over the Resolve scripting API. Resolve holds all state; the CLI only keeps who has the turn.

`cli-anything-davinci-resolve [--json] <group> <command> [args]`: `--json` goes BEFORE the group.

This page is enough to start. For a command's options run `<group> <command> --help`. Before a destructive or unfamiliar command, search [REFERENCE.md](REFERENCE.md) for its name (limits, what it does not move, how to restore); do not read that file whole.

## Sharing Resolve with other sessions (before changing anything)
One Resolve, one current timeline: only the session with **the turn** may write. The first write takes it.
- Start of a job: `turn take --task "..."`, then open your project and timeline, even if they look open already. End, or long pause: `turn release` (at the first safe point when results show `"waiting"`).
- `resolve_busy`: nothing was done. Run `turn wait --task "..."` in the background and continue when it ends (60 s for your first command). Reading works meanwhile. Never `release --force` unless the user asks, never go around it (raw API, MCP, `RESOLVE_CLI_TURN=off`).
- `moved_under_you`: project or timeline was switched; do not retry. Read `status`, then go back, or `turn take` if what is open is right.
- After a lost turn, re-read the timeline. Your own API scripts: `turn run -- python3 script.py`. After `render start`: `render wait JOB_ID`.

## Conventions
- Tracks: `video:1` / `V1`. Items: `--item N` (1-based, transitions count) or `--item @FRAME`.
- Frames: `start`/`end` from `timeline items`, `move-items --to`, `item set-start|set-end`, `copy-grade --src-from` are absolute; `rel_start`, `@FRAME`, `--at`, `cut --from/--to`, markers and In/Out count from the timeline start.
- Errors: exit 1 (2 = Resolve not answering), `{"error","error_code","hint"}`; follow the hint.
- Destructive commands need `--yes`. `--dry-run` sends nothing. Do not kill a multi-step edit (cut, insert-gap, automix, move-items, append, subs apply, decompose).

## Commands
- `status`, `doctor`, `launch`, `schema list|show CMD`
- `timeline`: list new set info rename duplicate snapshot versions delete import export dump items tracks add-track delete-track track-name track-lock track-enable playhead inout frames
- `timeline` (editing): append insert insert-title cut insert-gap move-items delete-clips add-transition add-transitions copy-mix audit-cuts remove-silence fusion-clip flatten-multicam smart-reframe automix by-id
- `marker`: add list set-color delete
- `media`: tree clips import new-bin rename-bin relink replace props set-prop metadata set-metadata set-color transcript analyze markers marker-add marker-delete
- `item`: props speed enable fades color flags loudness export-frame decompose set-start set-end takes take-add take-select take-delete take-finalize ai effects markers marker-add marker-delete by-id
- `project`: list info open new save rename delete folders cd mkdir rmdir import export archive databases use-database get-setting set-setting reopen-last
- `render`: presets preset-* formats add jobs start wait delete busy burnin-* workstations get/set-workstation
- `color`: nodes node-set reset copy-grade apply-drx set-cdl export-lut versions version-* groups group-*
- `fusion`: comps add-comp load-comp rename-comp export-comp delete-comp tools add-tool delete-tool connect inputs get-input set-input keyframe dump save-tool bbox
- `subs`: export-voice transcribe generate generate-status apply check-voice list cleanup
- `compound`: info rename open markers marker-add. `stills`: list grab export delete import albums. `effects search`. `storage`, `settings`, `layout`, `analysis`. `keys undo|redo` (macOS)
- `api search|describe|call`: any other scripting API method. Use a dedicated command when one exists.

## Traps
- `timeline cut` and `insert-gap` edit every track and write a `.drt` backup first; `move-items` does not move timeline markers or unlinked subtitles.
- `automix` replaces every clip level and renumbers audio tracks: only right after the cut.
- `remove-silence` defaults cut quiet speech: see REFERENCE.md for safer values.
- Check an edit with `timeline items`, or one image with `timeline frames OUT.png --cuts`.
