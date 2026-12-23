# TEST.md — cli-anything-davinci-resolve

## Plan
- `test_core.py` (194 unit; project/media/timeline/render guards, `api` catalogue and receivers, bulk clip ops, playhead restore, stills (selection, mkdir, retry, --yes), Fusion (read-back), node graph), playhead restore): fake Resolve object. Project open/new guards (unknown, duplicate, no project, save-only-if-saved), media (missing file, unknown bin), timeline (bad marker color, failed AddMarker, bad track, unknown export format), render (missing dir, unknown preset, empty job id).
- `test_full_e2e.py` (26 E2E on real Resolve; incl. `api`, bulk clip ops/playhead, and a stills + Fusion + node-graph flow on a scratch project): CLI subprocess via `_resolve_cli`.
  - Workflow "ingest to delivery": new scratch project -> setting round-trip -> nested bins -> timeline -> marker add/list/delete -> .drt export -> ffmpeg test clip -> import -> append -> render queue -> real render -> verify file exists, size, ISO-media magic.
  - They use one project, EMPTIED at start and kept afterwards: `cli_anything_test` in the root folder, or the one named by `RESOLVE_CLI_TEST_PROJECT` ("Folder/Name"). The project, folder and page open before are put back at the end.

## Version gating and Resolve 21.2.1 (unit only)
`test_core.py` also covers, with a fake that behaves like the scripting bridge (unknown method = None): version detection (list and string forms) at 21.1.1 / 21.2.0 / 21.2.1 / 22.0, command and option gates, the second guard for a missing method, effects gate (21.1.2), the `internal` error path, command path under `python -m`, schema `min_version`, project library / database fallback in both directions, remote workstations, render settings (never sent unless asked), precision trim and its overwrite refusal (linked items included), decompose, lookups by unique id, bin rename, `--skip-empty`, `timeline import`.

Run: `python -m pytest cli_anything/davinci_resolve/tests/test_core.py` (194 passed, no Resolve needed).

**Not verified at runtime (no Resolve 21.2.1 available):** every 21.2.1 signature and return value; which class owns the remote-rendering and unique-id methods; the Local=Disk / Network=PostgreSQL mapping; whether the old database calls still exist on 21.2.1; frame units of SetStart/SetEnd; `GetClipProperty(None, {"skipEmpty": True})` over the bridge; `setProjectSettings`; `DecomposeInPlace` living on TimelineItem and the compound's unique id disappearing afterwards; the return shape of `GetItemsByUniqueIds` (list and dict handled); whether `GetRenderJobRemoteWorkstation` returns exactly what was set (the read-back is a strict match); whether linked items move to the same frame (the overlap check assumes so, e.g. L-cuts). Nothing was run live on any version. The E2E suite was not run for this change.

## Results (E2E on Resolve 21.2.2.9, 2026-12-23)
`pytest test_full_e2e.py`: **25 passed**. `TestEditCommandsE2E`, added right after, passed in a run of its own; the 26 tests have not been run together yet.

Artifacts of an earlier release: `.drt` 17,155 bytes; render `rendered.mov` 410,253 bytes (H.264 Master preset writes .mov).

## Findings from E2E
- `Timeline.SetCurrentTimecode` returns True for impossible values (99:99:99:99 -> 100:40:42:09): CLI reads back and restores.
- Stub omits legacy methods that still work (`Project.GetSetting`): `api call` allows them, flags `in_stub: false`.

- After `Project.SaveAsNewRenderPreset` Resolve 21.2.2 ignores `SetTrackLock` (it returns True): a ripple insert then split the clip on a "locked" track. `subs export-voice --method render` no longer uses a temporary preset, and `insert-title --mode ripple` reads the locks back before inserting.
- With the Deliver page open (`render add` leaves it open) an appended SRT ignores the playhead and lands after the last clip: `subs apply` opens the Edit page first.
- `Project.SetRenderSettings` refuses the whole dict when `CustomName` is empty; `%{Timeline Name}` is accepted and follows the timeline.
- `Fusion SetInput` returns None and ignores bad names silently: read-back added. `GrabStill` works from the Edit page; `ExportStills` writes image + .drx and needs the folder to exist (CLI creates it).

## Coverage notes / gaps
- Not run on real Resolve by these tests: `project use-database`, `project reopen-last`, `timeline automix`, `timeline remove-silence`, `timeline flatten-multicam`, `timeline smart-reframe`, `media relink`, `keys undo|redo`, a `subs apply` that fails halfway (its rollback is tested on the fake only), cloud projects, the REPL loop.
- Fixes found by E2E: `project new` must save (else not listed); render needs non-empty timeline (added `timeline append`).
