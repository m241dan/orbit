---
type: concept
title: Held tool calls
description: ToolCallHeld, DecideToolCall and ToolCallDecided, for an agent's calls to MCP tools held for the user's approval.
covers:
  - src/orbit/agent/application/tool_call_approvals.py
---

# Held tool calls

A call an agent makes to an MCP tool whose server's `approve` is `true`, or names the tool, is
held before it goes to the server (see [Approving calls](../runtimes/approving-calls.md)), and the
backend publishes `ToolCallHeld(call, agent_id, role, server, tool, arguments)`: `call` numbers it
in the session, from 1, never reused, as the session record keeps the last (`last_tool_call`);
`tool` is orbit's name for it, such as `github__create_issue`, and `arguments` the call's, as
JSON, whole (a frontend cuts long values short for display). A frontend asks the user about it,
in the same queue as consultations held (see [Consultations](consultations.md)), and answers with
`DecideToolCall(call, decision)`: `allow` sends the call to the server, whose answer goes to the
agent as usual; `deny` answers the agent with an error, `The user declined
github__create_issue.` The first decision applies: the backend publishes `ToolCallDecided(call,
decision)`, `decision` being `allowed` or `declined`, at which every frontend still asking about
it stops, and refuses any later one, or one for a call that isn't held, with `unknown`. A call
held for an hour with no frontend viewing the session expires: the agent gets the same error,
and `ToolCallDecided` says `expired`. When the agent's run ends, or it's cancelled, while its call
is held, `ToolCallDecided` says `withdrawn` and the call is answered with an error. Leaving the
session, or orbit closing, settles every call held as `declined`. The calls held are in the
`Snapshot`'s `tool_calls`; a read-only view refuses `DecideToolCall` with `not_active`, as it does
every command that would change the session (see [Read-only views](read-only-views.md)). All
three are additive: an older peer drops the events and doesn't send the command, and an older
backend's `Snapshot` has no `tool_calls`.
