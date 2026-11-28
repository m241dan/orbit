---
type: concept
title: The ACP client
description: Orbit's hand-written JSON-RPC client of the Agent Client Protocol, sending requests and notifications to an agent process and receiving its notifications.
covers:
  - src/orbit/agent/external/acp_client.py
---

# The ACP client

Orbit talks to agents that speak the Agent Client Protocol (ACP) through
`orbit.agent.external.acp_client`, plain JSON-RPC 2.0 over a process's stdin and stdout, written by
hand rather than with the `agent-client-protocol` SDK, whose typed models could drop the agent's
extension notifications. It knows nothing of any one agent; Kiro is to be its first (see the
[ACP runtime](../plans/00057-feature-acp-runtime.md)).

`AcpConnection.open(process)` wraps a process started with its stdin and stdout piped, and reads its
stdout line by line in one task of its own, which leaving `open` stops. When its stderr is piped
too, as `cli_turns.started` pipes it, a second task drains it until it ends, so an agent that writes
more than a pipe holds (debug logs, MCP server noise) never blocks writing to it and stops
answering. Only the last 64 KiB are kept: `read_stderr()` returns that tail, decoded and stripped,
for reporting a crash, and is empty when stderr isn't piped. Leaving `open` stops this task too.

- `request(method, params)` sends a request with the next integer id and returns its response's
  `result`. An error response raises `AcpError`, carrying the error's `code`, `message` and `data`
  (empty when it has none); stdout ending first raises `AcpClosed`, as does a request made after it
  has ended or once the agent can no longer be written to, such as after it has exited.
- `notify(method, params)` sends a notification, raising `AcpClosed` when the agent's stdout has
  ended or it can no longer be written to.
- `messages()` yields the agent's notifications in the order they arrive, and ends when its stdout
  does.

Requests may be awaited while the messages are read: responses reach their requests by id, and a
response to no waiting request is ignored. Writes are one line each and never interleave. Lines
that aren't JSON objects are skipped. Requests the agent sends the client go unanswered for now.
