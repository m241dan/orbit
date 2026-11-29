---
type: concept
title: Paging through history
description: History and the HistoryPage that answers it, for reading a session's logged events further back than the Snapshot's transcript.
covers:
  - src/orbit/agent/application/history.py
---

# Paging through history

The Snapshot's transcript holds a session's last 500 events (see [The handshake](handshake.md));
`History` reads further back. `History(session, before_seq, limit)` asks for the session's logged
events before `before_seq`, such as the oldest `seq` the frontend shows: the latest `limit` of
them, 200 unless given, and from 1 to 500. The backend answers with a `HistoryPage` and then
`CommandAccepted`. The page holds the `session`, its `events`, oldest first, in the envelopes
they were sent in, and `more`, whether older events remain, to ask for with the oldest `seq` of
this page; `trimmed`, on the page with no more before it, says whether older events were removed
from the log because the session's log grew past `session_log_mb`, and is false on every other
page. A `History` for a session that isn't this workspace's is refused with `unknown`, and one
whose log can't be read, such as while the database stays locked, is refused with `internal`,
naming the database and the error, so the frontend can ask again; without a store, the page is
empty and `more` is false. Neither the transcript nor a page holds the events no frontend shows,
`HIDDEN_EVENT_TYPES` such as `ReasoningMessage`, derived from `HiddenEvent` in `orbit.protocol`
where both frontends and the backend read it, nor counts them against its limit, and `more`
is false when only such events remain earlier. The TUI asks for the page before the oldest event it shows when the
cursor moves up past the top of the conversation, one request at a time.
