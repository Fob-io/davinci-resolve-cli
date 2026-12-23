# TEST.md — cli-anything-davinci-resolve

## Plan
- `test_core.py` (201 unit; project/media/timeline/render guards, `api` catalogue and receivers, bulk clip ops, playhead restore, stills (selection, mkdir, retry, --yes), Fusion (read-back), node graph), playhead restore): fake Resolve object. Project open/new guards (unknown, duplicate, no project, save-only-if-saved), media (missing file, unknown bin), timeline (bad marker color, failed AddMarker, bad track, unknown export format), render (missing dir, unknown preset, empty job id).
- `test_full_e2e.py` (26 E2E on real Resolve; incl. `api`, bulk clip ops/playhead, and a stills + Fusion + node-graph flow on a scratch project): CLI subprocess via `_resolve_cli`.
  - Workflow "ingest to delivery": new scratch project -> setting round-trip -> nested bins -> timeline -> marker add/list/delete -> .drt export -> ffmpeg test clip -> import -> append -> render queue -> real render -> verify file exists, size, ISO-media magic.
  - They use one project, EMPTIED at start and kept afterwards: `cli_anything_test` in the root folder, or the one named by `RESOLVE_CLI_TEST_PROJECT` ("Folder/Name"). The project, folder and page open before are put back at the end.

## The traffic light (`test_turn.py`, unit only, 67 tests)
In-process with a fake Resolve: take / busy / reads free, expiry (also suspended while a command runs, and counted from its end), dead and reused process numbers, same session after `/clear`, release and force, `--for`, damaged `turn.json`, off switch, state folder variable, queue order, Green Room (tickets, task carried to the turn, leaving the line, cancelled wait, `turn watch` output and that it changes nothing), 60 s reservation, `waiting` in results, `moved_under_you` and its ways out, `--dry-run`.
Every command: each must be in exactly one of read / `MOVES_UI` / `WRITES` / turn (`agent.py`), so **a new command fails the suite until it is sorted**; with another session holding the turn, every writing command must answer `resolve_busy` and no reading one.
Real processes, loading a fake `DaVinciResolveScript` from a temporary folder: two sessions at once, two commands of one session, killed command, `turn run` with nested, doubly nested and parallel nested commands, killed wrapper, stale token, exit status.
`conftest.py` gives every test its own state folder and a made-up session, and makes the real `DaVinciResolveScript` unimportable. It leaves `test_full_e2e.py` alone, which must respect the real turn. Run that suite inside one: `cli-anything-davinci-resolve turn run --task e2e -- python -m pytest …/test_full_e2e.py` (its CLI calls are then nested, so its raw API switches do not trigger `moved_under_you`, and a busy turn stops it before it starts).

Run: `python -m pytest cli_anything/davinci_resolve/tests/test_core.py cli_anything/davinci_resolve/tests/test_turn.py`.

Checked by hand on Resolve 21.2.2 (2026-12-23), two made-up session ids on a scratch copy of a project: a write from the second session answers `resolve_busy` and reading still works; a timeline switched outside the CLI gives `moved_under_you`, and `timeline set` clears it; the same project reopened outside the CLI is not reported (unique ids are stable); a CLI write inside `turn run` does not block; `turn wait` hands the turn over and the freed turn is reserved for the waiting session.

Green Room, by hand with real processes on a throwaway state folder, no Resolve (2026-12-23): two `turn wait` in line behind a holder, `turn watch --once`, the first woken on release and the turn reserved for it, leaving the line.

**Not verified on a real Resolve:** a long writing command holding the turn against a second session (unit only); expiry after 10 minutes; Not verified either: that `CODEX_THREAD_ID` reaches the commands Codex runs.

## Version gating and Resolve 21.2.1 (unit only)
`test_core.py` also covers, with a fake that behaves like the scripting bridge (unknown method = None): version detection (list and string forms) at 21.1.1 / 21.2.0 / 21.2.1 / 22.0, command and option gates, the second guard for a missing method, effects gate (21.1.2), the `internal` error path, command path under `python -m`, schema `min_version`, project library / database fallback in both directions, remote workstations, render settings (never sent unless asked), precision trim and its overwrite refusal (linked items included), decompose, lookups by unique id, bin rename, `--skip-empty`, `timeline import`.

Run: `python -m pytest cli_anything/davinci_resolve/tests/test_core.py` (201 passed, no Resolve needed).

**Not verified at runtime (no Resolve 21.2.1 available):** every 21.2.1 signature and return value; which class owns the remote-rendering and unique-id methods; the Local=Disk / Network=PostgreSQL mapping; whether the old database calls still exist on 21.2.1; frame units of SetStart/SetEnd; `GetClipProperty(None, {"skipEmpty": True})` over the bridge; `setProjectSettings`; `DecomposeInPlace` living on TimelineItem and the compound's unique id disappearing afterwards; the return shape of `GetItemsByUniqueIds` (list and dict handled); whether `GetRenderJobRemoteWorkstation` returns exactly what was set (the read-back is a strict match); whether linked items move to the same frame (the overlap check assumes so, e.g. L-cuts). Nothing was run live on any version.

## Results (E2E on Resolve 21.2.2.9, 2026-12-23)
`pytest test_full_e2e.py` inside `turn run`: **26 passed** (91 s).

Artifacts of an earlier release: `.drt` 17,155 bytes; render `rendered.mov` 410,253 bytes (H.264 Master preset writes .mov).

## Findings from E2E
- `Timeline.SetCurrentTimecode` returns True for impossible values (99:99:99:99 -> 100:40:42:09): CLI reads back and restores.
- Stub omits legacy methods that still work (`Project.GetSetting`): `api call` allows them, flags `in_stub: false`.

- After `Project.SaveAsNewRenderPreset` Resolve 21.2.2 ignores `SetTrackLock` (it returns True): a ripple insert then split the clip on a "locked" track. `subs export-voice --method render` no longer uses a temporary preset, and `insert-title --mode ripple` reads the locks back before inserting.
- With the Deliver page open (`render add` leaves it open) an appended SRT ignores the playhead and lands after the last clip: `subs apply` opens the Edit page first.
- `Project.SetRenderSettings` refuses the whole dict when `CustomName` is empty; `%{Timeline Name}` is accepted and follows the timeline.
- `Fusion SetInput` returns None and ignores bad names silently: read-back added. `GrabStill` works from the Edit page; `ExportStills` writes image + .drx and needs the folder to exist (CLI creates it).

## Manual round (Resolve 21.2.2, 2026-12-23, scratch copy of a real multicam project, 4K)
| Command | Result |
|---|---|
| `timeline cut` | 897 items removed from a 20-minute timeline, markers repaired |
| `media relink --recursive` | 296 of 296 clips relinked to another disk, 22 s |
| `timeline flatten-multicam` | 23 of 23, same frames before and after. `FlattenMulticam` drops the video-audio link (fixed: linked again) |
| `timeline remove-silence` | audio and video stay in sync. With the defaults (-25 dB, no margins) a quiet take lost 10 of 105 words and clipped 5; with `--threshold -38 --min-frames 12 --pre-head 4 --post-tail 8` no spoken word was lost |
| `timeline smart-reframe` | 8 of 8 on a vertical timeline; small horizontal corrections only |
| `subs apply` | SRT import forced to fail after the old subtitles were gone: they came back identical. A locked track is refused |
| `project use-database` | PostgreSQL to disk and back |
| `project reopen-last` | failed from the root folder, where Resolve restarts (fixed: the folder path is remembered) |
| `marker add` | without `--name` always failed: Resolve refuses empty marker names (fixed) |

## Coverage notes / gaps
- `timeline automix` (live, screen unlocked): about 75 s on a 2-minute timeline (3000 frames); it moves clips to new "... Copy" tracks, renumbers the tracks and overwrites SFX and ambience levels; one `keys undo` takes the whole mix back, tracks included. `--track audio:N` changes only that track (about 15 s); tracks locked for it are unlocked by name, a lock set by hand stays. After `--track`, the top of the undo stack is the unlock entries, not the mix.
- `keys undo|redo`: tried live, both work.
- Not run on real Resolve: cloud projects, the REPL loop.
- Fixes found by E2E: `project new` must save (else not listed); render needs non-empty timeline (added `timeline append`).
