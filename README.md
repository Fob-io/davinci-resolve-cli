# cli-anything-davinci-resolve

**Let your AI agent do the boring part of the edit in DaVinci Resolve.**

Opening a gap for one more shot, copying a mix onto a new cut, adding the same crossfade to every cut, finding
clipped heads and tails: by hand that is hundreds of clicks. Here each one is a single command in your terminal, which
you or any AI agent can run.

- **One command per chore.** Commands check the result, refuse unsafe moves and ask for `--yes` before destructive edits.
- **Safe with several agents.** Separate sessions using this CLI take turns on Resolve
  ([Green Room](#sharing-one-resolve-the-turn)).
- **Faster than the official MCP in our test.** 15% less time and 5% less cost over 25 runs
  ([benchmark and its limits](#benchmark)).

It works with **DaVinci Resolve Studio** on macOS.

## Contents

- ### → [Install](#install)
- ### → [Use it](#use-it)
- ### → [CLI or MCP?](#cli-or-mcp)
- ### → [Benchmark](#benchmark)
- ### → [Sharing one Resolve: the turn](#sharing-one-resolve-the-turn)
- ### → [Development](#development)
- ### → [License](#license)

## Install

You need:

- macOS with **DaVinci Resolve Studio** (the free version does not allow external scripting).
- In Resolve: *Preferences > System > General > External scripting using: **Local***.
- **Python 3.10 to 3.13** (Resolve's scripting library does not load on 3.14).

```bash
python3.11 -m venv ~/.venvs/resolve-cli
~/.venvs/resolve-cli/bin/pip install "git+https://github.com/Fob-io/davinci-resolve-cli.git"
ln -s ~/.venvs/resolve-cli/bin/cli-anything-davinci-resolve ~/.local/bin/   # optional: put it on your PATH
```

With `pipx`: `pipx install --python python3.11 git+https://github.com/Fob-io/davinci-resolve-cli.git`

## Use it

Open Resolve, then:

```bash
cli-anything-davinci-resolve doctor          # is everything in place?
cli-anything-davinci-resolve status          # version, page, project, timeline
cli-anything-davinci-resolve timeline --help # what can be done on a timeline
cli-anything-davinci-resolve                 # interactive mode
```

For example, a crossfade on every cut of the first audio track:

```bash
cli-anything-davinci-resolve timeline add-transitions --track audio:1 --type "Cross Fade +3 dB" --duration 2
```

**With an AI agent**, point it to [`SKILL.md`](cli_anything/davinci_resolve/skills/SKILL.md): the rules and every
editing command on one page. Details of each command are in
[`REFERENCE.md`](cli_anything/davinci_resolve/skills/REFERENCE.md), which is handy for people too.

Good to know:

- `--json` gives machine-readable output and goes **before** the command: `--json media tree`.
- Every command that changes something accepts `--dry-run`.
- Anything without its own command is still reachable: `api search`, `api describe` and `api call` cover the whole
  scripting API (about 500 methods).
- Undo, redo and AI Auto Mix have no API, so the CLI presses the keys in Resolve for you.
- Subtitle transcription also needs `stable_whisper`; `doctor` tells you if it is missing.

### Resolve versions

Most commands work on any recent version. These need a newer one, and answer `unsupported` otherwise:

| Resolve | Needed for |
|---|---|
| 21.1 | `timeline add-transition`, `add-transitions` |
| 21.1.2 | effects commands, `timeline insert-gap`, `move-items`, `insert-title --mode native`, `timeline remove-silence`, `item loudness` |
| 21.2 | `timeline frames`, `timeline flatten-multicam` |
| 21.2.1 | `item decompose`; also remote render workstations, `item set-start` and `set-end`, lookups by id, `media rename-bin` (these have no live test yet) |
| 21.2.2 | `compound` commands (no live test yet) |

`doctor` and `schema list` show what your version supports.

## CLI or MCP?

Resolve ships its own MCP server, made by Blackmagic Design. There the agent edits by writing a Python script each
time. It is a good tool and both can be installed side by side.

| | This CLI | Official Resolve MCP |
|---|---|---|
| Editing chores (gaps, crossfades, mix copy, cut audit) | one command | the agent writes a script |
| Checking the result, confirming destructive edits | built into the commands | up to each script |
| Undo, redo, AI Auto Mix | yes | not available |
| Showing rendered frames to the agent | as image files | as images in the reply |
| Where it runs | any terminal: Claude Code, Codex, cron, you | an MCP client |
| Setup | `pip install` | included with Resolve |

A command line also has two practical advantages: its output can be filtered before it reaches the model, and a
command is easy to log, review and run again.

## Benchmark

The same five tasks, five times each, with both tools: 50 runs in one session. Claude Sonnet 5.6 at medium effort,
on a short test timeline. A script checked every result, and **both got all 25 runs right**.

| Total of 25 runs | This CLI | Official MCP | CLI compared to MCP |
|---|---|---|---|
| Time | **236 s** | 277 s | 15% less |
| Cost (API list price) | **$1.37** | $1.45 | 5% less |
| Tool calls | **84** | 102 | 18% fewer |
| Tokens written | **19,688** | 33,318 | 41% fewer |
| Tokens read | 1.31M | **1.13M** | 16% more |

```mermaid
xychart-beta
    title "Total time, seconds (lower is better)"
    x-axis ["This CLI", "Official MCP"]
    y-axis "seconds" 0 --> 300
    bar [236, 277]
```

```mermaid
xychart-beta
    title "Total cost, USD (lower is better)"
    x-axis ["This CLI", "Official MCP"]
    y-axis "USD" 0 --> 1.6
    bar [1.37, 1.45]
```

### Task by task

The CLI does clearly better on the two repetitive edits (2 and 3). The MCP does better on a quick read (1), and costs
less on tasks 4 and 5. Each cell reads **CLI / MCP**, median of five runs, better value in bold.

| Task | Time (s) | Cost (USD) | Tool calls |
|---|---|---|---|
| 1. List the clips on a track | 7.3 / **5.3** | 0.043 / **0.022** | 2 / 2 |
| 2. Crossfade on every cut | **8.5** / 11.5 | **0.050** / 0.086 | **3** / 6 |
| 3. Open a gap and move what follows | **7.9** / 14.8 | **0.054** / 0.081 | **3** / 5 |
| 4. Duplicate a timeline with two tracks only | 8.8 / 8.8 | 0.060 / **0.046** | 4 / **3** |
| 5. Find silence at the start and end of each clip | 14.9 / 15.1 | 0.078 / **0.057** | 4 / 4 |

### Limits of this test

- One model, one small timeline, five repetitions.
- We chose the tasks. Tasks 2 to 5 each have their own CLI command, some added just before the first test.
- The CLI's agent guide was rewritten after earlier rounds where the CLI cost more or was slower. These are the
  results of the one round run after that; tasks and checks did not change.
- The cost difference is small: the CLI was cheaper in 4 repetitions out of 5. It was faster in all 5.
- Task 5 is not a like-for-like comparison: the CLI setup could only use its own commands, while the MCP setup could
  also run any code to read the audio.

## Sharing one Resolve: the turn

Resolve has **one current project and one current timeline** for the whole computer. If one agent switches timeline
while another is cutting, the second one cuts in the wrong place.

So only one session at a time may change things: the one that has **the turn**. The others can still read, and wait in
the **Green Room**, the backstage of this CLI. It is on by default, with nothing to set up and no server.

You do not have to do anything: the first command that changes something takes the turn. An agent with a longer job
says what it is doing, and gives the turn back at the end:

```bash
cli-anything-davinci-resolve turn take --task "red markers"
cli-anything-davinci-resolve marker add 120 --color Red
cli-anything-davinci-resolve turn release
```

### Waiting in line

A second session that tries to change something is stopped before anything happens:

```json
{"error": "Resolve is in use by 'Second cut review' (red markers) for 4 min, last command 20 s ago",
 "error_code": "resolve_busy", "hint": "Join the line with: ... turn wait --task '...'"}
```

It then takes a ticket with `turn wait --task "subtitles"`, run in the background. The command ends when its turn
comes: first in, first served.

### Watching who is on

```bash
cli-anything-davinci-resolve turn watch
```

```
GREEN ROOM - DaVinci Resolve

🔴 Second cut review
   red markers
   Client project / 15 - v2
   for 4 min, last command 20 s ago

1. #1 Client A video - music (2 min)
2. #2 Client B video - subtitles (40 s)
```

It refreshes until you press Ctrl-C and changes nothing. `turn watch --once` prints it once; `turn status` gives the same facts for scripts.

### Rules

| Situation | What happens |
|---|---|
| Reading (`status`, `timeline items`, `media tree`...) | Never needs the turn |
| Changing anything, including what is on screen, or any `api call` | Needs the turn |
| While the holder works | Each command renews the turn; a running command never expires |
| 10 minutes without commands, or the session is closed | The turn is free again |
| Your turn comes | You have 60 seconds to run a command, then it passes on |
| Leaving the line | `turn release` |
| Long render | Follow `render start` with `render wait JOB_ID`, which keeps the turn |
| Keep the others out while you work by hand | `turn take --task "user at work" --for 60` (minutes) |
| Take the turn away from a session | `turn release --force --yes`, only if you mean it |

### If someone switches project or timeline

The CLI cannot stop a person with a mouse, but it notices. If the project or timeline changed since your last command,
it does nothing and answers `moved_under_you`. Go back with `project open` and `timeline set`, or accept what is open
now with `turn take`.

It can only compare with what you had open before. A new session writes into whatever is open, so **open your project
and timeline first**.

### Your own scripts

```bash
cli-anything-davinci-resolve turn run --task "color match" -- python3 match.py
```

The script holds the turn while it runs. CLI commands it starts do not wait for it (keep the
`RESOLVE_CLI_TURN_TOKEN` environment variable).

### What it does not cover

- **Only this CLI waits in line.** The mouse, Resolve's MCP servers and other scripts are not blocked.
- **A session is a chat, not an agent.** Claude Code is recognized by its session, Codex by its thread, a terminal by
  its window. Subagents of the same chat count as one, so they do not queue among themselves.
- **Same timeline edits are not detected.** Only a switched project or timeline.
- State lives in `~/.cli-anything-davinci-resolve` (move it with `RESOLVE_CLI_STATE_DIR`; all sessions must share it).
  `RESOLVE_CLI_TURN=off` turns the turn off.

## Development

```bash
git clone https://github.com/Fob-io/davinci-resolve-cli.git && cd davinci-resolve-cli
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_core.py cli_anything/davinci_resolve/tests/test_turn.py -v   # no Resolve needed
```

After adding or changing a command, run `.venv/bin/python scripts/gen_commands.py` to update `SKILL.md`.

The end-to-end tests need a running Resolve that nobody is using. They **empty** and reuse one project,
`cli_anything_test` in the root folder (or the one in `RESOLVE_CLI_TEST_PROJECT`, as "Folder/Name"), then reopen
yours:

```bash
CLI_ANYTHING_FORCE_INSTALLED=1 .venv/bin/cli-anything-davinci-resolve turn run --task e2e -- .venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_full_e2e.py -v -s
```

Built on the Python scripting API with the [CLI-Anything](https://github.com/HKUDS/CLI-Anything) layout.

## License

MIT, see [LICENSE](LICENSE).
