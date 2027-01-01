---
type: concept
title: Read-only views
description: What a connection viewing a saved session that isn't the open one gets, which commands work there, and deleting a session others view.
covers:
  - src/orbit/agent/application/views.py
  - src/orbit/agent/application/switcher.py
  - src/orbit/agent/application/workspace_host.py
---

# Read-only views

Attaching to a saved session that isn't the open one (see [Attaching](attaching.md)) gives a
read-only view. Its `Snapshot` comes from the session's saved record and its last logged events:
`active` false, its saved settings (`role_settings` holding those of each role it saved settings
for) and tasks, its `transcript`, its hidden scenarios read from the store (see
[Scenarios on the wire](scenarios.md)), nothing busy or running, no steps or review, and
`open_session` naming the open session. Nothing runs in a viewed session, and it publishes no
events while it isn't the open one. On a view, `History`, `ShowTask`, `RenameSession`, `DeleteSession`,
`Attach`, `ActivateSession` and `NewSession` work as usual, as does `ResumeStorage`, since a
storage halt is the workspace's rather than the session's, and the report commands, as reports
are the workspace's (see [Reports](reports.md)), `ShowScenario`, answered with the viewed
session's scenario from the store (see
[Showing a scenario](scenarios.md#showing-a-scenario)), and `ShowFinding`, answered with the
viewed session's finding from the store (see [Showing a finding](tasks.md#showing-a-finding));
every other command is refused with
`not_active`, its message naming the viewed session and the open one, such as `Session 'old
work' isn't the active session; 'today' is. Activate it to work in it.` The answers to a viewing
connection's commands reach it alone.

A session another connection views can't be deleted: `DeleteSession` is refused with `busy`,
its message saying how many connections view it, such as `Can't delete "old work": 1 other
frontend views it.` A connection can delete the session it views itself: once the session is
deleted, every connection still attached to it, the one deleting it or one that attached while
it was being deleted, views the open session again and gets the open session's live `Snapshot`,
to it alone, as `Attach` does; a `SessionStateChanged` reports the deleted session with no
viewers. The delete's `CommandAccepted` follows.
