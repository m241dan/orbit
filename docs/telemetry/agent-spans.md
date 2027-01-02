---
type: concept
title: Agent spans
description: The orbit.agent.process span of each agent process, and its orbit.agent.turn, orbit.tool.call, orbit.agent.request, orbit.mcp.call, orbit.verify.step and orbit.pod_command children.
covers:
  - src/orbit/agent/application/agent_trace.py
  - src/orbit/agent/application/container_cpu.py
  - src/orbit/agent/application/tool_proxy.py
  - src/orbit/agent/domain/shell_commands.py
  - src/orbit/agent/application/scenario_tools.py
---

# Agent spans

## `orbit.agent.process`

One span for each agent process orbit runs, from its start until it exits: a task's agent, a
child of the task's `orbit.task.run`; the planner's, one for each turn's process, a child of the
`orbit.planner.turn`; and a reviewer's, a child of the `orbit.review`. A planner turn whose saved
conversation couldn't be resumed runs a second process, and has a span for each.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.agent.id` | string | The agent's id, such as `agent-3`; the planner's is the same for each of its turns. |
| `orbit.role` | string | The agent's role, such as `coder`, `planner` or `reviewer`. |
| `orbit.runtime` | string | The runtime the agent's role runs on, such as `claude`. |
| `orbit.agent.skills` | string[] | The skills its instructions delivered, by name, in their order: its role's, then its task's, then the project's `[[skills]]` entries'; empty for none. |
| `orbit.agent.exit_reason` | string | How the process ended: `finished`, `crashed` (it failed, or a turn ended in error) or `killed` (orbit stopped it, as when the user stops the task or cancels the turn). |
| `orbit.agent.turns` | int | How many turns the process started. |
| `orbit.agent.tool_names` | string[] | The tools the agent called, by name as the CLI reports them (`Bash`, `Edit`, `mcp__orbit__get_task`, …), sorted. |
| `orbit.agent.tool_counts` | int[] | How many times it called each of those tools, in the same order. |
| `orbit.agent.tool_calls_total` | int | How many tool calls it made in all. |
| `orbit.agent.skill_files` | string[] | The skills' files it read with `read_skill`, each as `<skill>/<file>` (such as `code-style/testing.md`), sorted, once each however often it read them; a refused read isn't one. Empty for none. |

A process that fails, rather than ending a turn in error, has the span's error status with the
failure's message, and an `exception` event.

## `orbit.agent.turn`

One span for each turn an agent's process reports, a child of its `orbit.agent.process` span,
from the turn's `TurnStarted` until its `TurnFinished` is published; a process's turns are
siblings, in order. It's current while the turn's events, its `TurnStarted` and `TurnFinished`
included, are published, so their envelopes and `orbit.event` records point at it; events outside
any turn are published with the process span current. The turn spans are built from orbit's
events, on every runtime. A planner turn whose saved conversation couldn't be resumed has a turn
span in each of its two processes: the first's ends `unfinished`, and the fresh process's opens on
its own `TurnStarted`, which isn't published again, and carries the turn's reason and usage.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.turn.id` | string | The turn's id, as its events carry it. |
| `orbit.agent.id` | string | The agent's id, as on its process span. |
| `orbit.role` | string | The agent's role. |
| `orbit.runtime` | string | The runtime the agent's role runs on. |
| `orbit.turn.reason` | string | How the turn ended: its `TurnFinished`'s reason (`completed`, `cancelled`, `max_steps` or `error`), or `unfinished` when the process ended, or started another turn, before the turn's `TurnFinished`. |
| `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_creation.input_tokens`, `gen_ai.usage.cache_read.input_tokens`, `orbit.cost.usd`, `orbit.cost.credits` | int, float | What the turn cost, as its `TurnFinished`'s usage says, recorded as an `orbit.task` span records its usage (see [Task spans](task-spans.md)); absent when the event has no usage, or the turn is `unfinished`. |
| `orbit.turn.usage_incomplete` | boolean | `true` when the turn's runtime finished it with only the usage reported before it crashed, sent output orbit couldn't read or was stopped, so its cost is a floor (a Claude turn without its result, a Kiro turn without its prompt's result; the launch's `note_incomplete_usage`, which the desk's `give_launch` binds to the process's `note_incomplete_usage`); absent for a turn that finished normally. |
| `orbit.turn.cpu_seconds` | double | The CPU time, in seconds, the turn's container used from its `TurnStarted` to its `TurnFinished`, as the runner reads the container cgroup's `cpu.stat` `usage_usec` at each (see [The runner](../habitats/runner.md#a-containers-cpu-use)); for a turn left open as its process's events end, however they end, until then. Commands the turn runs in Forge pods through `run_command` run outside its container and aren't counted. Absent when it couldn't be read, with an `orbit.cpu.unread` event instead. |

A turn ending in `error` has the span's error status. A turn left open as its process ends is
ended, `unfinished`, before the process span.

The CPU time is read by `measure_turn_cpu` (in `orbit.agent.application.container_cpu`), which
the task's run and a conversation wrap around their agent's events through the desk's
`measure_turn_cpu`: it asks the runtime (`HabitatRuntime.read_cpu_use`) as a `TurnStarted`
comes and as its `TurnFinished` does, before passing either on, so the turn's span is still open,
and tells the process's `note_turn_cpu`. When either reading fails, as with the container gone, a
cgroup without the cpu controller or a runner a version older, or the end reads below the start,
the attribute is left off and the span gets an `orbit.cpu.unread` event whose `error` says why; a
start that failed isn't read again at the end. A failed read never fails or stops the turn; each
turn costs two runner requests.

## `orbit.tool.call`

One span for each tool call an agent's process reports, on every runtime, built from orbit's
events: from the call's `ToolCallStarted` until its `ToolCallFinished`, the one with the same call
id, is published. It's a child of the `orbit.agent.turn` span of the turn the call names, while
that turn is open, and of the `orbit.agent.process` span otherwise. It's current while the call's
`ToolCallStarted` and `ToolCallFinished` are published, so their envelopes and `orbit.event`
records point at it; calls in flight at once each have their own span. A `ToolCallFinished` with
no open call of its id makes no span. Neither the call's arguments nor its output are recorded,
but for a shell call's program: a call to a shell tool, Claude's `Bash` or `PowerShell` or Kiro's
`Run Command` (Kiro's V3 ACP updates name it by its title, with no `_meta.kiro.toolName`, as
the recorded [Kiro fixture](../development/kiro-fixtures.md) `shell.jsonl` shows), whose `command` argument is a string
carries `orbit.tool.program`, the program its command runs first. That's the command's first
word, split as a POSIX shell would but keeping backslashes, after any leading `NAME=value`
assignments, without its directory: `FOO=1 uv run pytest` gives `uv`, `/usr/bin/git status`
`git`, `cd src && pytest` `cd` and `C:\tools\rg.exe x` `rg.exe`. Only a word shaped like a
program's name is kept: letters, digits, `.`, `_`, `+` and `-`, starting with a letter or digit,
at most 64 characters, along a path free of whitespace and shell syntax, so a command that's
empty, only assignments, unbalanced in its quotes before the program, or that starts with
something else, such as `$env:KEY="v"; x` or a quoted script, has none. Only the words up to the
program are read, so a long heredoc costs no more than its first words, and `echo "unterminated`
gives `echo`. It's never a metric label.

It differs from `orbit.agent.request`: `orbit.tool.call` is the agent's side of every tool call it
makes, `Bash`, `Edit` or one of orbit's own alike, as the agent reports it; `orbit.agent.request`
is orbit's side of a call to one of orbit's own tools, as orbit's MCP server handles it. A call to
one of orbit's tools has both, in their separate places.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `gen_ai.operation.name` | string | Always `execute_tool`. |
| `gen_ai.tool.name` | string | The tool called, by name as the agent's CLI reports it, such as `Bash` or `mcp__orbit__get_task`. |
| `gen_ai.tool.call.id` | string | The call's id, as its events carry it. |
| `orbit.agent.id` | string | The agent's id, as on its process span. |
| `orbit.role` | string | The agent's role. |
| `orbit.runtime` | string | The runtime the agent's role runs on. |
| `orbit.tool.outcome` | string | How the call came out: `ok`, `error` (its `ToolCallFinished` says it failed) or `unfinished` (its turn or process ended before its `ToolCallFinished`, or another `ToolCallStarted` with the same id arrived first, which ends the earlier call and opens a new one). |
| `error.type` | string | `tool_error` for an `error` call; absent otherwise. |
| `orbit.tool.program` | string | For a shell call, the program its command runs first, such as `git`; absent for any other tool, a call without a string `command`, or a command with no program found. |

An `error` call has the span's error status. A call left open as its turn or process ends is
ended, `unfinished`, before the turn's or process's span.

## `orbit.agent.request`

One span for each call an agent makes to one of orbit's tools (`get_task`, `complete_task`,
`run_check`, `report_progress`, `propose_task` and so on), from when orbit receives it until it
replies; its duration is the span's own. It's a child of the calling agent's
`orbit.agent.process` span, though orbit's MCP server handles the call apart from the agent's
work, and current while the call is handled, so the events it publishes carry its trace context.
A call arriving once the agent's process has ended is a child of the span current, if any. A call
with a token orbit doesn't know has no span. Neither the call's arguments nor its reply are
recorded.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.agent.tool` | string | The tool called, such as `complete_task`. |
| `orbit.agent.request.error` | boolean | Whether orbit's reply was an error, such as a refusal or the reply to a call orbit stopped handling; a check that ran and failed isn't one. |
| `orbit.skill.name` | string | For a `read_skill` call, the skill asked for, refused or not; absent for any other call. |
| `orbit.skill.file` | string | For a `read_skill` call, the file of it asked for, refused or not; absent for any other call. |
| `orbit.scenario.outcome` | string | For a call to a scenario tool (`propose_scenario`, `save_scenario`, `list_scenarios`, `read_scenario`, `judge_scenario`), what came of it: `proposed`, `saved`, `listed`, `read`, `judged`, `stale` (`judge_scenario` on a scenario no longer approved and failing, or with a fix going, acting on nothing), `refused` (`judge_scenario`'s words repeating the scenario's files or output, or an arbiter naming a scenario its task doesn't judge, included), `unknown` (no such scenario in the session), `unread` (git couldn't read the files, or the store couldn't read the scenario) or `unsaved` (the store failed); absent for any other call. A scenario's sentence, files and command are never recorded. |
| `orbit.scenario.id` | integer | For a call to a scenario tool that names a scenario, its id, such as 1 for `S1`; absent otherwise. |

A `complete_task` call's span lasts until its claim is verified, as the agent waits that long
for the reply.

## `orbit.mcp.call`

One span for each call an agent makes to a proxied tool, one of an external MCP server's (see
[Proxied tools](../runtimes/proxied-tools.md)), from when orbit takes it on until it's answered: connecting to
the server, if that's needed, and the call itself. It's a child of the call's
`orbit.agent.request` span, and linked to the calling agent's `orbit.agent.process` span (or the
span current, once its process has ended). A call to a server the agent's role doesn't allow is
refused without one. Neither the call's arguments nor its result are recorded.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.mcp.server` | string | The server, by its name in `[mcp.<name>]`, such as `github`. |
| `orbit.mcp.tool` | string | The tool, by orbit's name for it, such as `github__get_issue`. |
| `orbit.mcp.outcome` | string | How the call came out: `ok`, `tool_error` (the tool answered with an error), `failed` (the server failed to start, crashed, didn't answer in time or dropped the connection), `refused` (the role doesn't allow the tool), `declined` (held for approval, the user declined it or it expired) or `stopped` (the agent's run ended, or orbit closed, before it was answered). |
| `orbit.mcp.approval` | string | For a call held for the user's approval (see [Approving calls](../runtimes/approving-calls.md)), how it was settled: `allowed`, `declined`, `expired` (no frontend was connected for an hour) or `withdrawn` (the agent's run ended while it was held); absent for a call that wasn't held. |
| `orbit.mcp.approval_wait_ms` | int | For a call held for approval, how long it was held, in milliseconds; absent for a call that wasn't held. |

A `failed` or `refused` call has the span's error status with the reason; a `tool_error` call
doesn't, as its message is the tool's result.

A refused call to a proxied tool, with a span or without, is recorded as an `orbit.mcp.refused`
event on the calling agent's `orbit.agent.process` span, with `orbit.mcp.tool`, orbit's name for
the tool.

## `orbit.verify.step`

One span for each verification step run for an agent's call, a child of that call's
`orbit.agent.request` span: each step verifying a `complete_task` claim, the step a
`run_check` naming one runs, and for a `run_check` with no step one span per step its pass runs,
in order, up to and including the first that doesn't pass. Its duration is the step's own. The steps verifying a task are still events of
its `orbit.task` span too, and a named set's of its run's `orbit.check_set` span (see
[Check spans](check-spans.md)); other steps run with no call to answer, as for an agent that
exited without claiming its task done, have no span, nor does a step reused from the agent's own
pass, which doesn't run.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.verify.step.name` | string | The step's name, such as `Unit tests`. |
| `orbit.verify.step.result` | string | How it came out: `passed`, `failed` or `killed`; absent when it was cut short. |
| `orbit.verify.step.cpu_seconds` | double | The CPU time, in seconds, the step's container used from the step's start until it ended, killed or cut short included, as the runner reads the container cgroup's `cpu.stat` `usage_usec` (see [The runner](../habitats/runner.md#a-containers-cpu-use)). Absent when it couldn't be read, with an `orbit.cpu.unread` event instead. |

Each span makes the step that runs in a container under it measure its CPU (`note_step_cpu`, in
`orbit.agent.application.container_cpu`, which `traced_steps` enters): `run_step_in_container`
reads the container once it has started and again once the step has ended, before the
container is removed, even when the step is cancelled (`measure_step_cpu`). A reading that fails,
as with the container gone after a kill, no `cpu.stat` or a runner a version older, or an end
below the start, leaves the attribute off and adds an `orbit.cpu.unread` event with the `error`;
the step's outcome never changes, and a start that failed isn't read again. A step run with no
span, as a habitat's proof, reads nothing.

## `orbit.pod_command`

One span for each command a `run_command` call runs in a Forge pod (see
[A command in a Forge pod](../habitats/runs.md#a-command-in-a-forge-pod)), a child of that
call's `orbit.agent.request` span, from when the command asks for memory, once it holds the run's
step lock, until it ends (`trace_command`, in `orbit.agent.application.agent_trace`). Its times
are the ones the command's `CommandTimes` measured on the run's clock, not the span's own
duration. Neither the command line nor its output is ever recorded, nor an unstarted command's
reason, which may quote either.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.pod_command.wait_seconds` | float | How long it waited for memory. |
| `orbit.pod_command.start_seconds` | float | How long its container took to start, from holding the memory until its shell started; for a command that never started, until it gave up. |
| `orbit.pod_command.run_seconds` | float | How long it ran, from its shell's start until its container was removed; 0 for a command that never started. |
| `orbit.pod_command.ending` | string | How it ended: `exited`, `timed_out`, `killed_for_memory` or `unstarted`, or `cancelled` when the call stopped it first, as the run's end, its agent's restart or the call's answer limit do, with no other attribute. |
| `orbit.pod_command.exit_status` | int | The shell's exit status, for an `exited` command; absent otherwise. |
| `orbit.pod_command.output_bytes` | int | The size in bytes of the file holding its whole output, what it printed before it was stopped for a timed-out or memory-killed one; absent for an `unstarted` command or when the file couldn't be read. |

The span has no error status: a command that exits non-zero, times out or is killed for memory is
the agent's to read about in its reply.

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.
