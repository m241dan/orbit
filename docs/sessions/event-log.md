---
type: concept
title: The conversation a session keeps
description: How every event of a session's conversation is kept in its event log, shown on opening and paged back through.
covers:
  - src/orbit/agent/application/outbox.py
  - src/orbit/agent/application/log_writer.py
  - src/orbit/agent/application/history.py
  - src/orbit/agent/external/sqlite_log.py
---

# The conversation a session keeps

Every event of a session's conversation is kept in the store too, as its event log. The
conversation shows where the session left off: at startup, its last 500 events, or fewer when
they pass 4 MiB, the newest always kept, your prompts, the
planner's turns and the agents' runs under their tabs as they were shown live, and the
conversation carries on from there. Switching to another session shows that session's
conversation in place of the one you left, its last 500 events, or as many as fit in 4 MiB,
likewise.

Moving up past its first entry, with the conversation activated, pages back through earlier
events, up to 200 at a time and 4 MiB a page (see
[Paging through history](../protocol/history.md)), to the session's start, or, once its log was trimmed (see
`session_log_mb` under [How much the store keeps](../storage/storage-settings.md)), to
the line "Older events were removed (session_log_mb)".

Events no frontend shows, `HIDDEN_EVENT_TYPES` in `orbit.protocol`, the `type` names of its
`HiddenEvent` classes, where both frontends and the backend read them, such as an agent's
`ReasoningMessage`, stay in the event log, count towards its size and trimming, and are sent to
telemetry, but the transcript on opening and each page of history leave them out: the 500 and
the 200 count only events shown, and a page says no more remain when only hidden ones lie earlier.
They leave out the changes of state too, `TaskListChanged`, `TasksChanged`, `TaskChanged`,
`VerificationChanged` and `BusyChanged`, which with the hidden ones are `UNREPLAYED_EVENT_TYPES`:
a frontend follows them live, and the Snapshot holds where they led. Each `TasksChanged`, which
orbits before protocol version 7 logged, is the whole task list, so a session of 1,369 tasks once
opened with 15 old copies of it, 190 MB in all; a `TaskListChanged` holds only the tasks that
changed, with the order as ids.

A page of one role's events, as the web app asks for a conversational role's tab (see [Paging
through history](../protocol/history.md)), reads the log a stretch of at most 2,000 rows at a
time, `ROLE_SCAN_ROWS` in `orbit.agent.external.sqlite_log`, each `EventLog.read_events_before`
returning a `LogPage` whose `resume_seq` says where the next read starts, so it may come back short
with more to come; a stretch with none of the role's events is followed by the next before the page is
sent, so writes to the log wait at most one stretch's reading. The stretches stop at the role's
oldest event, `PagedRole.first_seq`, the oldest of those naming it as their own, logged or still
to be written, before which none of its events can lie; a role naming no event reads no stretch.
The role's agents and its oldest event, read once per page as a `PagedRole` by
`EventLog.read_role`, come from an index of each session's events by type, so those reads touch
only the session's rows of the types naming a role. The Snapshot's
last events and the pages of history still read the log by `seq` on its primary key, as tests of
their query plans hold.

When the event log can't be read, such as while the database stays locked, the conversation opens
empty, followed by an error saying its events couldn't be read and why, so an empty conversation
isn't taken for the session's.

Deleting a session deletes its events. A new session left before it was ever saved has its events
forgotten with it, unless the session is halted by a storage failure, when they're kept to resume.
Proposals of checks an older orbit logged (`checks_proposed` and `proposal_decided`, from before
version 31) are skipped as the log is read.

The [event log plan](../plans/00008-feature-event-log.md) records how the log was designed: the
write-behind writer, replay on reconnecting, retention and storage halts.
