---
type: concept
title: How traces connect
description: How spans nest and link from the key the user pressed onwards, and the trace context every published event carries.
covers:
  - src/orbit/tracing/port.py
  - src/orbit/protocol/envelope.py
  - src/orbit/agent/application/outbox.py
  - src/orbit/agent/application/desk.py
---

# How traces connect

Traces connect from the command a frontend sent onwards, and from what its user did when the
frontend traces it: a command whose envelope carries a trace context, as orbit-tui's carry that
of its `orbit.tui.action` span, has that span as the parent of its `orbit.command` span. A `SendMessage` command's span is the
parent of the `orbit.planner.turn` it asked for, which is the parent of the planner's
`orbit.agent.process`. Each task of the run a `RunTasks` command started is a trace of its own,
its `orbit.task` span linking to that command's; the task's run is the parent of the coder's
`orbit.agent.process`, which is the parent of the agent's `orbit.agent.request`s to orbit, each
the parent of the `orbit.verify.step`s it ran. A review a task's landing made due is a trace of its
own too, its `orbit.review` span linking to that task's and the parent of the reviewer's process;
the tasks running its suggestions link to the review in turn. So a task can be followed back to
the command that started its run, and that command to what the user did, where the frontend
traced it. A named
set's run and each connection are traces of their own, linked to nothing, as no command asks for
either.

## Links

Work that runs on in the background starts its own trace and links to the span that started it,
so no trace stays open for hours while each can still be followed back to its cause.

- Each `orbit.task` span links to the span that started its run: the `orbit.command` span of the
  `RunTasks` asking for it, or the `orbit.review` span of the review whose suggestions the run
  was started for. A run the usage
  limit stopped keeps its link when it starts again by itself, at the reset or once a halt
  lifts; work asked for while another orbit owned the repository, and run once this one owns it,
  links to its own command's span. A run started outside any span has no link; `orbit.trigger`
  still says who queued each task.
- Each `orbit.review` span links to the span current as orbit queued the review: the
  `orbit.task` span of the task whose landing made it due (a commit's own review, or a batch's
  once its last task landed) or whose ending without a commit finished its batch; for a super
  review, the `orbit.command` span of the `FireTrigger` asking for it, or the `orbit.task` span of
  the landing whose count made it due; or the `orbit.review` span of the review whose end
  finished its batch, or, for a review a crash interrupted, the `orbit.command` span of the
  `ActivateSession` opening its session, which ends it. A review stopped as the session halts
  keeps its link when it runs again. A review the user queued, and one already queued when the
  session was last opened, has no link.

- Each `orbit.consultation` span links to the `orbit.planner.turn` span of the turn that asked
  for the consultation.

- Each `orbit.mcp.call` span links to the `orbit.agent.process` span of the agent making the
  call.

- Each `orbit.planner.turn` span of a turn hearing delivered replies links to the
  `orbit.consultation` span of each consultation whose reply it hears. For a consultation
  interrupted before its turn ran, as when it's denied or expires waiting for approval, it links
  to the `orbit.planner.turn` span of the turn that asked for it instead; for one answered as its
  saved session is opened again, to nothing. One cancelled as turns stop links to its
  `orbit.consultation` span if its turn had started, else to the asking turn's.

## Trace context

Each event published, a workspace's or the control plane's own, carries, in its envelope's
`traceparent` and `tracestate`, the trace context of the span current as it's published, so what a
frontend shows can be tied to the span that caused it. An event published outside any span
carries none. An agent's own events, those its process reports, are published with the
innermost of its spans open current, so they carry that span's context: a tool call's
`ToolCallStarted` and `ToolCallFinished` its `orbit.tool.call` span's, a turn's other events, its
`TurnStarted` and `TurnFinished` included, its `orbit.agent.turn` span's, and events outside any
turn its `orbit.agent.process` span's (see [Agent spans](agent-spans.md)). That holds on the
coder's and reviewer's path for each event, and on the planner's only while each event is
published, not across the turn. Each event's `orbit.event` log record points at the same span (see
[Content logs](content-logs.md)).

Each agent's launch carries the trace context of its `orbit.agent.process` span, in the
`traceparent` and `tracestate` of its `AgentLaunch`, which the desk fills in with the process span
current; without telemetry they're empty. Claude Code agents get it as `TRACEPARENT` and
`TRACESTATE`, so the CLI's own beta spans (`claude_code.interaction`, `claude_code.llm_request`,
`claude_code.tool`) join orbit's trace as children of the process span (see
[Agents' own telemetry](agent-telemetry.md)). Kiro's agents ignore it.

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.
