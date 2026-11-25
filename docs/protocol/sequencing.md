---
type: concept
title: Sequencing and reconnecting
description: The order events arrive in, the point a Snapshot is current to, and when a reconnecting frontend is replayed what it missed rather than sent a fresh Snapshot.
covers:
  - src/orbit/agent/domain/replay.py
  - src/orbit/agent/application/outbox.py
---

# Sequencing and reconnecting

Events arrive in `seq` order (see [Envelopes](envelopes.md)). The Snapshot's own envelope `seq`
is the point it's current to: it includes the effect of every event before it, and every later
event applies on top of it.

A reconnecting frontend sends the last `seq` it saw as `Hello`'s `since` (see
[The handshake](handshake.md)). Orbit replays what it missed when the open session's logged
events are all it missed: the last logged event at or before `since` belongs to the open session
(it has one there, newer than every other session's), every logged event with a `seq` after
`since` belongs to the open session, and `since` is no older than that session's oldest kept
event (`since` is at least that event's `seq` minus one). Events still waiting to be written
count as logged. Then, once the connection attaches to the open session, its events after
`since` are sent, oldest first and in their original envelopes, `seq` and all, with no
`Snapshot`; the latest usage, the one-off notices and the rest of the greeting follow, then live
events. Events no session owns, such as usage, aren't logged, so aren't replayed.

Otherwise, or when the connection attaches to another session, orbit sends a fresh Snapshot, as
if `since` weren't given, and the frontend replaces its state from it: when another session's
events came after `since` (the user switched sessions), when the open session has no event at or
before `since` newer than every other session's (the frontend's state is of another session, as
when a new orbit opens a new or other session), when `since` is older than what's kept, when it's
ahead of the last event orbit stamped, or when orbit keeps no event log. A session's events that
were deleted, as when an unsaved session is left or a session is deleted, count as another
session's: a frontend that last saw them gets a fresh Snapshot. Events trimmed from a session's
log because it grew past `session_log_mb` are the session's own, not another's: a `since` among
them is just older than what's kept (see
[seq reuse and forgotten replay](../plans/00014-bugfix-seq-reuse-and-forgotten-replay.md)).
