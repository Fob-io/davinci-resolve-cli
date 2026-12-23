# cli-anything-davinci-resolve

Command-line interface to **DaVinci Resolve Studio** through its Python scripting API.
Resolve holds all state; the CLI is a thin layer over the live app.

## Requirements
- DaVinci Resolve Studio running, with Preferences > System > General > *External scripting using: Local*.
- Python 3.10-3.13 (Resolve's `fusionscript` does not load on 3.14).
- Effects commands (`effects search`, `item effects ...`) need Resolve **21.1.2 or later**.
- `timeline add-transition` needs **21.1**, `timeline frames` **21.2**, `insert-title --mode native` **21.1.2**.
- `timeline remove-silence` and `item loudness` need **21.1.2**; the `compound` group needs **21.2.2** (not yet run against a live 21.2.2).
- Remote rendering workstations, `item set-start|set-end|decompose|by-id`, `timeline by-id`, `media rename-bin` and the
  options `render add --at-source-resolution|--disable-sizing-blanking|--flat-pass`, `media props --skip-empty`,
  `timeline import --no-set-project-settings` need Resolve **21.2.1 or later** (not yet run against a live 21.2.1).
  Older versions answer `error_code: "unsupported"`; `doctor` and `schema list` show what needs what.

## Install
```bash
python3.11 -m venv ~/.venvs/resolve-cli
~/.venvs/resolve-cli/bin/pip install "git+https://github.com/Fob-io/davinci-resolve-cli.git"
```
Binary: `~/.venvs/resolve-cli/bin/cli-anything-davinci-resolve`. Check the setup with `cli-anything-davinci-resolve doctor`.

## Usage
```bash
cli-anything-davinci-resolve --json status
cli-anything-davinci-resolve project list
cli-anything-davinci-resolve media import clip.mov --bin Footage
cli-anything-davinci-resolve timeline new "Cut v1"
cli-anything-davinci-resolve marker add 120 --color Red --name "fix audio"
cli-anything-davinci-resolve render add ~/Exports --preset "YouTube 1080p" --name final
cli-anything-davinci-resolve render start
```
Anything without a dedicated command: `api search|describe|call` (see SKILL.md). Example:
`cli-anything-davinci-resolve api call Timeline.GetMarkers`.
No subcommand starts the REPL. Every command supports `--json` (placed before the group: `--json media tree`).
Errors exit 1 (2 if Resolve is unreachable) and print `{"error": ..., "error_code": ...}` in JSON mode.

**Several sessions on one Resolve:** only the session that has the turn may change things (`resolve_busy`,
`turn wait`, `moved_under_you`). How it works: "Sharing one Resolve" in the repository's README.

## Tests
```bash
.venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_core.py cli_anything/davinci_resolve/tests/test_turn.py
# real Resolve, holding the turn:
CLI_ANYTHING_FORCE_INSTALLED=1 .venv/bin/cli-anything-davinci-resolve turn run --task e2e -- \
  .venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_full_e2e.py -v -s
```
E2E tests need a running Resolve with nobody using it. They EMPTY and reuse one project, `cli_anything_test` in the root folder or the one named by `RESOLVE_CLI_TEST_PROJECT` ("Folder/Name"), then reopen the project that was open.
