---
type: concept
title: Saving sessions
description: Where, when and how orbit saves the open session, and how long sessions are kept.
covers:
  - src/orbit/agent/application/keeper.py
  - src/orbit/agent/external/sqlite_store.py
  - src/orbit/agent/external/sqlite_schema.py
---

# Saving sessions

Orbit saves the open session after every change to its store, a SQLite database in the state
directory (see [The SQLite store](../storage/sqlite-store.md)), where each
repository has its own sessions. Each save is one transaction, so a crash or `ctrl+c` leaves the
last save whole. What an agent's turn cost is saved with its task's next change, such as its end,
rather than at once, so a crash can lose what a running task's latest turns cost. A new session is
saved once you add a task or prompt the planner; quitting before that leaves nothing behind.
Sessions are kept until you delete them: orbit never prunes them, and never overwrites a saved
session it can't read.

## Where

`SqliteStore` keeps them in `orbit.db` in the state directory: `--state-dir`, else
`$ORBIT_STATE_DIR`, else `$XDG_STATE_HOME/orbit`, else `~/.local/state/orbit`. One database serves
every repository, with each session keyed by its workspace, so the checkout never sees them.
Sessions an older orbit saved as files, in a `sessions` folder in orbit's directory, are left
alone and never read.

## Writes

Each save is one SQLite transaction, so a crash leaves the old record or the new one, never half
of either. One connection serves the database, in WAL mode, owned by a single thread that runs
every call. Saves run one at a time, the newest last, and only when something changed.

A turn's usage alone isn't saved: it's saved with its task's next change, such as its status's or
its end, or with any other change to the session (version 30), so that a turn costs the same
however long the task list grows; a crash loses at most what a running task's turns cost since its
last change.

A save writes the record without its tasks, and the rows of only the tasks added, changed, moved
or taken off since the last save, which the task list keeps track of (version 34), so saving a
change to one task costs the same however many tasks the session has had; a task only moved, as a
task added or taken off before it moves it, has just its position written. A session's first
save, as when it's opened or started, writes every task's row.

A failed write to the store, whether the event log, the record, the review count, the turns'
usage, the record moves, the merge holds, the schedules' last-fired times or a finding proof,
halts the session
rather than carrying on: events that couldn't be saved are parked in a fallback file until "Try again" (`ResumeStorage`) succeeds and appends them to the log (see
[Storage failures](../storage/storage-failures.md)).

## When

A session is saved after every change, but only once it's used: once it has a task or you prompt
the planner. Starting orbit and quitting leaves nothing behind.

## Lifetime

Sessions are kept until you delete one; no session is pruned, and each keeps its whole
conversation, unless you set `session_log_mb`: its event log is then trimmed of its oldest events
once it grows past that (see [How much the store keeps](../storage/storage-settings.md)). Deleting removes the record,
its event log, its [finding proofs](../reviews/proofs.md#where-proofs-are-kept) and
[findings' details](../reviews/proofs.md#whats-kept-of-a-finding-and-shown), its [hidden scenarios](../verification/scenarios.md) with their [histories](../verification/scenarios.md#history) and its lock, not Claude's own conversation files.

The [SQLite store plan](../plans/00006-feature-sqlite-store.md) records why sessions moved into
one store per user.
