---
type: concept
title: Content logs
description: The orbit.event log record orbit sends for every event it publishes, the orbit.command record for every command it handles, the orbit.agent.launch record for every launch an agent is handed, the orbit.log record for each of its own warnings and errors, the orbit.kiro.unexpected_output record for each message Kiro sends that orbit can't read, which events are left out, their bodies, attributes and severity, the spans they point at, redaction and cutting, and LogQL to find them in Loki.
covers:
  - src/orbit/agent/application/outbox.py
  - src/orbit/agent/application/content_trace.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/agent/application/desk.py
  - src/orbit/tracing/redaction.py
  - src/orbit/telemetry/log_lines.py
  - src/orbit/agent/external/kiro_acp_runner.py
---

# Content logs

Spans hold the structure of what orbit does and, by rule, none of its content (see
[Spans](spans.md)). The content goes to log records instead: every event orbit publishes, the
conversation, every agent's messages and tool calls with their arguments and output, and what
happens to tasks, is sent whole as an OpenTelemetry log record, tied to its span by trace and
span id, and so is every command a frontend sends, the user's choices among them. In the [observability stack](observability-stack.md) they land in Loki beside the
Claude Code CLI's own logs, for whoever, or whichever agent, analyses how orbit's agents work.
They work the same for every runtime.

## Which events

Each event stamped by a workspace's outbox or the control plane's (`Outbox.stamp`, and the control
plane's own events) is sent as it's stamped, with or without a session. Left out:

- the events answering one connection (`CONNECTION_EVENTS`: `Welcome`, `Catalog`, `Snapshot`,
  `HistoryPage`, `TaskShown`, `AgentsChanged`, `UsageTotals`, `DirectoryListing`, `ReportsListed`,
  `ReportShown`, `ScenarioShown`, `FindingShown`, `MemoryUse`), as they're copies of what was
  sent already, and `ScenarioShown` may hold a hidden test;
- a connection's greetings, stamped `logged=False`;
- events re-sent for a connection viewing a session that isn't open (stamped as `viewed`).

Agents' reasoning, `ReasoningMessage` (`orbit.event.type = "reasoning_message"`), is sent like
any agent event, with its agent and turn ids; it's the one place besides the session log where
it can be read, as the web app doesn't show it (see [Conversations](../protocol/conversations.md)).

What frontends get and the session log keeps is unchanged; the store still cuts long fields by
`tool_output_kb`, apart from this.

## The record

- **Name**: `orbit.event`.
- **Body**: the event as JSON (`model_dump(mode="json")`), whole; the telemetry adapter redacts and
  cuts it.
- **Parent**: the span the envelope's trace context names, so the record and the envelope point
  at the same span. An agent's own events, coder's, reviewer's or planner's, are published with
  the innermost of its open spans current, so they point at it: a tool call's `ToolCallStarted`
  and `ToolCallFinished` at its `orbit.tool.call` span, a turn's other events at its
  `orbit.agent.turn` span, and events outside any turn at its `orbit.agent.process` span. On the
  planner's path that span is current only while each event is published, not across its turn
  (see [How traces connect](traces.md) and [Agent spans](agent-spans.md)).
- **Severity**: `WARN` for a `ToolCallFinished` with `is_error`, `ERROR` for an `ErrorOccurred`,
  `INFO` for the rest.
- **Attributes**, each only when known:

| Attribute | What it holds |
| --- | --- |
| `orbit.event.type` | the event's `type`, such as `turn_started` or `tool_call_finished` |
| `orbit.seq` | its envelope's `seq` |
| `orbit.workspace.id` | its workspace; none for the control plane's own events |
| `orbit.session.id` | its session; none for events that belong to none |
| `orbit.agent.id` | the event's `agent_id` |
| `orbit.turn.id` | the event's `turn_id` |
| `gen_ai.tool.call.id` | the event's `call_id` |
| `orbit.task.id` | the agent's task, from the desk; never the planner's `plan` |
| `orbit.role` | the agent's role, from the desk |
| `orbit.runtime` | the runtime its role runs on, from the desk |

Task, role and runtime come from the agent desk's lookup of the running agent; an event of an
agent that's no longer running carries its id alone, and the control plane has no lookup.

## Command records

Every command the control plane handles is sent once its outcome is known, connection plumbing
included (`Hello`, `Attach`, `History`, `Watch`, `ListDirectory`, `ListReports`, `ShowReport`,
…), as it shows how the user navigates and what they read. They're sent wherever the control
plane runs, `orbit serve` or a frontend running its own backend with telemetry of its own, as
a local `orbit-tui chat` does; a frontend joined to a server sends none, as the server sends
them.

- **Name**: `orbit.command`.
- **Body**: the command as JSON (`model_dump(mode="json")`), whole; the telemetry adapter redacts
  and cuts it.
- **Parent**: the command's [`orbit.command` span](command-spans.md).
- **Severity**: `INFO` when accepted, `WARN` when refused, `ERROR` when refused as `internal`, as
  orbit failed partway.
- **Attributes**, each only when known, the workspace, session and client as the span has them:

| Attribute | What it holds |
| --- | --- |
| `orbit.command.type` | the command's `type`, such as `accept_task` or `hello` |
| `orbit.command.id` | its envelope's `command_id` |
| `orbit.workspace.id` | the workspace it's for |
| `orbit.session.id` | the session it's for |
| `orbit.client` | the client that sent it |
| `orbit.command.outcome` | `accepted` or `refused` |
| `orbit.command.code` | a refused command's code, such as `busy` |

## Launch records

Each launch an agent is handed is sent as it's given (`AgentDesk.give_launch`): one for a
task's agent, coder's or reviewer's, as its run starts, and one for each planner turn, as each is
a launch of its own. They're the same for every runtime, Claude and Kiro alike. They're log-only:
no event is published, nothing is stored, and a frontend is sent nothing of them.

- **Name**: `orbit.agent.launch`.
- **Body**: what the agent is told, redacted and cut like every record:

| Field | What it holds |
| --- | --- |
| `prompt` | the prompt it's given: a task agent's bootstrap prompt, or the planner turn's prompt |
| `instructions` | the instructions the desk built: its role's, then its skills, the advice on `run_command` when its launch grants it, and the planner's depth |
| `model` | the model id its runtime is given; `null` for the runtime's default |
| `effort` | its effort; `null` for the runtime's default |
| `workspace_level` | what it may do in its workspace: `none`, `read`, `write` or `shell` |
| `web` | whether it has web access |
| `skills` | the skills delivered to it, by name, in order |
| `tools` | the orbit tools it may call |

- **Parent**: the agent's `orbit.agent.process` span.
- **Severity**: `INFO`.
- **Attributes**: `orbit.agent.id`, `orbit.task.id` (never the planner's `plan`), `orbit.role`,
  `orbit.runtime` (the runtime its role runs on, such as `claude` or `kiro`),
  `orbit.workspace.id` and `orbit.session.id`.

```logql
{service_name="orbit"} | orbit_role="coder" | orbit_task_id="t3"
```

## Orbit's own log lines

Each line orbit logs at WARNING or above, on the `orbit` logger or one under it, is sent too, so
whoever analyses orbit's agents sees orbit's own failures beside them. They're sent by whichever
process logs them and has telemetry of its own: `orbit serve`, and a frontend that starts its
own, as `orbit-tui chat` does, whose lines are its own. They still show on stderr (see
[Exporting and warnings](exporting.md)). Info and debug lines
are never sent, nor are the `opentelemetry` logger's, nor anything logged while records are
exported or a line is being sent, so a failing export can't loop. The handler (`LogLines`) is
attached to the `orbit` logger when the log pipeline starts and removed when telemetry closes,
before the pipeline shuts down; with no log pipeline none is attached.

- **Name**: `orbit.log`.
- **Body**: `{"message": …}`, the line's formatted message, with `"exception"`, its formatted
  traceback, when it has one; redacted and cut like every record.
- **Parent**: orbit's current span where the line is logged.
- **Severity**: `WARN` for WARNING, `ERROR` for ERROR and CRITICAL.
- **Attributes**: `orbit.logger`, the logger's name, such as `orbit.agent.external.git`.

```logql
{service_name="orbit"} | orbit_logger=~"orbit.*" | severity_text="ERROR"
```

## Kiro's unreadable messages

Each message Kiro sends that orbit can't read, a known message missing what it must hold, is sent
whole before its turn fails, as the turn's error names only the message's shape (see
[Kiro's ACP updates](../runtimes/kiro-acp-updates.md)). It's log-only: nothing is stored or
published beyond that error, and nothing of it goes to stderr or the `orbit` logger.

- **Name**: `orbit.kiro.unexpected_output`.
- **Body**: the message as Kiro sent it, whole; redacted and cut like every record.
- **Parent**: orbit's current span as the turn reads the message.
- **Severity**: `WARN`.
- **Attributes**: `orbit.agent.id` and `orbit.turn.id`.

## Redaction and size

The adapter applies [redaction and cutting](redaction.md) to every record: known secrets, live
agents' tokens among them, and prefix-anchored secret patterns become `[redacted:<kind>]`, and
each text field longer than `[telemetry] log_field_kb` (128 by default; 0 for none) is cut to its
first and last halves around `… N KB cut by orbit's log_field_kb …`. A record still over 1 MB is
sent as a small `orbit.log.oversize` record with its type, ids and size instead, as Loki would
refuse the whole push. Loki takes lines up to 1 MB (see
[The observability stack](observability-stack.md)).

`[telemetry] content_logs = false` turns these records off, leaving spans and metrics as they are
(see [Turning telemetry on](turning-on.md)); they go to the `otlp` and `file` exporters, never
`console`. With telemetry off nothing is recorded. Either way no record is built: the
telemetry port's `keeps_records` is false for `NoTelemetry` and for `OtelTelemetry` without a log
pipeline, and `record_event`, `record_command`, `record_launch` and the Kiro runner then return
before dumping the event or command, composing the launch's body, looking up the agent or
recording Kiro's message, so stamping a
`TaskListChanged`, whose `order` holds every task's id, costs about the same whatever the board's
size. `benchmarks/test_stamp_board.py` times stamping a `TaskListChanged` of one finished task on
boards of 50 and 500 tasks with content logs on and off.

## Finding them in Loki

Loki stores the attributes as structured metadata, dots turned to underscores:

```logql
{service_name="orbit"} | orbit_event_type="tool_call_finished"
{service_name="orbit"} | orbit_event_type="tool_call_finished" | severity_text="WARN"
{service_name="orbit"} | orbit_task_id="t3" | orbit_role="coder"
{service_name="orbit"} | trace_id="4bf92f3577b34da6a3ce929d0e0e4736"
{service_name="orbit"} | orbit_command_type="accept_task"
{service_name="orbit"} | orbit_command_outcome="refused"
{service_name="orbit"} | orbit_runtime="kiro" | severity_text="INFO"
```

From a span in Tempo, Grafana's logs link finds the records of its trace.

The [agent-analysis telemetry plan](../plans/00058-feature-agent-analysis-telemetry.md) records
the requirements.
