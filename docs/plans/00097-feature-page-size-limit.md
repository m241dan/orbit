---
type: plan
title: Page size limit requirements
status: in-progress
date: 2026-12-25
---

# Page size limit requirements

The requirements and outline for the one task left of the owner's design "Orbit: small snapshots and board updates" (`.orbit/uploads/2026-12-25-orbit-small-snapshots-and-board-updates.md`, checked against main at `1117a33d`): limiting a Snapshot's transcript and each HistoryPage by size. That design's other parts are built (board events left out of transcripts and pages, `TaskListChanged`, brief tasks); this record stands without it.

## Goal

A frontend can always connect to a session and page back through it, however large its events. Today a transcript holds the session's last 500 shown events and a page up to its `limit`, whatever their size, so a run of large events can make a Snapshot or HistoryPage pass the 64 MiB message limit and close every connection with code 1009.

## Definition of done

- No `Snapshot` transcript or `HistoryPage` holds a board event (built), and each holds at most 4 MiB of events unless a single event is larger.
- A page cut by size says `more`, and the next page starts where it ended, with no event missed or repeated; a role's page does the same.
- One 5 MiB event comes back alone.
- The web app pages back past a transcript shorter than 500 events.
- The default `max_message_mb` stays 64; every check passes.

## Behaviour

1. A transcript or page holds at most its count (500 for the transcript, the `History` `limit` for a page) and at most 4 MiB (4 × 1024 × 1024 bytes) of events, measured as each event's logged JSON (the `events.size` column; for events not yet written, the UTF-8 length of the encoded envelope, which is what that column stores), whichever comes first. Over 500 events only: large events can still pass the message limit.
2. Reading newest first, the page stops before the event that would take its total past the budget, but always keeps at least one event. An event exactly reaching the budget is kept. Over cutting inside the event: a cut envelope is no longer the one sent.
3. Cutting mid-turn is accepted: the frontends already page back from the oldest event they hold. Over cutting at turn boundaries: one long turn could still pass the limit.
4. A page cut by size says `more`, with its oldest event as where the next page starts, exactly as a page cut by count; a role's page likewise.
5. A single event larger than the budget comes back alone, on a page of its own, with `more` when older events remain. Splitting one event over several messages is out of scope.
6. The transcript is cut by the same rule; a frontend treats only `more`, never a short transcript or page, as the session's start.

## Data and protocol

7. No protocol change, no schema change and no migration: `limit`'s range and every message stay as they are. Over a new `History` field: the server decides the budget.
8. Events already logged, whole-board ones included, stay as they are.

## Decided for you

9. The budget is one constant, `PAGE_BYTES = 4 * 1024 * 1024`, beside `TRANSCRIPT_LENGTH` in `src/orbit/agent/application/outbox.py`, in MiB as the project counts megabytes elsewhere. Over 4,000,000 bytes: the project's MB is 1024 × 1024.
10. The count and the budget travel together as `PageLimit(count, size)`, a frozen dataclass in `orbit.agent.domain.replay`, taken by the `EventLog` port's `read_recent_events` and `read_events_before` in place of their `limit: int`, so tests can use small budgets. Over a module constant the adapter imports: tests couldn't use small budgets, and the adapter would reach into Application.
11. The rule is written once in `orbit.agent.domain.replay`: `measure_event` gives an envelope's logged size, and `keep_newest` replaces `latest`. The SQLite log stops reading rows at the budget, from the `events.size` column, rather than loading them all and cutting.

## How it will be built

1. Write this record.
2. Limit transcripts and history pages to 4 MiB: `PageLimit`, `measure_event` and `keep_newest` in `orbit.agent.domain.replay`; `PAGE_BYTES` in `outbox.py`; the `EventLog` port, the SQLite log (`read_recent_events`, `_read_shown_before`, `_read_role_before`), `LogWriter.read_recent_events` and `join_page` apply the budget; docs `history.md`, `handshake.md`, `event-log.md`.
3. Pin the web app's paging back past a short transcript, and mark this record done.

## Out of scope

- Splitting one message over several frames, or compressing messages.
- Changing `max_message_mb`'s default, or what the server does with a message over it (a single event over the message limit still closes the connection with 1009).
- Paging the task list, rewriting logged events, and the design's owner-only and live-session checks.
