---
type: concept
title: The ACP client
description: Orbit's hand-written JSON-RPC client of the Agent Client Protocol, sending requests and notifications to an agent process, receiving its notifications, and answering its requests.
covers:
  - src/orbit/agent/external/acp_client.py
---

# The ACP client

Orbit talks to agents that speak the Agent Client Protocol (ACP) through
`orbit.agent.external.acp_client`, plain JSON-RPC 2.0 over a process's stdin and stdout, written by
hand rather than with the `agent-client-protocol` SDK, whose typed models could drop the agent's
extension notifications. It knows nothing of any one agent; Kiro, the `kiro` runtime, runs
through it (see the [ACP runtime](../plans/00057-feature-acp-runtime.md)).

`AcpConnection.open(process)` wraps a process started with its stdin and stdout piped, and reads its
stdout line by line in one task of its own, which leaving `open` stops. When its stderr is piped
too, as `cli_turns.started` pipes it, a second task drains it until it ends, so an agent that writes
more than a pipe holds (debug logs, MCP server noise) never blocks writing to it and stops
answering. Only the last 64 KiB are kept, by the `cli_turns.StderrTail` the Claude runner's turns
use too: `read_stderr()` returns that tail, decoded and stripped, for reporting a crash, and is
empty when stderr isn't piped. Leaving `open` stops this task too.

- `request(method, params)` sends a request with the next integer id and returns its response's
  `result`. An error response raises `AcpError`, carrying the error's `code`, `message` and `data`
  (empty when it has none); stdout ending first raises `AcpClosed`, as does a request made after it
  has ended or once the agent can no longer be written to, such as after it has exited.
- `notify(method, params)` sends a notification, raising `AcpClosed` when the agent's stdout has
  ended or it can no longer be written to.
- `cancel(session_id, pending, grace)` cancels a turn: it sends the notification `session/cancel`
  with `{"sessionId": session_id}`, then waits up to `grace` for `pending`, the in-flight
  `session/prompt` request the caller already holds, returning its result, such as
  `{"stopReason": "cancelled"}`. It returns `None` when the request doesn't finish in time, or ends
  in `AcpError` or `AcpClosed`, such as when the agent exits meanwhile or had already exited, or
  when `pending` was cancelled. A caller that awaits `pending` directly cancels it when the caller
  is cancelled, and the request stops waiting for its response, so a caller that wants the agent's
  `{"stopReason": "cancelled"}` must keep `pending` from being cancelled, such as by awaiting it
  through `asyncio.shield`. It never stops the process,
  which the caller does by closing the stack it started it on, and it waits in whatever task runs
  it, so a caller being cancelled can run it shielded (`orbit.execution.cancelling.waited_out`).
- `read_messages()` yields the agent's notifications, and the permission requests it was refused, in the
  order they arrive, and ends when its stdout does.

Requests may be awaited while the messages are read: responses reach their requests by id, and a
response to no waiting request is ignored. Writes are one line each and never interleave. Lines
that aren't JSON objects are skipped.

The reader answers the requests the agent sends the client as they arrive:

- `session/request_permission` is rejected, and the request itself is put on `read_messages()`, so a
  runner can record the rejection. `choose_rejection(params)` chooses the reply: the option whose `kind`
  is `reject_once` selected by its id, failing that `reject_always`, and
  `{"outcome": {"outcome": "cancelled"}}` with neither, so it works whatever ids the agent uses
  (Kiro's are `reject` and `always-reject`). An option whose `kind` or `optionId` isn't a
  string counts as absent, so a malformed option can't stop the reader. The turn carries on past
  the refused tool.
- Any other method is answered with the JSON-RPC error `-32601`, `Method not found: <method>`.
  Orbit advertises neither the `fs` nor the `terminal` capability, so agents shouldn't ask.

A reply the agent can no longer take is dropped, and reading goes on.
