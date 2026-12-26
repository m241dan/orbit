---
type: concept
title: Storage failures
description: How a failed write to the store halts the session, what the explanation says, and where the web app shows the halt.
covers:
  - src/orbit/agent/domain/storage_halt.py
  - src/orbit/agent/application/storage_halt.py
  - src/orbit/agent/application/kept_value.py
  - src/orbit/agent/external/sqlite_errors.py
---

# Storage failures

When a write to the store fails, whether the event log, the session record (taking its lock on
the first save included), the super review count, the turns' usage, the record moves, the merge
holds, the schedules' last-fired times, a confirmed finding proof or the task filed to fix its
finding, orbit halts the session instead of carrying on with work it can't record: the running
agents, the planner's turn, the reviews and the sets' runs are cancelled, and
every command the halted workspace handles but `ResumeStorage`, a frontend's "Try again", is
refused with `storage_failed` and the same explanation. A connection's first `Attach` to that
workspace, or one moving it there from another, joins it without the check; a later `Attach`
while attached there, such as a session switch, is refused like the rest. Commands the control
plane handles itself, `AddWorkspace`, `RemoveWorkspace`, `Watch`, `ListDirectory`,
`BuildHabitat`, `ConfirmHabitat`, `EditContract` and the batch commands, are never refused for
the halt. Nothing more is written to `orbit.db` until storage is resumed (see
[Recovering unsaved events](recovering.md)). A finding proof that failed to save isn't retried:
its prover is told so, its finding stays `pending`, and the prover may attach the proof again (see
[Provers](../reviews/provers.md#attaching-a-proof)). A proof that couldn't be given the task
filed to fix its finding is: the task stays filed, and resuming gives the proof its task before
work starts again (see [Finding proofs](../reviews/proofs.md#carried-by-the-fix-task)).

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

## In the web app

The web app shows the halt in a modal titled `Session stopped: storage failed` with the whole
explanation, whose `Try again` sends `ResumeStorage`, and in a red banner over the composer
naming the write that failed, until the halt lifts; a command refused with `storage_failed`, or
a session opened while halted, opens the modal again (see
[Storage halts in the web app](../web/storage-halt.md)).

The [event log plan](../plans/00008-feature-event-log.md) records why a failed write halts the
session rather than carrying on or exiting.
