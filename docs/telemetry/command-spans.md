---
type: concept
title: Command spans
description: The orbit.command span of each command a frontend sends, its attributes and when it's an error.
covers:
  - src/orbit/agent/application/command_trace.py
  - src/orbit/agent/domain/command_targets.py
---

# Command spans

## `orbit.command`

One span for each command a frontend sends, from when the control plane receives it until its
outcome is published, read-only ones included. It's a child of the span whose trace context the
command's envelope carries, such as the frontend's own span for what the user did; a command
carrying none starts its own trace. The span is current while the command is handled, so the work
it does there nests under it, and the events it publishes, its outcome among them, carry its
trace context.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.command.type` | string | The command's `type`, such as `add_task` or `hello`. |
| `orbit.workspace.id` | string | The id of the workspace the command is for: for an `Attach`, the one it names, refused or not; else the one its envelope names, else the one its connection is attached to; absent when it's for none, as before the connection attaches. |
| `orbit.session.id` | string | The id of the session the command is for: for an `Attach`, the one it names, refused or not, not the one its connection is leaving; else the one its envelope names, else the one its connection views; absent when it's for none. |
| `orbit.client` | string | The name of the client that sent the command, as its connection's `Hello` (or a `Hello` itself) gives it; absent before one. |
| `orbit.task.id` | string | The id of the task the command names: for an `AcceptTask`, `EditTask` or `RemoveTask`, refused or not; else absent. |
| `orbit.task.status` | string | The status of the task the command names just before the command is handled, such as `draft` for a draft edited or removed; read from the session the command is for, or the workspace's open session when it names none; absent when the command names no task, it's for a session other than the open one, such as a saved one viewed, or there's no such task there. |
| `orbit.agent.id` | string | The id of the agent a `CancelAgent` stops; else absent. |
| `orbit.trigger` | string | The name of the trigger a `FireTrigger` fires; else absent. |
| `orbit.consultation.id` | int | The consultation a `DecideApproval` decides; else absent. |
| `orbit.tool_call.id` | int | The tool call a `DecideToolCall` decides; else absent. |
| `orbit.decision` | string | The decision the command makes, refused or not: `added` (`AddTask`), `accepted` (`AcceptTask`), `approved` (`ApproveScenarios`), `retired` (`RetireScenarios`), `answered` (`AnswerScenario`), `edited` (`EditTask`), `removed` (`RemoveTask`), `cancelled` (`CancelAgent`, `CancelTurn`), `released` (`ReleaseHold`), or the user's own decision for a `DecideApproval` or `DecideToolCall` (`allow`, `allow_hour`, `deny`); absent for other commands. |
| `orbit.command.outcome` | string | How the command came out: `accepted`, as a `Hello` answered by `Welcome` is, or `refused`. |
| `orbit.command.code` | string | A refused command's code, such as `busy` or `invalid`; absent when it was accepted. |
| `orbit.attachments.count` | int | The files a `SendMessage` to the planner carries, once they decode and pass the checks; absent for a message without files. |
| `orbit.attachments.bytes` | int | Those files' size in all, in bytes, decoded; absent with them. |

Which task, agent, trigger, consultation or tool call a command targets, and which decision it
makes, are Domain rules of the command alone, in `orbit.agent.domain.command_targets`
(`find_named_task`, `find_decision` and the `find_target_*` lookups); `command_trace` only maps
them onto the attributes.

How a command came out is one `CommandOutcome` value in `command_trace` (`ACCEPTED`, or a
`RefusedOutcome` with its code, its message and the failure that refused it, which takes no
part in comparing refusals). `record_outcome(span, outcome)` sets it on the span, and the
`orbit.command` record takes the same attributes from the shared `describe_outcome`; the span
and the record likewise name the command and its workspace, session and client through one
`describe_scope`, leaving off what isn't known.

The span carries no message text or task prompt; the [content logs](content-logs.md) hold those.

A command refused because handling it failed (`internal`) has the span's error status with the
refusal's message, and an `exception` event; other refusals aren't errors, as they're the
command's doing.

Each command is also sent whole, under its span, as an `orbit.command` log record (see
[Content logs](content-logs.md)).

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements,
and the [agent analysis telemetry plan](../plans/00058-feature-agent-analysis-telemetry.md) those
of the targets and decisions.
