---
type: concept
title: Kiro's ACP updates
description: How the notifications Kiro sends over ACP on its V3 engine, and its session/prompt result, become orbit's events, with the turn's credits and duration.
covers:
  - src/orbit/agent/external/kiro_acp_updates.py
---

# Kiro's ACP updates

`orbit.agent.external.kiro_acp_updates.KiroAcpTranslation(turn_id)` turns what
`kiro-cli acp --agent-engine v3` reports of a turn into orbit's events (see the
[ACP runtime](../plans/00057-feature-acp-runtime.md)). It is pure: `feed(message)` takes each
message Kiro sends during a `session/prompt` and returns the events it completes, and
`finish(result, elapsed)` takes the prompt's result and the time it took. The V2 runner still reads
`kiro-cli chat`'s stream (see [Running agents on Kiro](kiro.md#kiros-stream)) until Kiro switches to
ACP.

## Updates

Only `session/update` notifications give events; other methods, and update kinds not listed here,
give none.

- `agent_message_chunk` and `agent_thought_chunk` pieces of the same kind in a row join into one
  `AssistantMessage`, emitted when anything else arrives or the turn finishes. A chunk with no text
  gives nothing.
- `tool_call` gives `ToolCallStarted`, named by `_meta.kiro.toolName`, else the call's `title` (V3
  titles orbit's tools `@orbit/get_task`). Its arguments are `rawInput`, or the `arguments` V3
  wraps an MCP call's in beside its `tool_id`, without Kiro's `__tool_use_purpose`.
- `tool_call_update` with status `completed` or `failed` gives `ToolCallFinished`. Its output is
  `rawOutput.message`, the text V3 gives a tool's reply, else the `Text` items and MCP text parts,
  a line each, else the JSON. It is an error when the call failed or an MCP result says `isError`.
- An update Kiro marks `_meta.kiro.replay: true`, as it marks a resumed session's history, gives
  nothing and counts no credits.

A known message missing what it must hold, such as a `tool_call` without `toolCallId`, raises
`RuntimeError("Unexpected output from kiro-cli: …")` with its first 200 characters.

## The turn's end and cost

`session_info_update` notifications of kind `turn_completion` carry `promptTurnSummaries`; the
turn's credits are the sum of their `usage` in `credit` units, and `elapsedTime`, when given, is its
duration. `finish` releases the message held, then emits `TurnFinished` with
`Usage(credits, duration_ms)`: no summary means zero credits and the `elapsed` time. Its reason
follows `stopReason`: `end_turn` completes the turn, `cancelled` cancels it, `max_tokens` and
`max_turn_requests` end it at `max_steps`, and any other completes it. `stop_reason` keeps Kiro's
reason for the runner's span.
