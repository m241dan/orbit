# orbit

Orbit command-line tool.

## Install

Requires [uv](https://docs.astral.sh/uv/) and the [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) (`claude`) on your `PATH`. Orbit runs on Python 3.14, which uv fetches if it isn't installed. Roles you put on Kiro need the Kiro CLI (`kiro-cli`) instead (see [Running agents on Kiro](docs/runtimes/kiro.md)).

Install orbit once, from a clone or straight from git, and use it on any project:

```sh
uv tool install /path/to/orbit        # or: uv tool install git+<repository-url>
cd ~/code/project && orbit chat       # work on the project you're in
orbit chat -C ~/code/other            # or point it at another one
```

`-C`/`--workspace` names the project (the current directory by default). Inside a git repository,
orbit works from its top level, so a subdirectory picks the whole repository; the conversation
notes the workspace at startup. Each project brings its own verification steps, worktree setup,
roles and limits in its `.orbit/config.toml` (see [Verification steps](docs/verification/steps.md) and
[`.orbit/config.toml`](docs/configuration/project-config.md)); without one, nothing is verified and
no setup runs. `orbit init` starts one with every setting commented out at its default (see
[The reference config](docs/configuration/reference-config.md)), and
`orbit config show` prints every setting in effect and where it came from (see
[Seeing the configuration in effect](docs/configuration/config-show.md)).

To develop orbit itself, work in a clone and run it with `uv run`:

```sh
uv sync
uv run pre-commit install
```

## Quick start

```sh
cd ~/code/project && orbit chat
```

Orbit opens on the project you're in, with the planner. Press `i` to type in the prompt, tell the
planner what you want built and press `enter`: it asks what it needs to know, then proposes small
tasks as drafts in the task list (see [The planner](docs/planning/planner.md)). Read them, edit
them or accept them (`h`/`j`/`k`/`l` select the task list, `enter` activates it and `a` accepts a draft),
then press `ctrl+r` to let the tasks run: each is done by a coder agent in a worktree of its own,
checked by the project's verification steps, and landed on your branch once it passes (see
[Tasks](docs/tasks/index.md)). `ctrl+s` stops the run, and `ctrl+c` quits; every key is in
[Keys](docs/tui/keys.md), and every command in [The command line](docs/tui/commands.md).

To write or update the project's interactive HTML overview, `docs/overview.html`, without the TUI:

```sh
cd ~/code/project && orbit overview
```

It hands the work to the `orbit serve` running for the project, or else runs orbit itself in a new
session named `overview`, prints a line per step (`Writing the overview…`, `Verifying…`,
`Landing…`) and where the page landed, and exits with 0 once it landed (or was written in place
outside git), 1 if it failed or couldn't land, and 130 on Ctrl+C, which stops the writer, its work
kept. With `--no-commit` it runs orbit itself without a worktree, leaving the page uncommitted in
the working tree, and refuses to hand off.

In a project without a docs bundle (no `docs/index.md`), running on its own, it first has the
planner bootstrap one beside the existing docs and lands its tasks (`Planning the docs bundle…`,
`Running <n> bundle tasks…`, a `Done:` line per task), then writes the overview from it.
`--convert-docs` converts the existing docs into the bundle instead, and `--no-bundle` skips the
bootstrap, writing the overview from the code. Without a bundle it refuses to hand off to a
running `orbit serve`, exiting with 1, unless given `--no-bundle` (see [orbit
overview](docs/tasks/overview-command.md)).

## Documentation

[The docs bundle](docs/index.md) describes how orbit works, area by area:

- [Workspaces](docs/workspaces/index.md): the projects orbit works on, picking, adding and
  removing them, and which orbit owns a repository.
- [Sessions](docs/sessions/index.md): the work in progress orbit keeps, picking and switching
  sessions, and the usage panel.
- [Tasks](docs/tasks/index.md): the task list and its editor, how agents run tasks, pauses, taking
  turns, and where tasks run and how their work lands.
- [Verification](docs/verification/index.md): the verification steps, fixes, the startup check,
  check sets and merge holds, and setting up verification.
- [Planning](docs/planning/index.md): the planner, how deep it asks, its drafts and plan records,
  consultants and reports.
- [Reviews](docs/reviews/index.md): lens reviews, the merge pass, findings and where their fixes
  go, batches and super reviews.
- [Configuration](docs/configuration/index.md): roles and their fields, `.orbit/config.toml`, your
  own `config.toml` and personal roles, the reference config and `orbit init`, and
  `orbit config show`.
- [Triggers](docs/triggers/index.md): the events that start agents and check runs, the built-in
  triggers, their fields, guards and variables, and schedules.
- [Skills](docs/skills/index.md): what a skill is, orbit's and the project's, mapping paths to
  skills, and how agents get and read them.
- [Runtimes](docs/runtimes/index.md): how agents reach orbit, running them on Claude Code or Kiro,
  what a role's agents may use, its workspace level and web access, and the MCP servers orbit
  proxies to them.
- [Serving](docs/serving/index.md): running the control plane with `orbit serve`, TLS and
  certificates, connecting to it from other machines, and hosting it in a container.
- [Storage](docs/storage/index.md): where orbit keeps things, the SQLite store, backing it up and
  forgetting a workspace, and storage failures.
- [The TUI](docs/tui/index.md): the conversation window, the task list, the prompt, the sidebar,
  the keys and the command line.
- [The orbit protocol](docs/protocol/index.md): how a frontend talks to orbit's backend: envelopes,
  the handshake, every command and event, the wire format, the transport and the codes.
- [Telemetry](docs/telemetry/index.md): turning it on, the exporters, the spans orbit records and
  how traces connect, its metrics and gauges, and agents' own telemetry.
- [Development](docs/development/index.md): developing orbit itself, its code types and
  architecture, and profiling it.
- [Plans](docs/plans/index.md): the requirements records, newest first.
