---
type: concept
title: Recovering unsaved events
description: Where the events a halted session couldn't save go, and how Try again or a restart puts them in the log.
covers:
  - src/orbit/agent/external/fallback_files.py
  - src/orbit/agent/application/storage_resume.py
  - src/orbit/agent/application/recovery.py
  - src/orbit/agent/external/store_startup.py
---

# Recovering unsaved events

## Fallback files

The events that weren't saved when a write failed (see [Storage failures](storage-failures.md)),
and every event after them while the session is halted, go to a fallback file, one JSON envelope
per line, readable by you alone: `fallback/<workspace id>-<session id>.jsonl` in the state
directory, or, if that can't be written, `.git/orbit/fallback/<workspace id>-<session id>.jsonl`
in the repository (`.orbit/fallback/` outside git), which its worktrees share. The explanation
names the file, or says that neither place could be written.

## Try again

Once the cause is fixed, "Try again" retries the writes that failed: the session record as it is
now, taking its lock first if that failed, a saved session's rename whose save failed (dropped,
with an error, if that session was deleted or another orbit has it open since), the super review
count, the turns' usage, the record moves, the merge holds, the schedules' last-fired times and
the event log. When they work, the events in the fallback file and
those still waiting are appended to the log in `seq` order in one go, skipping any it already
holds, the fallback file is deleted and the halt is lifted: commands are accepted again, the
reviews waiting on the board start, a run the usage limit or an API outage had stopped starts again
if its wait ended meanwhile, a role whose consultations the halt cancelled hears so, in one turn,
only now, and work can carry on; a startup check the halt cancelled stays cancelled, like one you
cancelled, as does a set's run until its trigger fires again, while a set fired during the halt
runs now.

Events that reached neither the log nor a fallback file are recorded as a gap, which the
conversation, and paging back through it, shows in their place as a line such as "Events
1204–1210 weren't saved". If a write still fails, or the store still can't list, lock or read the
session a rename is retried on, the session stays halted and the explanation is given again for
the failure now.

## On restart

Restarting orbit recovers the events too. The orbit that owns the repository, once the database is
open as it starts, imports each of the workspace's fallback files, from both places, into the log
the same way, skipping events already stored, deletes it, and says in the conversation how many
events it recovered from which file, as in "Recovered 37 events from
.git/orbit/fallback/<workspace id>-<session id>.jsonl into the session's log.", counting only the
events it newly stored; a file whose events were all stored already is deleted without a word. A
file an earlier orbit left in the repository as `.git/orbit/fallback/<session id>.jsonl` is
recovered only by the workspace that has that session, and left alone by the others.

A fallback file that can't be read or imported, or whose session can't be told because the saved
sessions can't be listed, stops orbit before the app starts, with status 2 and a message naming the
file and the error, leaving the file as it was. A read-only orbit leaves the fallback files alone,
as the owner may still be writing them, and recovers them the same way once it takes the
repository over, before running the work queued; a file it can't recover then is reported as an
error and left for the next start.
