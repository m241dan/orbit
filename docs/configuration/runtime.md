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
[Your machine's model, effort and runtime](user-layer.md)), and `--runtime NAME` on `orbit serve`
sets it for a run.

## A run's runtime

A run's `--runtime NAME`, on `orbit serve`, is the runtime of every role that
doesn't name its own, in the project's `.orbit/config.toml` or in a `[roles.<name>]` of yours: it
wins over orbit's `claude` and your `[roles]` `runtime`, but a role's own runtime wins over it, so
a project that puts one role on a runtime keeps it there. A name this version of orbit doesn't
know stops it with status 2, naming those it does (`--runtime nope: this version of orbit knows
the runtimes claude, kiro.`). A frontend joining an `orbit serve` sets none, as the server's
runs take their runtime from `orbit serve`'s.

## Finding the runtimes

Orbit builds a launcher only for the runtimes its enabled roles run on. A runtime's executable
runs in the habitat's container of each turn, where the agent slice puts it on `PATH` from
`[habitats] tools_image` (see [Habitat settings](../habitats/settings.md)); orbit's own machine
needs neither `claude` nor `kiro-cli`, and a workspace opens without them. An executable the
container lacks fails the turn that starts it. The Catalog lists each role's `runtime`, and
telemetry's `orbit.runtime` is it.

Each runtime's launcher describes it once, beside what it can do: the name the notes give it
(`Claude`, `Kiro`) and the executable its turns run (`claude`, `kiro-cli`).
`orbit.agent.external.runtimes` names each runtime's launcher class once, in `RUNNERS` (Claude,
then Kiro), and derives from it each runtime's description (`describe_runtimes`), what it can do
(`list_runtime_capabilities`) and how it tells a full model id (`list_full_model_ids`). Adding a
runtime takes two entries: its name in the domain's `RUNTIME_NAMES`
(`orbit.agent.domain.runtimes`), which config and role validation read, so a runtime missing there
is refused as unknown, and its launcher in `RUNNERS`, in the same order; a test keeps the two in
step. The launchers' own commands, the hint a launcher adds when its spawner finds no such
program (`Is the Kiro CLI (kiro-cli) in the habitat's tools image ([habitats] tools_image)?`,
built by `describe_missing_executable` on `word_missing_program`, which names the executable
beside the program only when the two differ, as the Kiro forwarder's plain `Is busybox in …`
does) and the pause and outage notes all read the description
from the launcher, so changing a runtime's executable is one edit in its launcher's module. Every launcher class builds its launcher with the same classmethod,
`build(wiring)`, given a `RunnerWiring` (in `orbit.agent.external.cli_turns`): the spawner
through which every agent process starts (required, with no default), orbit's own telemetry
port (required, with no default), the agents' telemetry collector's endpoint and protocol, and
the clock start-up recovery reads, each runtime taking what it needs. Claude Code's wires its
agents to the collector; Kiro's ignores it, records a message it can't read on the telemetry
port (see [Kiro's ACP updates](../runtimes/kiro-acp-updates.md)), and sweeps leftover agent
configs before any agent starts. The CLI's `build_launcher` is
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
