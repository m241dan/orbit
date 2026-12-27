---
type: concept
title: Activation
description: ActivateSession and NewSession, which make a session the workspace's open one, and what every connection gets as they do.
covers:
  - src/orbit/agent/application/switcher.py
  - src/orbit/agent/application/workspace_host.py
---

# Activation

`ActivateSession(session)` makes the saved session `session` the workspace's open one, the one
that runs work: its tasks, review state, planner conversation and settings replace the open
session's, what was running when it was saved is marked interrupted, and nothing runs until
asked, but for the repair task a restored appeal still waits on (see
[Appeals](../reviews/appeals.md#saved-with-the-session)). It's refused with `busy` unless the open session is idle, its message naming what runs,
such as `Can't switch: tasks are running. Press ctrl+s to stop them.`; with `unknown`,
`invalid` or `locked` for a session there's none of, one that can't be read, or one another
orbit has open. Activating the open session attaches to it, as `Attach` does (see
[Attaching](attaching.md)).

The activating connection then views the session activated, live, and gets its `Catalog` and
`Snapshot`, then `CommandAccepted`. Every other connection keeps viewing what it viewed: those
that viewed the session left keep it as a read-only view (see
[Read-only views](read-only-views.md)) and get a fresh `Snapshot` of it, with `active` false and
`open_session` naming the session activated, and those attached to the session activated get its
`Snapshot`, now live. A session left that was never saved has nothing to view, so its viewers view
the session activated instead, live, and get its `Catalog`, which no longer lists the session
left, and its `Snapshot`. `SessionStateChanged` follows for both sessions (see
[Session state](session-state.md)).

`NewSession(name)` creates a session, `name`d so or by the time it started, and activates it in
the same way, under the same rule; the creating connection views it.
