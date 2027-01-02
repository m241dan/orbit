---
type: concept
title: Turns and agent runs
description: The events a frontend reads as an agent runs, from AgentStarted and TaskStarted through its turns, tool calls, calls to orbit, progress notes and giving up to AgentExited, what each carries and the order they come in, and the open requests a Snapshot carries.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/application/agent_run.py
  - src/orbit/agent/application/desk.py
  - src/orbit/agent/application/planner.py
  - src/orbit/agent/application/work_lane.py
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/agent/external/kiro_acp_runner.py
  - src/orbit/agent/external/kiro_acp_updates.py
---

# Turns and agent runs

Everything an agent does reaches a frontend as events in the session's stream, defined in
`orbit.protocol.events`. They carry no task list: the task's own changes, such as its status
going to `running` or `verifying` and what its turns cost, come as `TaskChanged` (see
[Tasks](tasks.md)), and errors as `ErrorOccurred` (see [Command outcomes](outcomes.md)).

## A task's run

The work lane starts a task with `TaskStarted(task_id)`, once the task is marked running and
every verification step has been published pending again in a `VerificationChanged` (see
[Verification events](verification-events.md)); everything after it, until the next
`TaskStarted`, is that task's run. The lane then opens a fresh agent for it (see
[Agents](../tasks/agents.md)) and, once orbit's MCP server is up, publishes
`AgentStarted(agent_id, role, task_id, tab)`: `tab` is the conversation tab of the trigger that
queued the task, if any (see [Trigger tabs](trigger-tabs.md)).

From there the agent's process is followed until it ends, and its events come in the order the
runtime reports them, interleaved with orbit's answers to its calls:

1. The turns, as below.
2. For each call the agent makes to one of orbit's tools, `AgentRequest(agent_id, request_id,
   tool, arguments)` as the call arrives and `AgentReply(agent_id, request_id, text, is_error)`
   with the same `request_id` as orbit answers it. Every request gets its reply: a call
   cancelled, or left when the run stops, is answered `Orbit stopped handling this call.` as an
   error. Orbit's tools are listed in [Agents](../tasks/agents.md); `complete_task`'s
   verification is published between its request and reply, as
   [Verification events](verification-events.md) says.
3. `ProgressNoted(agent_id, task_id, note)` for each `report_progress`, between its request and
   reply: the note stripped and cut at 200 characters, ending in `…`.
4. `TaskGaveUp(agent_id, task_id, reason)` when `give_up` is accepted, between its request and
   reply; a refused `give_up` publishes nothing but its error reply.

The run ends with `AgentExited(agent_id, reason)`, published however the process ended:
`finished` when it exited on its own, `crashed` when it failed (after an `ErrorOccurred` saying
how, when orbit knows), and `killed` when orbit stopped it, as on
cancelling (see [Stopping work](stopping-work.md)) or at the end of a finished task's grace
period. Nothing more comes with its `agent_id` after it. A task's turn killed for memory and
restarted (see [How a turn runs in a container](../habitats/runs.md#a-turn-killed-for-memory))
stays in the same run: a `Notice` says so, its second turn's events follow with the same
`agent_id`, and the run still has one `AgentStarted` and one `AgentExited`.

A check set's runs show as agents too, `set-<name>`,
role `checker` and task `startup`, with an `AgentStarted` before and an `AgentExited` after, and
no turns (see [Verification events](verification-events.md)).

## Turns

A turn is one prompt to the agent and what it does with it, every event of it carrying its
`turn_id` and, when an agent runs it, the agent's `agent_id`:

- `TurnStarted(turn_id, agent_id, container)` opens it. `container`, an
  `AgentContainer(container_id, digest)`, is the container the turn runs in, and the image
  digest it started from, `null` for a turn logged before habitats were always on: the runs and the
  conversational roles mark the start their launcher reports with it (`mark_container`; see
  [How a turn runs in a container](../habitats/runs.md)). It came within version 6, as a new
  field; a start logged before has none.
- `AssistantMessage(turn_id, agent_id, text)` for what the agent says, and
  `ReasoningMessage(turn_id, agent_id, text)` for its reasoning, logged but not shown.
- `ToolCallStarted(turn_id, agent_id, call_id, name, arguments, orbit_tool)` as the agent calls
  any tool, its own or orbit's, and `ToolCallFinished(turn_id, agent_id, call_id, output,
  is_error)` with the same `call_id` once the tool's result comes back. These are the runtime's
  report of the call, `name` as the runtime names the tool; a call to orbit's tools also comes as
  `AgentRequest` and `AgentReply` from orbit's MCP server, and the two pairs aren't ordered
  against each other. `orbit_tool` is orbit's own name for the tool, such as `complete_task`,
  when it's one of orbit's, and `null` for any other: `AgentRun` and the conversational roles mark
  each start by their launcher's `OrbitToolNames` (`mark_orbit_tool`), so a frontend needn't know
  that Claude says `mcp__orbit__complete_task` and Kiro `@orbit/complete_task`. It came within
  version 6, as a new field; a start logged before has none.
- `TurnFinished(turn_id, agent_id, reason, usage)` closes it, and with it the turn's container,
  if it had one: `reason` is `completed`,
  `cancelled`, `max_steps` (the runtime's step limit ran out) or `error`, an error turn coming
  after its `ErrorOccurred`; `usage` is what the turn cost, when the runtime says (see
  [Spending](../tasks/spending.md)), and it is added to the task's total. A Claude turn whose CLI
  is stopped or fails before its result finishes with what its runner counted of it so far,
  `cancelled` or `error`, ahead of the failure's `ErrorOccurred` (see
  [The claude CLI](../runtimes/claude.md)); so does a Kiro turn that crashes, sends a message
  orbit can't read or is cancelled before its prompt's result, with the credits Kiro reported so
  far (see [Running Kiro over ACP](../runtimes/kiro-acp-runner.md)).

The Claude CLI and Kiro runners translate their runtime's output into these (see
[The claude CLI](../runtimes/claude.md) and [Running Kiro over ACP](../runtimes/kiro-acp-runner.md)).
A task's agent runs one turn; the planner and the other conversational roles run one per
message (see [Conversations](conversations.md)).

## The planner's turns

The planner, or another conversational role, publishes `AgentStarted(agent_id, role, task_id)`
with the task `plan` when its first turn opens its agent, which then serves every turn of the
conversation; its `AgentExited`, `finished`, comes when the conversation ends, at the session's
end or on a reset. Each turn's `TurnFinished` is certain: when the turn is cancelled, times out
or fails before the runtime reported its end, orbit publishes `TurnFinished` with `cancelled` or
`error` itself, after an `ErrorOccurred` for a failure, so a turn cancelled early may end with no
`TurnStarted` before it; a turn that times out or fails after its runner's `TurnFinished` said
`cancelled` is still counted as ended in `error`, with no second `TurnFinished`. When a saved conversation can't be resumed, the turn carries on in a
fresh one after a `Notice`, under the same `turn_id`, with no second `TurnStarted`; it
runs in a container of its own, which the `TurnStarted` already out doesn't
name. A turn whose read-only checkout can't be brought up to the coder's committed work starts with a `Notice` saying its
files may be out of date, before its `TurnStarted`, and runs on the checkout as it was (see
[A conversation's directory](../configuration/role-workspaces.md#a-conversations-directory)).

## Open requests in the Snapshot

A `Snapshot` (see [The handshake](handshake.md)) lists the `agents` running, those whose
`AgentStarted` was published and whose `AgentExited` wasn't, oldest first, each a
`RunningAgent(agent_id, role, task_id, open_requests, spent, tab, container, note, started_at)`:
`spent` is what its finished turns cost, `open_requests` its calls to orbit not yet answered,
oldest first, each an `OpenRequest(request_id, tool)`, and `container` the `AgentContainer` its
turn runs in, while one does, `null` otherwise; it came within version 6, as a new field. `note`
is the note of its last `ProgressNoted`, `null` before it sends one, and `started_at` when its
`AgentStarted` was published, so a frontend attaching later shows both; both came within version
7, as new fields. They belong to the agent's id, so a run that carries on in a fresh container,
as a planner's next turn or a turn resumed after a memory kill does, keeps them, and a new agent
of the same task starts with no note. A check set's run and a background round, shown as
`checker` agents, carry `started_at`, when the run or round started, and no note. A request is open from its `AgentRequest` to its `AgentReply`,
so a frontend attaching mid-call shows the call waiting and matches the `AgentReply` that
follows to it; one never appears both in the Snapshot and in an `AgentRequest` after it. The
calls held for the user's approval come separately (see [Held tool calls](held-tool-calls.md)
and [Consultations](consultations.md)).
