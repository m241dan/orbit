---
type: concept
title: Attaching
description: How a connection views one session of the workspace it's attached to, moves to another workspace, and attaches again as it reconnects.
covers:
  - src/orbit/agent/application/connection.py
  - src/orbit/agent/application/views.py
  - src/orbit/agent/application/workspace_host.py
  - src/orbit/client/session.py
---

# Attaching

A connection views one session at a time, of the workspace it's attached to. Its first
`Attach(workspace, session)` attaches it to the workspace `workspace` and views the session
`session` there, answered as [The handshake](handshake.md) says; a later one views another
session of that workspace, answered with that session's `Snapshot`, then `CommandAccepted`. An
`Attach` for a workspace that isn't served, or a session there's none of, is refused with
`unknown`, a session deleted since orbit started included, and one for a saved session that
can't be read with `invalid`; one sent while the saved sessions can't be listed is accepted and
changes nothing, the failure reported once as an `internal` error. One for another
workspace served moves the connection there: it leaves the workspace it was attached to, whose
sessions' `viewers` count it no longer, and is answered as a first `Attach` is, with that
workspace's `Snapshot` and one-off notices; if the session is refused, the connection is
attached to no workspace, as before its first `Attach`. A connection viewing
the open session keeps viewing it, whichever that is, until another session is activated in its
place. From then on the connection gets the events
of the session it views, its workspace's events that belong to no session, the control plane's
own (the types in `CONTROL_PLANE_EVENTS`: its `Welcome`, the `Catalog`s, `UsageChanged`,
`WorkspaceCloning`, `BatchChanged`, `BatchDeleted`, `BatchFinished`, and, while it watches the control-plane stream, `AgentsChanged` and
`UsageTotals`, and its own `DirectoryListing`s), and the answers to its own commands; another
session's events don't reach it, nor do another workspace's. `Attach` with the open session's id
views the open session again, live.

Every `Snapshot` says which session is the workspace's open one, the one that runs work:
`active` is true for that session, `open_session` gives its `id` and `name`, and `viewers`
counts the connections viewing the session snapshotted, the one asking included. Attaching to a
saved session that isn't the open one gives a read-only view (see
[Read-only views](read-only-views.md)).

## Attaching again on reconnecting

A reconnecting `orbit.client.WebSocketSession` sends its `Hello` again and, if it had attached,
its last `Attach`: as it was while it's unanswered, so a switch the link dropped isn't lost;
otherwise for the workspace and session the last `Snapshot` it got showed, if it got one since,
so it views that session again, the one it viewed before a refused `Attach` included. Until
those are sent, it refuses other commands as not connected and doesn't report itself connected,
so none reaches the control plane before them.
