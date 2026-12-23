# cli-anything-davinci-resolve

**Let your AI agent do the boring part of the edit in DaVinci Resolve.** Opening a gap for one more shot, copying
a mix onto a new cut, adding the same crossfade to every cut, finding clipped heads and tails: in the UI that is
hundreds of clicks, and Resolve's scripting API is low-level, has no undo, and often reports success when nothing
happened. This CLI turns those chores into single commands with `--json` output that check the result, refuse unsafe
moves, and ask for `--yes` before destructive ones. What the API cannot do at all (undo/redo, AI Auto Mix) is driven
by keystrokes on macOS.

It is an agent-native CLI for **DaVinci Resolve Studio**, built on the Python scripting API with the
[CLI-Anything](https://github.com/HKUDS/CLI-Anything) harness layout (`cli_anything.davinci_resolve`). Resolve holds
all state; the CLI is a thin, stateless layer. The whole scripting API (~500 methods) stays reachable through
`api search|describe|call`. See [`SKILL.md`](cli_anything/davinci_resolve/skills/SKILL.md) for the full command
reference (agent-readable).

## Contents

- [Why a CLI, and not only an MCP server?](#why-a-cli-and-not-only-an-mcp-server)
- [This CLI vs the official DaVinci Resolve MCP](#this-cli-vs-the-official-davinci-resolve-mcp)
  - [How much the agent has to read](#how-much-the-agent-has-to-read)
  - [Task benchmark](#task-benchmark)
- [Requirements](#requirements)
- [Install](#install-any-mac)
- [First run](#first-run)
- [Command reference](cli_anything/davinci_resolve/skills/SKILL.md)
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
    x-axis ["CLI --help path", "CLI SKILL.md", "MCP tool definitions", "MCP full API stub"]
    y-axis "k chars" 0 --> 180
    bar [5.4, 24.4, 24.5, 174]
```

- The three `--help` pages down to one command (`--help`, `timeline --help`, `timeline add-transitions --help`) are
  about 5,400 characters.
- The CLI's full reference, `SKILL.md`, is about as large as the MCP's 19 tool definitions: the CLI is **not**
  automatically lighter.
- The MCP does not need the full stub for every job: one `search_scripting_api` call can return under 1,000 characters.

### Task benchmark

Both passed every run (15/15 each). The official MCP was cheaper overall and read fewer tokens (input and cache, all
runs: 0.66M vs 1.04M). The CLI was faster and wrote less on most editing tasks.

30 headless Claude Code runs: 5 tasks × 3 repetitions × 2 setups, Sonnet 5.6 at medium effort, on a short test
timeline. A script compared the timeline (or the answer) with the expected result. Medians of 3 runs, totals in the last row:

| Task | Cost (USD) CLI / MCP | Time (s) CLI / MCP | Tool calls CLI / MCP | Output tokens CLI / MCP |
|---|---|---|---|---|
| 1. List the clips on V1 | 0.057 / **0.022** | 7.2 / **5.2** | 3 / **2** | 653 / **490** |
| 2. Crossfade on every cut | 0.076 / **0.061** | **8.5** / 12.0 | **4** / 5 | **699** / 1364 |
| 3. Open a gap, move everything after it | **0.068** / 0.084 | **8.0** / 15.1 | **3** / 7 | **698** / 1903 |
| 4. Duplicate keeping only V1 and A1 | 0.073 / **0.047** | **7.2** / 8.8 | **3** / 4 | **565** / 985 |
| 5. Silence at head and tail of each clip * | 0.096 / **0.058** | 16.1 / **14.9** | 6 / **4** | **1842** / 1943 |
| All 15 runs, total | 1.12 / **0.86** | **150** / 172 | **59** / 69 | **14,277** / 20,617 |

```mermaid
xychart-beta
    title "Median time per task, seconds (lower is better)"
    x-axis ["1 CLI", "1 MCP", "2 CLI", "2 MCP", "3 CLI", "3 MCP", "4 CLI", "4 MCP", "5 CLI", "5 MCP"]
    y-axis "seconds" 0 --> 20
    bar [7.2, 5.2, 8.5, 12.0, 8.0, 15.1, 7.2, 8.8, 16.1, 14.9]
```

```mermaid
xychart-beta
    title "Median cost per task, US cents (lower is better)"
    x-axis ["1 CLI", "1 MCP", "2 CLI", "2 MCP", "3 CLI", "3 MCP", "4 CLI", "4 MCP", "5 CLI", "5 MCP"]
    y-axis "cents" 0 --> 12
    bar [5.7, 2.2, 7.6, 6.1, 6.8, 8.4, 7.3, 4.7, 9.6, 5.8]
```

Read these numbers with their limits:

- One model, three repetitions, one small timeline. The tasks were chosen by this CLI's author: tasks 2–5 each have a
  dedicated CLI command, some added shortly before the test.
- The CLI setup pointed the agent to `SKILL.md`, and all 15 CLI runs opened it (13 read it whole). That may explain part of
  the extra input, but it was not tested. The benchmark does not measure the `--help`-only path.
- Claude Code loaded the MCP tools on demand, so the agent did not read every tool definition up front.
- Cost is the API list price reported by Claude Code.
- \* Task 5 is not a clean comparison: the CLI setup could only run the CLI (its attempts to run other programs were
  denied), while the MCP setup was also allowed `run_script_unsafe` to read the audio. One of its four clips has almost
  no silence, so only three really test the answer.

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

## Development
```bash
git clone https://github.com/Fob-io/davinci-resolve-cli.git && cd davinci-resolve-cli
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest cli_anything/davinci_resolve/tests/test_core.py -v    # no Resolve needed
```
E2E tests need a running Resolve with nobody using it. They EMPTY and reuse one project, `cli_anything_test` in the root folder or the one named by `RESOLVE_CLI_TEST_PROJECT` ("Folder/Name"), then reopen the project that was open.
Run it only with Resolve idle: `CLI_ANYTHING_FORCE_INSTALLED=1 .venv/bin/python -m pytest cli_anything/davinci_resolve/tests -v -s`.

## License
MIT, see [LICENSE](LICENSE).
