---
type: concept
title: A role's runtime
description: The runtime a role's agents run on, claude or kiro, set by the project, your machine or a run's --runtime, and checked against what the runtime can do.
covers:
  - src/orbit/agent/domain/runtimes.py
  - src/orbit/agent/domain/role_runtimes.py
  - src/orbit/agent/external/runtimes.py
  - src/orbit/cli/runtimes.py
---

# A role's runtime

A role's `runtime` is the runtime its agents run on. This version of orbit knows two: `claude`
(Claude Code, the `claude` CLI), which every role runs on unless it says otherwise, and `kiro`
(Kiro, the `kiro-cli` CLI; see [Running agents on Kiro](../runtimes/kiro.md));
any other value is refused, naming the role: `roles.coder.runtime = "nope": this version of orbit
knows the runtimes claude, kiro.`. Your `config.toml` can set it for every role or for one (see
[Your machine's model, effort and runtime](user-layer.md)), and `--runtime NAME` on `orbit-tui chat`
or `orbit serve` sets it for a run.

## A run's runtime

A run's `--runtime NAME`, on `orbit-tui chat` or `orbit serve`, is the runtime of every role that
doesn't name its own, in the project's `.orbit/config.toml` or in a `[roles.<name>]` of yours: it
wins over orbit's `claude` and your `[roles]` `runtime`, but a role's own runtime wins over it, so
a project that puts one role on a runtime keeps it there. A name this version of orbit doesn't
know stops it with status 2, naming those it does (`--runtime nope: this version of orbit knows
the runtimes claude, kiro.`). `orbit-tui chat` joining an `orbit serve` refuses it, as the server's
runs take their runtime from `orbit serve`'s.

## Finding the runtimes

Orbit starts agents only on the runtimes its enabled roles run on, once it finds each one's
executable on your `PATH`; one that's missing stops `orbit-tui chat` with status 2 before anything
runs, naming the roles, the runtime and what to install (`Roles planner, coder, reviewer use the
runtime claude, but claude isn't on PATH. Install Claude Code, or set those roles' runtime to one
you have.`), and makes a workspace `orbit serve` can't open. The Catalog lists each role's
`runtime`, and telemetry's `orbit.runtime` is it.

Each runtime's launcher describes it once, beside what it can do: the name the notes give it
(`Claude`, `Kiro`), the executable it needs, what to do to install it, and the oldest version of
that executable orbit accepts, if any (Kiro's `kiro-cli` 2.32.0; Claude Code's is never checked).
`orbit.agent.external.runtimes` names each runtime's launcher class once, in `RUNNERS` (Claude,
then Kiro), and derives from it each runtime's description (`describe_runtimes`), what it can do
(`list_runtime_capabilities`) and how it tells a full model id (`list_full_model_ids`). Adding a
runtime takes two entries: its name in the domain's `RUNTIME_NAMES`
(`orbit.agent.domain.runtimes`), which config and role validation read, so a runtime missing there
is refused as unknown, and its launcher in `RUNNERS`, in the same order; a test keeps the two in
step. Start-up, the launchers' own commands, the hint a launcher adds when its executable can't be
started (`Is the Kiro CLI (kiro-cli) installed and on PATH?`, built by
`describe_missing_executable`) and the pause and outage notes all read the description from
the launcher, so changing a runtime's executable or minimum version is one edit in its
launcher's module. Every launcher class builds its launcher with the same classmethod,
`build(wiring)`, given a `RunnerWiring` (in `orbit.agent.external.cli_turns`): the spawner
through which every agent process starts (required, with no default), the agents' telemetry
collector's endpoint and protocol, and the clock start-up recovery reads, each runtime taking
what it needs. Claude Code's wires its agents to the collector; Kiro's ignores it and
sweeps leftover agent configs before any agent starts. The CLI's `build_launcher` is
`RUNNERS[name].build(...)`, knowing no runtime by name, so adding a runtime doesn't touch it.

## What a runtime can do

Each runtime says what it can do: carry a conversation on (resume), report what its agents' turns
cost (usage), give its agents web access, and which workspace levels and levels of `effort` it
takes; Claude Code and Kiro can do all of it, at every level. Each runtime also takes its own
models (see [Models and their aliases](models.md)).

An enabled role asking for more than its runtime can do is refused as the configuration loads,
before anything runs, naming the role, the runtime, what it asks for and what the runtime takes.
For a runtime `lite` that took only the workspace level `read`, no effort and couldn't resume,
that's a workspace level its `tools.workspace` asks for that it doesn't take (`roles.coder asks
for workspace_level "shell", but its runtime lite accepts only workspace_level "read".`), web
access, for a runtime without it (`roles.reviewer asks for web = true, but its runtime lite doesn't
support web access.`), an `effort` it doesn't take, the role's own or the one your `config.toml`
sets for every role (`roles.reviewer asks for effort "max", but its runtime lite accepts no effort
setting.`, or, for a runtime taking some, listing those), and `conversation = true`
(`roles.planner asks for conversation = true, but its runtime lite doesn't support resume.`).

A runtime that doesn't report usage is fine: its agents' turns report none, and the task list
shows `usage unknown` on their tasks' rows rather than what they spent. A runtime's usage limit or
API outage pauses only its own tasks, and the work lane, which keeps its order (see
[Pauses](../tasks/pauses.md)).

## Conversations and runtimes

A session saves each conversational role's conversation with the runtime it ran on, as only that
runtime can carry it on: once the role runs on another runtime, the session still opens, but
messages to the role are refused until you reset its conversation (see
[Resetting the planner](../planning/resetting.md)).

The [runtime port plan](../plans/00031-feature-runtime-port.md) records the requirements.
