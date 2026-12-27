---
type: concept
title: Approving calls
description: Calls to MCP tools a server's approve names, held until you allow or deny them in every frontend viewing the session, or they expire or are withdrawn.
covers:
  - src/orbit/agent/application/tool_call_approvals.py
  - src/orbit/agent/application/approvals.py
  - src/orbit/agent/domain/approvals.py
---

# Approving calls

A call to a tool whose server has `approve = true`, or whose name is in the server's `approve`
list (see [MCP servers](mcp-servers.md)), or whose table or a role's grant of it has a setting
Orbit doesn't know (see
[Settings Orbit doesn't know](mcp-servers.md#settings-orbit-doesnt-know); its warning ends
`Every call to github waits for your approval until this is fixed.`), is held before it goes to the server, and every frontend
viewing the session asks, in the same place as consultations past their limit (and queued with
them; see [Consultants](../planning/consultants.md)): `The coder wants to call
github__create_issue with {"title": "Flaky test"}.`, its arguments as JSON, each long value cut
short, to allow or deny, as the web app's decision card does with `a` and `d` (see
[Approvals in the web app](../web/approvals.md)). Allowed, the call goes to the server and the agent gets
its answer as usual; denied, the agent is told `The user declined github__create_issue.` and the
server never sees the call. The first answer from any frontend applies and closes the others'; a
read-only view of another session shows nothing to decide.

A call held for an hour with no frontend connected expires, declined, with the same answer to the
agent. When the agent's run ends, or you cancel the agent, while its call is held, the call is
withdrawn and answered, and the question closes; leaving the session, or orbit closing, declines
every call held. Each held call's `orbit.mcp.call` span records how it was settled and how long it
waited (see [Agent spans](../telemetry/agent-spans.md)). Calls to a server's other tools are never held.

The protocol carries held calls as `ToolCallHeld` and `ToolCallDecided`, and a frontend's answer
as `DecideToolCall` (see [Held tool calls](../protocol/held-tool-calls.md)). The
[tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.
