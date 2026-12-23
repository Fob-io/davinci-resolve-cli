# cli-anything-davinci-resolve

**Let your AI agent do the boring part of the edit in DaVinci Resolve.** Opening a gap for one more shot, copying
a mix onto a new cut, adding the same crossfade to every cut, finding clipped heads and tails: in the UI that is
hundreds of clicks, and Resolve's scripting API is low-level, has no undo, and often reports success when nothing
happened. This CLI turns those chores into single commands with `--json` output that check the result, refuse unsafe
moves, and ask for `--yes` before destructive ones. What the API cannot do at all (undo/redo, AI Auto Mix) is driven
by keystrokes on macOS.

**Measured against Resolve's official MCP** on five editing tasks, both got every run right; in total the CLI was
15% faster and 5% cheaper, with 18% fewer tool calls ([benchmark and its limits](#task-benchmark)).

**Run several agents on one Resolve.** They take turns instead of cutting in each other's timeline: one works, the
others wait in the [Green Room](#green-room-many-agents-one-resolve), and you can watch who is on.

It is an agent-native CLI for **DaVinci Resolve Studio**, built on the Python scripting API with the
[CLI-Anything](https://github.com/HKUDS/CLI-Anything) harness layout (`cli_anything.davinci_resolve`). Resolve holds
all state; the CLI is a thin layer that keeps only [who has the turn](#sharing-one-resolve-the-turn). The whole scripting API (~500 methods) stays reachable through
`api search|describe|call`. Agents start from the short [`SKILL.md`](cli_anything/davinci_resolve/skills/SKILL.md) and look up details in
[`REFERENCE.md`](cli_anything/davinci_resolve/skills/REFERENCE.md).

## Contents

- [Why a CLI, and not only an MCP server?](#why-a-cli-and-not-only-an-mcp-server)
- [This CLI vs the official DaVinci Resolve MCP](#this-cli-vs-the-official-davinci-resolve-mcp)
  - [How much the agent has to read](#how-much-the-agent-has-to-read)
  - [Task benchmark](#task-benchmark)
- [Requirements](#requirements)
- [Install](#install-any-mac)
- [First run](#first-run)
- [Sharing one Resolve: the turn](#sharing-one-resolve-the-turn)
  - [Green Room: many agents, one Resolve](#green-room-many-agents-one-resolve)
- [Command reference](cli_anything/davinci_resolve/skills/REFERENCE.md)
- [Development](#development)
- [License](#license)

## Why a CLI, and not only an MCP server?

An MCP server gives an agent a set of tools inside an MCP client. A command line program works anywhere there is a
shell, which gives a few practical advantages:

- **Works with any agent, and without one.** Claude Code, Codex, a cron job, a Makefile or you in the terminal run the
  same command. No MCP client or server configuration.
- **Composable.** `--json` output pipes into `jq`, loops and other tools, so large results can be filtered before they
  ever reach the model's context.
- **Discovered step by step.** `--help` describes one level at a time, so an agent can read only the group it needs.
- **Repeatable.** A command line is easy to log, review, put in a script and run again.

## This CLI vs the official DaVinci Resolve MCP

Resolve ships its own MCP server (Blackmagic Design). Its main way to edit is `run_script`: the agent writes Python
against the scripting API each time. It is a good tool, and the two can be installed side by side.

| | This CLI | Official Resolve MCP |
|---|---|---|
| Common edit chores (gaps, crossfades on every cut, mix copy, cut audit) | one command | the agent writes a script |
| Result check after writing, `--yes` on destructive commands | built into the commands | up to the script the agent writes |
| Undo/redo and AI Auto Mix (no API, keystrokes) | yes, macOS | not among its tools |
| Show rendered frames to the agent | exports image files (`timeline frames`) | returns images directly (`get_image`, `get_thumbnails`) |
| Setup | `pip install` | included with Resolve |
| Full scripting API | `api search\|describe\|call` | `run_script` |

### How much the agent has to read

Characters of text, measured on Resolve 21.2.2 (roughly 4 characters per token). These are **static sizes, not a
task benchmark**; measured runs are in [Task benchmark](#task-benchmark).

```mermaid
xychart-beta
    title "Text the agent reads, in thousands of characters"
    x-axis ["CLI --help path", "CLI SKILL.md", "CLI REFERENCE.md", "MCP tool definitions", "MCP full API stub"]
    y-axis "k chars" 0 --> 180
    bar [5.3, 13.8, 26.8, 24.5, 174]
```

- The three `--help` pages down to one command (`--help`, `timeline --help`, `timeline add-transitions --help`) are
  about 5,300 characters.
- `SKILL.md`, the page an agent reads first, is about 14,000 characters: the rules and one signature line per editing
  command. It is generated from the CLI. The full `REFERENCE.md` is meant to be searched, not read whole.
- The MCP does not need the full stub for every job: one `search_scripting_api` call can return under 1,000 characters.

### Task benchmark

Both passed every run (25/25 each). Summed over all runs, the CLI cost 5% less, took 15% less time, made 18% fewer
tool calls and wrote 41% fewer tokens. It read 16% more tokens (input and cache: 1.31M vs 1.13M).

The gain comes from editing chores that have a dedicated command (tasks 2 and 3). For a quick read (task 1) the MCP
is faster and cheaper, and on tasks 4 and 5 the MCP is cheaper at about the same speed.

50 headless Claude Code runs: 5 tasks × 5 repetitions × 2 setups, Sonnet 5.6 at medium effort, on a short test
timeline, the two setups alternated in one session. A script compared the timeline (or the answer) with the expected
result. Medians of 5 runs; the last row is the total of 25 runs.

| Task | Cost (USD) CLI / MCP | Time (s) CLI / MCP | Tool calls CLI / MCP | Output tokens CLI / MCP |
|---|---|---|---|---|
| 1. List the clips on V1 | 0.043 / **0.022** | 7.3 / **5.3** | 2 / 2 | 642 / **490** |
| 2. Crossfade on every cut | **0.050** / 0.086 | **8.5** / 11.5 | **3** / 6 | **606** / 1343 |
| 3. Open a gap, move everything after it | **0.054** / 0.081 | **7.9** / 14.8 | **3** / 5 | **682** / 1877 |
| 4. Duplicate keeping only V1 and A1 | 0.060 / **0.046** | 8.8 / 8.8 | 4 / **3** | **618** / 961 |
| 5. Silence at head and tail of each clip * | 0.078 / **0.057** | 14.9 / 15.1 | 4 / 4 | **1562** / 1965 |
| All 25 runs, total | **1.37** / 1.45 | **236** / 277 | **84** / 102 | **19,688** / 33,318 |

```mermaid
xychart-beta
    title "Total of 25 runs: time in seconds (lower is better)"
    x-axis ["CLI", "Official MCP"]
    y-axis "seconds" 0 --> 300
    bar [236, 277]
```

```mermaid
xychart-beta
    title "Total of 25 runs: cost in US cents (lower is better)"
    x-axis ["CLI", "Official MCP"]
    y-axis "cents" 0 --> 160
    bar [137, 145]
```

```mermaid
xychart-beta
    title "Median time per task, seconds (lower is better)"
    x-axis ["1 CLI", "1 MCP", "2 CLI", "2 MCP", "3 CLI", "3 MCP", "4 CLI", "4 MCP", "5 CLI", "5 MCP"]
    y-axis "seconds" 0 --> 20
    bar [7.3, 5.3, 8.5, 11.5, 7.9, 14.8, 8.8, 8.8, 14.9, 15.1]
```

```mermaid
xychart-beta
    title "Median cost per task, US cents (lower is better)"
    x-axis ["1 CLI", "1 MCP", "2 CLI", "2 MCP", "3 CLI", "3 MCP", "4 CLI", "4 MCP", "5 CLI", "5 MCP"]
    y-axis "cents" 0 --> 12
    bar [4.3, 2.2, 5.0, 8.6, 5.4, 8.1, 6.0, 4.6, 7.8, 5.7]
```

Read these numbers with their limits:

- One model, five repetitions, one small timeline. The tasks were chosen by this CLI's author: tasks 2–5 each have a
  dedicated CLI command, some added shortly before the first test.
- The CLI's guide was rewritten after earlier rounds in which the CLI cost more or was slower than the MCP. The table
  is the single round run after that change; tasks, prompts, permissions and checker stayed the same.
- The cost gap is small: the CLI was cheaper in 4 of the 5 repetitions. It was faster and made fewer calls in all 5.
- 24 of the 25 CLI runs opened `SKILL.md`, 2 also `REFERENCE.md`.
- Claude Code loaded the MCP tools on demand, so the agent did not read every tool definition up front.
- Cost is the API list price reported by Claude Code.
- \* Task 5 is not a clean comparison: the CLI setup could only run the CLI, while the MCP setup was also allowed
  `run_script_unsafe` to read the audio. One of its four clips has almost no silence, so only three really test the
  answer.

## Requirements
- macOS with **DaVinci Resolve Studio** (external scripting is Studio-only).
- In Resolve: *Preferences > System > General > External scripting using: **Local***.
- **Python 3.10–3.13** (Resolve's `fusionscript` library does not load on 3.14).
- Effects commands (`effects search`, `item effects ...`) need Resolve **21.1.2 or later**.
- `timeline add-transition` needs **21.1**, `timeline frames` **21.2**, `insert-title --mode native` **21.1.2**.
- `timeline remove-silence` and `item loudness` need **21.1.2**; the `compound` group needs **21.2.2** (not yet run against a live 21.2.2).
- Remote rendering workstations, `item set-start|set-end|decompose|by-id`, `timeline by-id`, `media rename-bin` and the
  options `render add --at-source-resolution|--disable-sizing-blanking|--flat-pass`, `media props --skip-empty`,
  `timeline import --no-set-project-settings` need Resolve **21.2.1 or later** (not yet run against a live 21.2.1).
  Older versions answer `error_code: "unsupported"`; `doctor` and `schema list` show what needs what.

## Install (any Mac)
```bash
python3.11 -m venv ~/.venvs/resolve-cli
~/.venvs/resolve-cli/bin/pip install "git+https://github.com/Fob-io/davinci-resolve-cli.git"
ln -s ~/.venvs/resolve-cli/bin/cli-anything-davinci-resolve ~/.local/bin/   # optional: put it on PATH
```
(with `pipx`: `pipx install --python python3.11 git+https://github.com/Fob-io/davinci-resolve-cli.git`)

## First run
```bash
cli-anything-davinci-resolve doctor        # checks Resolve, scripting bridge, optional tools
cli-anything-davinci-resolve --json status # version, page, project, timeline
cli-anything-davinci-resolve               # REPL
```
`--json` goes **before** the command group (`--json media tree`). Errors exit 1 with `{"error": ...}` in JSON mode.
Optional subtitle features need `stable_whisper` (checked by `doctor`).

## Sharing one Resolve: the turn

### Green Room: many agents, one Resolve
You ask one agent for subtitles and another for a colour pass. Both talk to the same Resolve, which has a single
current timeline: without rules, one of them ends up writing into the other's cut.

The Green Room is the backstage of this CLI:

- **One on stage.** The first agent that writes gets the turn. Everybody can still read.
- **A ticket for the others.** A second writer is refused before anything is touched, takes a number and waits.
  First in, first served, and it is woken when Resolve is free.
- **A screen for you.** `turn watch` shows who has Resolve, for what job, and who is next.

Nothing to set up and no server: it is on by default, a small state file on your Mac. It is a queue between agents
that use this CLI, not a lock on Resolve itself (see [Limits](#limits)).

A real run with two agents, one adding red markers and one blue ones:

```
GREEN ROOM - DaVinci Resolve

🔴 claude demo-agent-A
   marker rossi
   cli_anything_test / Ed
   for 1 s, last command 1 s ago

1. #1 claude demo-agent-B - marker blu (1 s)
```

Resolve has one current project and one current timeline for the whole computer. If one session switches timeline
while another is cutting, the second one cuts in the wrong place. So when several agents, scripts or people use the
CLI, only one of them at a time may change anything: the one that has **the turn**. There is one turn for the whole app.

```bash
cli-anything-davinci-resolve turn take --task "red markers"   # optional: the first write takes it anyway
cli-anything-davinci-resolve marker add 120 --color Red
cli-anything-davinci-resolve turn release                     # as soon as the job is done
```

Another session trying to write gets exit status 1, and nothing is done:

```json
{"error": "Resolve is in use by 'Second cut review' (red markers) for 4 min, last command 20 s ago",
 "error_code": "resolve_busy", "hint": "Join the line with: cli-anything-davinci-resolve turn wait --task '...' (reading commands work meanwhile)"}
```

### What needs the turn
| Kind | Examples | Needs the turn |
|---|---|---|
| Reading | `status`, `timeline items`, `media tree`, `timeline dump` | never |
| Changing what is open or on screen | `timeline set`, `project cd`, `stills album-use`, `storage reveal`, `analysis refresh-luts`, `launch` | yes |
| Changing anything | everything else, every `api call` (reading ones too) | yes |
| Reading or writing, by parameter | `timeline playhead [TC]`, `timeline inout [IN OUT]`, `item props [--set]` | only when writing |
| `--dry-run` | every command that has it | never, except `keys undo\|redo` (their preview opens the Edit page) |

`turn status` shows who has the turn, for what, since when, and who is waiting.

### Tickets and the line
```bash
cli-anything-davinci-resolve turn wait --task "subtitles"   # an agent runs this in the background
# green room: ticket 2, position 2, Resolve is with 'Second cut review'
cli-anything-davinci-resolve turn watch                     # for a person: live view, Ctrl-C to close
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

- **Ticket:** `turn wait` takes it and prints it (on stderr) with the position. First in, first served. Numbers start
  again from 1 when the line is empty. Running `turn wait` again keeps the place; `--task` changes the job shown.
- **Task:** what you wrote in `turn wait --task` becomes the task of the turn when you get it.
- **Stay there:** the ticket lives as long as `turn wait` is running (or until you are served). Giving up
  (`--timeout`, Ctrl-C, SIGTERM) leaves the line. A wait killed with SIGKILL cannot clean up: its ticket is skipped
  after the 60 seconds it is offered the turn. There is no booking without waiting: a free turn kept for somebody who is
  not listening would only stall the others.
- **Leave:** `turn release` while in line answers `"left_line": true`, and the waiting `turn wait` ends with
  `wait_cancelled`. The same happens if the line is lost (damaged state file, computer asleep): run `turn wait` again.
- **The view:** `turn watch [--every S] [--once]` shows holder, task, project and timeline, and the line. It only
  looks: it takes nothing and renews nothing, and works with Resolve closed. In the Claude desktop app, run it in the
  Terminal panel. With `--json` it prints what `turn status` prints.

### The rules
- **Take:** the first command that needs it takes it. `turn take --task "..."` does it earlier and says what for.
- **Keep:** every command of the holder renews it. While a command that needs the turn runs, it never expires, however
  long it takes. Two commands of the same session run one at a time.
- **Lose:** after 10 minutes without commands, or at once if the session's process is gone (`CLAUDE_PID`, or the
  terminal). With nobody waiting, the next command of the same session simply takes it again.
- **Wait:** `turn wait [--task "..."] [--timeout S]` blocks until it is your turn (an agent runs it in the background
  and is woken when it ends). It does not take the turn: you have 60 seconds to run a command, then the next in line
  gets it. Waiting sessions go first, in order of arrival. The holder sees `"waiting": [...]` in its results (on
  stderr when the result is a list).
- **Renders:** `render start` returns at once and holds nothing. Follow it with `render wait JOB_ID`, which keeps the
  turn while the render runs.
- **Force:** `turn release --force --yes`, only when the user asks. It does not interrupt a command already running:
  the next one starts after it ends.
- **Block the others:** `turn take --task "user at work" --for 60` keeps it for 60 minutes without commands. It blocks
  the *other* sessions: the one that ran it can still write.

### `moved_under_you`: somebody switched things
Nobody can stop a person with a mouse, but the CLI can notice. It remembers, per session, the project and timeline
left open by its last command that needed the turn (by unique id, so a rename does not count). If they differ before
the next such command, nothing is done:

| What you want | Command |
|---|---|
| Go back to your timeline | `timeline set NAME` (works only if the project is still yours) |
| Go back to your project | `project open NAME`, then `timeline set NAME` |
| Accept what is open now | `turn take` |

Reading commands never update what is remembered, and neither does a failed command (unless nothing was remembered
yet), so whatever it left switched is caught by the next write. The memory lasts 24 hours and survives expiry,
`release` and other sessions' turns. A session with nothing remembered writes into whatever is open: **after getting
the turn, open your project and timeline first.**

### Scripts that use Resolve's API directly
```bash
cli-anything-davinci-resolve turn run --task "color match" -- python3 match.py
```
holds the turn and the command lock while the script runs, and exits with its status. CLI commands started by the
script are recognised (through `RESOLVE_CLI_TURN_TOKEN`, which the script must pass on) and do not wait for their
parent; several of them still run one at a time. Those nested commands skip the `moved_under_you` check, since the
script may switch timelines itself: the check is made once, when `turn run` starts.

### Who is who
| Caller | Identity | Title shown |
|---|---|---|
| Claude Code | `CLAUDE_CODE_HOST_SESSION_ID` (survives `/clear`), else `CLAUDE_PID` | the session's name |
| Codex | `CODEX_THREAD_ID` | `codex` and a short id |
| A terminal | terminal session id | `terminal` and a short id |

Subagents inherit the environment, so they count as their session. A tool that sets none of these and starts every
command in a new process session is not protected between commands.

### Limits
- It governs only what goes through this CLI and scripts started with `turn run`. The mouse, Resolve's MCP servers and
  other scripts are not blocked. `moved_under_you` notices a switched project or timeline, not an edit made by someone
  else in the same timeline.
- State is in `~/.cli-anything-davinci-resolve` (`command.lock`, `turn.json`, `turn.lock`). `RESOLVE_CLI_STATE_DIR` moves
  it: all sessions must use the same folder. If `turn.json` is damaged the turn counts as free, with a warning.
- `RESOLVE_CLI_TURN=off` turns it off. It is also off where `flock` does not exist (Windows). With a single session you
  will not notice it.

## Development
```bash
git clone https://github.com/Fob-io/davinci-resolve-cli.git && cd davinci-resolve-cli
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_core.py cli_anything/davinci_resolve/tests/test_turn.py -v    # no Resolve needed
```
E2E tests need a running Resolve with nobody using it. They EMPTY and reuse one project, `cli_anything_test` in the root folder or the one named by `RESOLVE_CLI_TEST_PROJECT` ("Folder/Name"), then reopen the project that was open.
Run them only with Resolve idle, holding the turn so that no other session steps in:
`CLI_ANYTHING_FORCE_INSTALLED=1 .venv/bin/cli-anything-davinci-resolve turn run --task e2e -- .venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_full_e2e.py -v -s`.

## License
MIT, see [LICENSE](LICENSE).
