---
type: concept
title: Approvals in the web app
description: The web app's modal asking about consultations held past their asker's hourly limit and agents' MCP tool calls held for approval, in the TUI's words, with its a/h/d keys and buttons, queued one at a time, and closed by another frontend's decision, an expiry or a withdrawal.
covers:
  - web/src/view/approvals.ts
  - web/src/control/approval-keys.ts
  - web/src/ui/ApprovalModal.tsx
---

# Approvals in the web app

The web app asks about what waits for your approval as the TUI does (see
[Consultants](../planning/consultants.md) and [Approving calls](../runtimes/approving-calls.md)),
in a modal over the page, with the TUI's wording and choices (`web/src/view/approvals.ts`,
ported from `orbit.tui.view.approvals`):

- A consultation held past its asker's hourly limit (`ApprovalRequested`), titled
  `Consultation past the hourly limit`: `The planner wants to ask the experimenter: 'Check X'. It
  has asked 6 times this hour.`, with **a** Allow, **h** Allow for the rest of the hour and **d**
  Deny.
- An agent's call to an MCP tool its server holds (`ToolCallHeld`), titled `Tool call waiting for
  approval`: `The coder wants to call github__create_issue with {"title": "Flaky test"}.`, its
  arguments as JSON spaced as the TUI's, each value longer than 60 characters cut short with `…`,
  with **a** Allow and **d** Deny.

Each choice is a button, by its key and label, and its key decides it too; `esc` doesn't answer,
as the request waits for one. The modal takes the focus as it opens, so its keys work even if you
were typing, and no button is focused, so a stray `enter` decides nothing. While it shows, only
its keys are bound, over a confirm or any other modal (see [The web app's keys](keys.md)).

Deciding closes the modal and sends `DecideApproval(consultation, decision)` or
`DecideToolCall(call, decision)` (see [Consultations](../protocol/consultations.md) and
[Held tool calls](../protocol/held-tool-calls.md)); a call is allowed only by **a**. The first
decision from any frontend applies; a refusal of yours, such as `unknown` for one another frontend
decided first, says nothing.

## Queued and settled

Several held at once are asked about one at a time, in the order they were held, each once: the
next shows as the one shown is decided or settled (`queueHeld`, `followHeld` and `dropHeld`, the
queue the app's state keeps as `held`, in `web/src/state/app.ts`). Every tab of the app viewing the
session asks; `ApprovalDecided` or `ToolCallDecided`, whether another frontend decided, the request
expired or the agent's call was withdrawn, closes it here too, or drops it from those waiting,
without a note, as the TUI does. Only the session viewed's requests and decisions count.
Once the app views no session, as when the `Catalog` stops listing the workspace it was on,
every request held goes, since nothing more about them will come, and the workspace picker
opens without one asked about over it. A `Catalog` still listing the session viewed, as when
another workspace is added or a session renamed, keeps every request held, and the one shown
stays asked about.

On joining a session, its Snapshot's `approvals` and `tool_calls` are asked about, consultations
first; a Snapshot that no longer holds the one shown closes it, and one that still does keeps it
shown.
