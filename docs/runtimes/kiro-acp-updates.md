---
type: concept
title: Kiro's ACP updates
description: How the notifications Kiro sends over ACP on its V3 engine, and its session/prompt result or error, become orbit's events, with the turn's credits, MCP status, replay and model.
covers:
  - src/orbit/agent/external/kiro_acp_updates.py
  - src/orbit/agent/domain/json_shapes.py
---

# Kiro's ACP updates

`orbit.agent.external.kiro_acp_updates.KiroAcpTranslation(turn_id)` turns what
`kiro-cli acp --agent-engine v3` reports of a turn into orbit's events (see the
[ACP runtime](../plans/00057-feature-acp-runtime.md)). It is pure: `feed(message)` takes each
message Kiro sends during a `session/prompt` and returns the events it completes,
`finish(result, elapsed)` takes the prompt's result and the time it took, and `fail(error)` takes
the `AcpError` the prompt was answered with instead. [Running Kiro over ACP](kiro-acp-runner.md)
feeds it.

## Updates

Only `session/update` notifications give events; other methods, and update kinds not listed here,
give none.

- `agent_message_chunk` and `agent_thought_chunk` pieces of the same kind in a row join into one
  message, emitted when anything else arrives, a chunk of the other kind included, or the turn
  finishes. Joined `agent_message_chunk`s become an `AssistantMessage`; joined
  `agent_thought_chunk`s become a `ReasoningMessage`, stored and sent to telemetry as the agent's
  reasoning, like Claude's thinking, but not shown in the conversation (see
  [Conversations](../protocol/conversations.md)). A chunk with no text gives nothing.
- `tool_call` gives `ToolCallStarted`, named by `_meta.kiro.toolName`, else the call's `title` (V3
  titles orbit's tools `@orbit/get_task`). Its arguments are `rawInput`, or the `arguments` V3
  wraps an MCP call's in beside its `tool_id`, without Kiro's `__tool_use_purpose`.
- `tool_call_update` with status `completed` or `failed` gives `ToolCallFinished`, whatever shape
  its `rawOutput` has, so a failed call never ends the turn. When `rawOutput` is an object, the
  output is its `message`, the text V3 gives a tool's reply, else the `Text` items and MCP text
  parts, a line each, else the JSON. Text is the output as it is, never parsed further, even when
  it looks like JSON; a missing or `null` `rawOutput` is an empty output; a list, number or bool
  is its JSON. It is an error when the call failed, or when the object, an MCP result in its
  `items`, or an object item of a list `rawOutput` says `isError: true`.
- An update Kiro marks `_meta.kiro.replay: true`, as it marks a resumed session's history, gives
  nothing and counts no credits, but sets `replayed`, which a runner reads after `session/load`
  to tell a resumed session from an empty one Kiro made in place of a lost one.

A known message missing what it must hold, such as a `tool_call` without `toolCallId`, raises
`UnexpectedOutput`, a `RuntimeError`, as `Unexpected output from kiro-cli: <shape>`, the shape
alone: its key names and value types, nested, with none of its values, from
`describe_json_shape` in `orbit.agent.domain.json_shapes`, as in
`{"method": string, "params": {"update": {"rawOutput": string, "status": string}}}`. A list is
the shapes of its items, each once, as `[number, string]`; an object shows its first 16 keys
(`MAX_KEYS`), each cut to 40 characters (`MAX_KEY_CHARACTERS`), a list its first 8 items
(`MAX_ITEMS`), each followed by `…` when there are more; a non-empty object or list 5 levels
down (`MAX_DEPTH`) is `{…}` or `[…]`, and the whole shape is cut to 2000 characters
(`MAX_SHAPE_CHARACTERS`); a cut key or shape ends in `…`, counted within its limit. So the type of `rawOutput` can always be read from the error, and the
error, stored and shown as the turn's `ErrorOccurred`, carries nothing of what Kiro sent. The
whole message goes only to the `orbit.kiro.unexpected_output` log record [Running Kiro over
ACP](kiro-acp-runner.md) sends where content logs are on (see
[Content logs](../telemetry/content-logs.md#kiros-unreadable-messages)); never to stderr or the
`orbit` logger.

## The turn's end and cost

`session_info_update` notifications of kind `turn_completion` carry `promptTurnSummaries`; the
turn's credits are the sum of their `usage` in `credit` units, and `elapsedTime`, when given, is its
duration. `finish` releases the message held, then emits `TurnFinished` with
`Usage(credits, duration_ms)`: no summary means zero credits and the `elapsed` time. Its reason
follows `stopReason`: `end_turn` completes the turn, `cancelled` cancels it, `max_tokens` and
`max_turn_requests` end it at `max_steps`, and any other completes it. `stop_reason` keeps Kiro's
reason for the runner's span.

A turn that ends without its prompt's result, because Kiro crashed, sent a message that can't be
read or the turn was cancelled, isn't lost: `read_uncounted_usage` gives the credits and duration
the `turn_completion` summaries reported so far (duration `0` when none gave one), for the runner to
finish the turn with. For a cancel, so far includes the summary Kiro sends while it ends the
cancelled prompt within the cancel's grace, which the runner keeps feeding in. It gives none when
no summary came, or once `finish` or `fail` has ended the turn.

## Errors

`fail(error)` releases the message held, then emits `ErrorOccurred(code=AGENT_FAILED)` and
`TurnFinished(reason="error")` with the credits and duration reported so far. The message is
Kiro's, followed by the `errorType` and `retryErrorType` its `data` gives, in brackets, as many as
it gives: `Kiro could not load the available models. Please try again.
(ModelRegistryUnavailableError, SERVER_ERROR)`. With neither it is Kiro's message unchanged. The
types survive in the stored message, so `kiro_failure` can pause the run on `SERVER_ERROR` (see
[Kiro's limits and errors](kiro-errors.md)).

## MCP status and the model

- `mcp_state` is how orbit's MCP server, the one named `orbit`, stands as Kiro last reported it in
  `_kiro/mcp/status` notifications: `unknown` until a status arrives, then `connecting`,
  `connected` or `failed`. Other servers' statuses, and statuses not among these, change nothing.
  A `session_info_update` whose `_meta.kiro.displayError` has `errorType: mcp_connection_error`
  and names `"orbit"` sets `failed` too.
- `mcp_error` is Kiro's reason for orbit's server failing, raw and untrusted, or `None`: a `failed`
  status's `errorMessage`, or the text after `failed to connect:` in that `displayError`'s message,
  whichever arrived last with one. A status other than `failed` clears it. The runner hands it
  to the Domain's `word_mcp_unreachable`, in `orbit.agent.domain.agent_errors`, which cleans it (see
  [Kiro's limits and errors](kiro-errors.md#when-orbits-tools-cant-be-reached)).
- `note_session(result)` notes the `model` config option of a `session/new` result's
  `configOptions`, and `config_option_update` notifications fed through `feed` replace it. `model`
  is that option's `currentValue`, or `None`; `ignores_effort` is true when the current model's
  entry says `_meta.kiro.hasEffort: false`, and false when nothing says.
