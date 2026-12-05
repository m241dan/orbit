---
type: concept
title: Storage failures
description: How a failed write to the store halts the session, what the explanation says, and how the app shows the halt.
covers:
  - src/orbit/agent/domain/storage_halt.py
  - src/orbit/agent/application/storage_halt.py
  - src/orbit/agent/external/sqlite_errors.py
  - src/orbit/tui/storage_halt.py
  - src/orbit/tui/view/storage.py
---

# Storage failures

When a write to the store fails, whether the event log, the session record (taking its lock on
the first save included), the super review count, the turns' usage, the record moves, the merge
holds or the schedules' last-fired times, orbit halts the session instead of carrying on with work it can't record: the running
agents, the planner's turn, the reviews, the startup check and the sets' runs are cancelled, and
every command but quitting and "Try again" is refused with `storage_failed` and the same
explanation. Nothing more is written to `orbit.db` until storage is resumed (see
[Recovering unsaved events](recovering.md)).

## The explanation

The explanation, shown in the conversation as an error, says which write failed, the file it
failed on (the database, or the session's lock file when taking the lock failed) and the error
SQLite or the operating system reported, what orbit makes of it and what to do:

- a full disk needs free space;
- a read-only database or a permission error means checking the owner and mode of the state
  directory;
- a database locked beyond the busy timeout means another process holds it;
- a missing file means the state directory was moved or removed.

An error orbit doesn't recognise is said to be one. It also gives the `seq`s of the events that
weren't saved and where they went, says that what was saved is intact up to the last saved event,
and that "Try again" or restarting orbit resumes.

## In the app

The app shows the halt in a modal titled "Session stopped: storage failed" with the whole
explanation: `enter` is "Try again", which stays open until the halt lifts, then closes, or shows
the explanation again if a write still fails; `j`/`k` (or the arrow keys) scroll it and `esc`
closes it. While the session is halted, a line in red above the prompt says "Session stopped:
event log failed; see the transcript" (or "session record failed" or "review count failed",
whichever write failed), until the halt lifts. The line names only those three writes; when
another write failed, such as the turns' usage or the merge holds, it says "Session stopped:
storage failed; see the transcript".

Closed, the modal opens again, with the refusal's explanation, whenever a command is refused with
`storage_failed`, such as `ctrl+r`; a session opened while halted opens it too. Quitting while the
session is halted prints the explanation to the terminal (stderr) once the app has closed.

The [event log plan](../plans/00008-feature-event-log.md) records why a failed write halts the
session rather than carrying on or exiting.
