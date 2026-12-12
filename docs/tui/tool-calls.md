---
type: concept
title: Tool calls and requests to orbit
description: How a tool call and its result, or an agent's request to orbit and orbit's reply, read as one line in the conversation.
covers:
  - src/orbit/tui/view/tool_calls.py
---

# Tool calls and requests to orbit

A tool call and its result are one entry in [the conversation](conversation.md), matched by the
call's id, naming the tool and its main argument, such as the file or command, and updated in
place: a spinner turns in front while it runs (`◜ Read src/x.py`), and once it finishes it says
what it did, ticked `✓` or, in the error colour, crossed `✗`. A call still running when its turn
ends shows `→ Read src/x.py ⊘ no result`.

What a finished call says:

- A read counts its lines (`→ Read src/x.py ✓ 12 lines`).
- An edit counts the lines it adds and removes, leaving out unchanged ones (`✓ +3 −1`, summed over
  a MultiEdit's edits), and a write the lines it wrote (`✓ +40`).
- A command is ticked alone (`✓`) and, if it fails, shows its exit code (`✗ exit 1`, or `✗`
  without one).
- A Grep or Glob counts its matches (`✓ 4 matches`, `✓ 1 match`, `✓ 0 matches` when it finds
  nothing).
- Any other tool, any other failure, and a call whose arguments don't fit count the output's lines
  (`✓ 5 lines`, `✗ 1 line`).

A call to one of orbit's own tools is named by orbit's name for it and its first text argument,
`summary`, `title`, `note`, `reason` or `name` (`◜ complete_task Add a flag`), whatever the agent's
runtime calls the tool: the backend marks its `ToolCallStarted` with `orbit_tool`, so Kiro's
`@orbit/complete_task` reads as Claude's `mcp__orbit__complete_task` does. A start without
`orbit_tool`, one an older orbit sent or a session logged before starts carried it, is taken for
orbit's when its name has Claude's `mcp__orbit__` prefix. The web app's
`web/src/view/toolCalls.ts` reads it the same way.

An agent's request to orbit and orbit's reply are one line too, matched by the request's id, naming
the agent, orbit's tool and its main argument, and updated in place: a spinner turns in front while
the agent waits (`◜ agent-3 → orbit complete_task Add a flag`), then the reply's first line follows,
clipped to about 60 characters, ticked (`agent-3 → orbit complete_task Add a flag ✓ All checks
passed.`) or, in the error colour, crossed (`✗ No task assigned.`). A request still waiting when its
agent exits shows `⊘ no reply`, muted. A reply to no request shown gets an entry of its own
(`orbit → agent-3: …`).

Neither line can be expanded inline; `enter` on one shows its details in
[the detail pane](detail-pane.md).
