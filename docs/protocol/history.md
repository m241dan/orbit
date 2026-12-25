---
type: concept
title: Paging through history
description: History and the HistoryPage that answers it, for reading a session's logged events further back than the Snapshot's transcript.
covers:
  - src/orbit/agent/application/history.py
  - src/orbit/agent/domain/replay.py
  - src/orbit/agent/external/sqlite_log.py
---

# Paging through history

The Snapshot's transcript holds a session's last 500 events, or fewer when they pass 4 MiB (see
[The handshake](handshake.md)); `History` reads further back. `History(session, before_seq,
limit)` asks for the session's logged events before `before_seq`, such as the oldest `seq` the
frontend shows: the latest `limit` of them, 200 unless given, and from 1 to 500, or as many of
them as fit in 4 MiB of logged JSON, whichever is fewer, but always at least one. An event's size
is its logged JSON, the `events.size` column, or for one not yet written the UTF-8 length of its
encoded envelope, which is what that column will hold: the SQLite log stores, and the page budget
measures, the text and size `encode_event` in `orbit.agent.domain.replay` gives. Reading newest first, a page stops before
the event that would take it past `MAX_HISTORY_PAGE_BYTES` (4 × 1024 × 1024 bytes, in
`orbit.agent.application.outbox`), keeping one that reaches it exactly, so an event larger than
that comes back alone on a page of its own. A page cut by size says `more`, to ask again before
its oldest event, as one cut by `limit` does; a role's page likewise. The rule is written once,
as `take_newest` in `orbit.agent.domain.replay`, over the events' sizes newest first, and the
SQLite log stops reading rows at the first it doesn't keep rather than loading the page and
cutting it. The log hands each event it read back with its logged size, a `SizedEvent`, and
joining them with the events still to be written (`keep_newest` and `join_page`) counts each
logged one by that size, encoding only the unwritten ones it reaches; an event both logged and
still queued counts once, by its logged size. The backend answers with a `HistoryPage` and then
`CommandAccepted`. The page holds the `session`, its `events`, oldest first, in the envelopes
they were sent in, and `more`, whether older events remain, to ask for with the oldest `seq` of
this page; `trimmed`, on the page with no more before it, says whether older events were removed
from the log because the session's log grew past `session_log_mb`, and is false on every other
page. A `History` for a session that isn't this workspace's, or one deleted since orbit started,
is refused with `unknown`; one sent while the saved sessions can't be listed is accepted with no
page, the failure reported once as an `internal` error; and one
whose log can't be read, such as while the database stays locked, is refused with `internal`,
naming the database and the error, so the frontend can ask again. Neither the transcript nor a page holds the events no frontend shows,
`HIDDEN_EVENT_TYPES` such as `ReasoningMessage`, derived from `HiddenEvent` in `orbit.protocol`
where both frontends and the backend read it, nor the changes of state a Snapshot holds the outcome
of, `TaskListChanged`, `TasksChanged`, `TaskChanged`, `VerificationChanged` and `BusyChanged`; together they are
`UNREPLAYED_EVENT_TYPES`. None counts against its limit or its size, and `more` is false when only such events
remain earlier. A frontend catching up after a lost link still gets every one it missed.

The page's `tasks` are those its `TaskStarted` events start, whole, as the session's list has them
now, so a frontend showing brief tasks has their prompts (see [Tasks](tasks.md)).

`History` may name a `role`, such as `planner`, to page back through that role's events alone,
and its `HistoryPage` echoes the `role` asked for; without one, `role` is none on both and the
page holds every shown event, as an older peer's `History` asks. A role's events are each
`AgentStarted` whose `role` is it, every event whose `agent_id` is one of the agents those
started, `MessageSent` and `ConversationReset` whose `agent` is the role, and
`ConsultationAsked`, `ConsultationAnswered` and `ApprovalRequested` whose `asker` is the role.
On a role's page `limit` counts only those, `more` says whether earlier events of the role may
remain, and `trimmed`, on its page with no more before it, says whether the session's log was
trimmed, as on any page. A role's page may come back short, with fewer events than `limit`, and
`more` true: the SQLite log reads at most `ROLE_SCAN_ROWS` (2,000) rows of the log for one read
of a role's events, so a role seldom in a long log doesn't hold the database's single thread,
and the event writes waiting on it, for a pass over the whole log. The frontend asks for the
next page before the page's oldest event, as on any page. A read that finds none of the role's
events in its rows is followed by the next, from the oldest row it read, one read at a time with
the writes let in between, so a page is empty only with `more` false. The reads stop at the
role's oldest logged event, the first of those naming it as their own, since every other event of
the role is one of its agents', which follow their `AgentStarted`: a page reaching it has no
more, and a role that never spoke in the session gets an empty page with `more` false without
any of the log's rows read. The role's agents and its oldest event are read once for all of a
page's reads, from the log's index of events by type, which keeps those reads to the session's
events of the types naming a role. An agent whose `AgentStarted` was trimmed from the log can't be told to be the
role's, so its remaining events aren't on the role's pages. Which event types name a role, and
by which payload field, is written once, as `ROLE_NAMING_FIELDS` in `orbit.agent.domain.replay`:
the SQLite log builds its query's condition from it, picking a role's events with `json_extract`
over the stored envelopes, its agents' ids bound as a parameter, and the backend picks those of its events still waiting to be logged
with `select_paged_role_events`, which adds the role's agents started among those events to the
ones already logged, then picks by the same table, with `select_role_events`. The web app asks for the page before the oldest event it shows when `k` moves
past the first entry of the conversation, or it's scrolled to its top, one page at a time per
paging (see [Paging back through history](../web/conversation.md#paging-back-through-history)).
