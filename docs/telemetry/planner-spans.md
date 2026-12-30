---
type: concept
title: Planner and consultation spans
description: The orbit.planner.turn span of each turn of a conversational role, and the orbit.consultation span of each consulted turn.
covers:
  - src/orbit/agent/application/planner_trace.py
---

# Planner and consultation spans

## `orbit.planner.turn`

One span for each turn of the planner's conversation, from when the turn starts in the planner's
lane until it ends, its duration the span's own. It's a child of the `orbit.command` span of the
`SendMessage` asking for it, and current while the turn runs; the planner's
`orbit.agent.process` span for the turn is its child. A turn hearing the replies delivered from
consultations instead starts its own trace: it's a root span, linked to the
`orbit.consultation` span of each consultation whose reply it hears (see [How traces connect](traces.md)). A
consultation interrupted before its turn ran, denied or expired waiting for approval or
cancelled still waiting in line, has no `orbit.consultation` span; the turn hearing that links
to the asking turn's `orbit.planner.turn` span instead, and one saved with a session and answered as the session is opened again, to
nothing. A message refused, as one sent while the planner answers, starts
no turn and has none.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.session.id` | string | The id of the session open as the turn started. |
| `gen_ai.request.model` | string | The model the planner is launched with: the session's, else the planner role's; absent when neither names one (the CLI's default). |
| `gen_ai.usage.input_tokens` | int | Input tokens of the turn. |
| `gen_ai.usage.output_tokens` | int | Output tokens of the turn. |
| `gen_ai.usage.cache_creation.input_tokens` | int | Input tokens the turn wrote to the cache. |
| `gen_ai.usage.cache_read.input_tokens` | int | Input tokens the turn read from the cache. |
| `orbit.cost.usd` | double | What the turn cost, in US dollars. |
| `orbit.cost.credits` | double | What the turn cost in credits, for a runtime that charges in them, such as Kiro; absent when it cost none. |
| `orbit.planner.drafts` | int | How many draft tasks the planner proposed in the turn. |
| `orbit.planner.end_reason` | string | How the turn ended: `completed`, `cancelled`, `max_steps` or `error`. |
| `orbit.role` | string | The conversational role whose turn it is, such as `planner`, set with the memory the turn used. |
| `orbit.turn_memory.minutes`, `orbit.turn_memory.held_mb`, `orbit.turn_memory.highest_anon_mb`, `orbit.turn_memory.highest_swap_mb`, `orbit.turn_memory.times_at_limit`, `orbit.turn_memory.killed` | double, int, string | The memory the turn used, set as its container is removed, the last turn's when a run was restarted after a kill for memory (see [Spans](spans.md)); `held_mb` is absent for no limit, and all are absent when the runner's figures couldn't be read. |

The usage is what the CLI reported for the turn, and 0 when it reported none, as for a turn
cancelled before it finished.

A turn that fails, such as by running out of the planner role's time, or that the CLI reports an
error for has the span's error status with the error's message; a failure also records an
`exception` event.

## `orbit.consultation`

One span for each turn of a conversational role answering a consultation another role asked
through `consult`, from when the turn starts in the consulted role's lane until it ends. Each
starts its own trace: it's a root span, linked to the asking turn's `orbit.planner.turn` span
(see [How traces connect](traces.md)). The consulted role's `orbit.planner.turn` span for the turn is its child.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `orbit.workspace.id` | string | The workspace's id (`unregistered` for one no store registers). |
| `orbit.session.id` | string | The id of the session open as the turn started. |
| `orbit.consultation.asker` | string | The role that asked, such as `planner`. |
| `orbit.consultation.consultant` | string | The role consulted, such as `experimenter`. |
| `orbit.consultation.wait_ms` | int | How long the consultation waited in the consulted role's line, in milliseconds. |
| `orbit.consultation.outcome` | string | How the turn ended: `completed`, `cancelled`, `max_steps` or `error`. |

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.
