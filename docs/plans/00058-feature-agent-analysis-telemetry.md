---
type: plan
title: Agent-analysis telemetry requirements
status: in-progress
date: 2026-11-29
---

# Agent-analysis telemetry requirements

The decisions and plan for getting everything orbit's agents and its user do into the observability stack, so that a later background agent can analyse it and suggest improvements to skills, prompts and workflows.

## Goal

Today Loki holds only the Claude Code CLI's own log events, with prompts and tool details redacted; Kiro agents send nothing, and orbit itself sends no logs, only spans and metrics that by rule carry no content. Orbit's own event stream already holds the conversation, every agent's messages and tool calls with arguments and output, and the user's commands. This plan sends it: structure as spans (Tempo), content as log records (Loki) tied to those spans by trace and span id, and trends as metrics (Prometheus) with exemplars linking back to traces. It works the same for Claude and Kiro agents. The analyser agent itself is a later goal.

## Where each kind of data goes

1. Structure in spans (Tempo), content in log records (Loki) tied to spans by trace and span id, trends in metrics (Prometheus). Over everything on spans: Tempo cuts attributes at 2 KB and can't search text. Over everything in Loki: tool calls get no tree.
2. One plan, ordered content logs, then the span tree, then metrics. Over phased plans: the user plans once and walks away.

## Content logs

3. Orbit exports every event it publishes live, and every command it receives with its full body, as OpenTelemetry log records. Over the CLI's opt-ins alone: Claude-only, blind to the user's choices and verification. Over conversation events only: loses verification, merges and reviews.
4. Events answering one connection (those in `CONNECTION_EVENTS`: `Snapshot`, `Catalog`, `HistoryPage`, `DirectoryListing`, `ReportShown`…), connection greetings and re-sends for a viewer aren't logged. Over logging everything: floods Loki with copies.
5. Every command is logged, connection plumbing included (`Hello`, `Attach`, `History`…). Over dropping plumbing: it shows how the user navigates and what they read, at almost no cost. A refused command is logged with its outcome and code.
6. Each time orbit starts an agent turn it logs an `orbit.agent.launch` record: prompt, the instructions orbit gives it, model, effort, skills delivered, role, runtime, task. Log-only. Over the CLI's `user_prompt`: Claude-only, prompt only, unredacted. Over nothing: the analyser can't see what agents were told.
7. Secrets are redacted in log records and orbit's log lines as `[redacted:<kind>]`: values orbit knows (agents' tokens, OTLP header values) and prefix-anchored patterns only (`sk-ant-…`, `sk-…`, `ghp_`/`github_pat_`, `AKIA…`, `xox[bp]-…`, private-key blocks, `Authorization: Bearer …`), and the userinfo of a URL with a password, anchored on its structure (`scheme://user:password@` → `scheme://[redacted:url-credential]@`, `,`, `;` and `@` in the password included). Over sending whole: Loki and the archive keep everything forever. Over shape or entropy scrubbing: it blanks SHAs and UUIDs the analyser needs. The store and the TUI are unchanged.
8. A new `[telemetry] log_field_kb = 128` cuts each text field to its first and last halves around `… N KB cut by orbit's log_field_kb …`; Loki's line limit is raised to 1 MB. 0 means unlimited. Over reusing `tool_output_kb`: its 0 would make Loki drop lines. Over no cut: one huge output sinks its whole batch and strains orbit's memory.
9. A record still over 1 MB after cutting is replaced by a small `orbit.log.oversize` record with its type, ids and size. Over sending it: Loki refuses the whole push.
10. A new `[telemetry] content_logs = true`; false turns off all of orbit's log records, spans and metrics unchanged. Over no switch, or off by default.
11. Log records go to the `otlp` and `file` exporters, not `console`. Over all three: bodies would flood stderr and the TUI.
12. Orbit's own warning and error log lines are exported with the current span's ids; info and debug aren't, and the `opentelemetry` logger never is, so an export failure can't loop. Over stderr only: the analyser would miss orbit's own failures.
13. No backfill of stored sessions. Over a backfill command: Loki refuses entries older than a week; the store stays the source for older history.
14. With the collector down, records are dropped once the SDK's queue fills, and orbit warns on closing `Telemetry dropped N log records it couldn't export.`, as it does for spans.
15. `orbit chat` joined to a remote `orbit serve`: the server logs events and commands; the chat process sends only its own log lines.

## Reasoning

16. Agents' reasoning becomes a new `ReasoningMessage` event, stored in the session log and sent to Loki, not shown in the TUI. Over showing it collapsed: TUI work. Over leaving it out: the analyser sees what agents did but not why.
17. Kiro's thought chunks become `ReasoningMessage`s instead of `AssistantMessage` text, so they no longer show in the TUI. Over keeping them as text too: recorded twice and mislabelled. Claude's thinking blocks that are empty or redacted make no event.

## Span tree

18. Each agent turn is a span, `orbit.agent.turn`, and each tool call, on every runtime, a child span, `orbit.tool.call`, built from orbit's events. Claude Code's beta traces also nest under the agent's `orbit.agent.process` span through `TRACEPARENT`. Over CLI traces alone: Claude-only. Over orbit's alone: no model-request spans. Kiro gets orbit's spans only; a CLI too old for beta traces just sends none.
19. The Claude CLI gets no content opt-ins (`OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_TOOL_CONTENT`). Over prompts and tool details: they bypass orbit's redaction and duplicate orbit's records.
20. Shell tool-call spans carry `orbit.tool.program`: the command's first word, leading `NAME=value` assignments skipped and any path stripped (`FOO=1 uv run pytest` → `uv`, `/usr/bin/git status` → `git`, `cd src && pytest` → `cd`; absent when it can't be parsed). On spans only, never a metric label. Over no hint: every pattern needs a Loki join. Over program and subcommand: more leakage.
21. A tool call that never finishes ends `unfinished` when its turn or process ends; a tool result with no matching call makes no span.
22. Each `orbit.command` span gains the ids its command targets and the decision it makes. Over records only, or attributes only.

## Metrics

23. Metrics recorded from spans carry exemplars (that span's trace and span id), Prometheus stores them and Grafana links them to Tempo. Over none. Gauges carry none.

## Decided for the user

24. The log pipeline lives in `orbit.telemetry`, behind a new `Telemetry.record(name, body, attributes, severity, parent)` port method (a no-op in `NoTelemetry`), `parent` defaulting to orbit's current span. Event records take their parent from the envelope's trace context. Cutting and redaction are pure functions in a new `orbit.tracing.redaction` (standard library only), which the adapter applies to every record and log line.
25. Agents' tokens join the known secrets through `Telemetry.hide(value, kind)` when the desk registers an agent and leave through `Telemetry.forget(value)` when it's closed.
26. Records: the body is the event's or command's JSON; event records are named `orbit.event`, command records `orbit.command`. Attributes: `orbit.event.type` or `orbit.command.type`, `orbit.seq`, `orbit.workspace.id`, `orbit.session.id`, `orbit.agent.id`, `orbit.task.id`, `orbit.role`, `orbit.runtime`, `orbit.turn.id`, `gen_ai.tool.call.id`, `orbit.command.id`, `orbit.client`, `orbit.command.outcome` and `orbit.command.code`, each when known. Task, role and runtime come from the desk's agent lookup. Severity INFO; WARN for a failed tool result; ERROR for `ErrorOccurred`.
27. While an agent's event is published, the innermost open span (the process span, or the turn or tool span) is current, so the envelope and its record point at it.
28. Span names start `orbit.`: `orbit.agent.turn` (turn id, end reason, `gen_ai.usage.*`) and `orbit.tool.call` (`gen_ai.operation.name = "execute_tool"`, `gen_ai.tool.name`, `gen_ai.tool.call.id`, `orbit.tool.outcome` `ok`/`error`/`unfinished`, `error.type` on error, `orbit.tool.program` for shell calls).
29. Shell tools are Claude's `Bash` and `PowerShell` and Kiro's shell tool, the command read from its `command` argument.
30. Command span attributes: `orbit.task.id` with `orbit.task.status` before the command, `orbit.agent.id`, `orbit.trigger`, `orbit.consultation.id`, `orbit.tool_call.id`, and `orbit.decision`: `added` (AddTask), `accepted` (AcceptTask), `edited` (EditTask), `removed` (RemoveTask), `cancelled` (CancelAgent, CancelTurn), `released` (ReleaseHold), and the decision of DecideApproval and DecideToolCall.
31. Metrics: `orbit.tool.calls` (counter, `{call}`, by `gen_ai.tool.name`, `orbit.tool.outcome`, `orbit.role`, `orbit.runtime`), `orbit.tool.call.duration` (histogram, `s`, same attributes), `orbit.decisions` (counter, `{decision}`, by `orbit.command.type` and `orbit.decision`, accepted commands only).
32. Loki's ingestion limits rise with its line limit; Grafana's Tempo data source links spans to orbit's records by trace id, beside the existing `orbit.task.id` link to the CLI's.
33. The Orbit dashboard gains panels for tool-call failure rate by tool, role and runtime, the top failing tools, the user's decisions by kind, and recent orbit warnings and errors.

## How it will be built

1. Write this record.
2. Nest Claude Code's beta traces under the agent's process span: `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA`, `OTEL_TRACES_EXPORTER`, and `TRACEPARENT` from new `AgentLaunch.traceparent` and `AgentLaunch.tracestate` fields.
3. Add redaction and cutting for telemetry text: `orbit.tracing.redaction` with `redact_text`, `cut_text` and `prepare_body`.
4. Export log records over OTLP: `[telemetry] content_logs` and `log_field_kb`, `Telemetry.record` and the `Severity` it takes, the logs exporters, `orbit.log.oversize`, the dropped-records warning.
5. Write log records to the file exporter's files: `OtlpJsonLogsFileExporter`.
6. Redact agents' tokens in log records: `Telemetry.hide` and `Telemetry.forget`.
7. Log every published event: `orbit.event` records from `Outbox.stamp`, the process span current while agent events publish, Loki's limits, the Tempo-to-Loki link, the concept `docs/telemetry/content-logs.md`.
8. Log every command: `orbit.command` records from the control plane's command handling.
9. Export orbit's warning and error log lines.
10. Log each agent launch's prompt and instructions: `orbit.agent.launch`.
11. Record Claude's thinking as `ReasoningMessage` events.
12. Record Kiro's thought chunks as `ReasoningMessage` events.
13. Trace each agent turn: `orbit.agent.turn`.
14. Trace each tool call: `orbit.tool.call`.
15. Tag shell tool calls with their program: `find_shell_program` in `orbit.agent.domain`, `orbit.tool.program`.
16. Record targets and decisions on command spans: `orbit.decision` and the target ids.
17. Record tool-call metrics: `orbit.tool.calls`, `orbit.tool.call.duration`.
18. Record decision metrics: `orbit.decisions`.
19. Attach exemplars to metrics recorded from spans.
20. Store exemplars in Prometheus and link them to Tempo.
21. Add agent-analysis panels to the Orbit dashboard, and mark this record done.

## Out of scope

- The analyser agent, and a read path for it to query Loki, Tempo and Prometheus; today orbit and its agents can only send to the stack.
- Backfilling stored sessions into Loki.
- Showing reasoning in the TUI.
