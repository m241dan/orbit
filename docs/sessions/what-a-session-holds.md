---
type: concept
title: What a session holds
description: The work in progress a session keeps, its saved record and that record's format versions.
covers:
  - src/orbit/agent/domain/sessions.py
  - src/orbit/agent/application/keeper.py
  - src/orbit/agent/external/sqlite_store.py
---

# What a session holds

A session is what orbit is working on, kept so that quitting orbit, or a crash, doesn't lose it,
and so that you can keep several lines of work apart and switch between them: its task list, its
review batches and rounds (see [Batches and rounds](../reviews/batches.md)), the planner's conversation,
the planner's model and new tasks' workspace level and web access, the depth picked for the
planner, if one was (see [How deep the planner asks](../planning/depth.md)), what its agents
have spent, and its name and when it was created and last active. The count of commits towards the next super
review isn't a session's: it belongs to the repository, kept in the store beside its sessions, and
carries on across sessions and restarts.

## The record

A session is one JSON record (`SessionRecord`, in `orbit.agent.domain.sessions`):

- its id, its name, and when it was created and last active;
- the task list, each task with its status, settings and usage, what came of merging its
  work last it was merged, its `merge` (version 39; an older record's tasks say none), the tasks
  a review task reviewed, the findings it reported, the commit it landed as and when it and its
  verification started and ended (version 40; an older record's tasks say none), and the
  highest id handed out to a task, so that the id of a task removed, or dropped as the session
  opens, isn't handed out again (version 32; an older record's is the highest among its saved
  tasks);
- the review lane's state: the review jobs it queued, their batches and rounds, the named set
  whose report a job reviews, if it reviews one (version 27; an older record's review none), and,
  for each review with more than one task or a finding role's, while its batch is open, which of
  its tasks are lenses, which are merge passes and which have ended, the findings they reported
  with their outcomes and the task each was reported in (version 41; an older record's were
  reported in none), and whether `reviews_finished` was raised for it, so it fans in once after a
  restart, with the severity each task a merge pass filed was filed at;
- the verified work waiting in the coder's checkout while merges are held, in the order it lands:
  each task as it ended and how many commits it made, with their subjects, which find its commits
  after a rebase, so it lands, and is reviewed, once no hold is left, after a restart too, and a
  switch leaves it with the session it belongs to;
- the paired work parked off the coder's tree until its pairs pass their integration checks, in
  the order it parked: each side's task, its pair, the task as it ended, the parked commits'
  start, tip and subjects, the base it parked on and the ref it's kept on, so it parks again
  after a restart or a switch back (version 44; an older record has none; see
  [Paired tasks](../habitats/pairs.md#the-hold));
- the task waiting for the habitat, if one is: its id, its needs, how often it
  asked, the habitat's slice digest and when it was last proven as it last asked, and whether
  it's paused or rerunning, so a restart is paused for it again (version 42; version 43 adds when
  the habitat was proven, an older wait having none; an older record has none; see
  [Habitat needs](../habitats/needs.md));
- each conversational role's conversation, the planner's and any other's, as the runtime it ran
  on and the handle that runtime carries it on by, so its next prompt resumes that conversation;
  one from another runtime than its role now runs on isn't resumed, and messages to that role are
  refused until it's reset;
- each conversational role's model, workspace level, web access and effort, the planner's also
  new tasks';
- the copy each conversational role works in, if it works in one, with when its conversation
  last took a turn there (`copies`, version 12; an older record has none);
- the consultations pending, each with its number, the role asking, the role asked, the message's
  title and why it's interrupted as the session opens again (`consultations`, version 13), and
  the number of the last consultation asked, so a number isn't handed out twice
  (`last_consultation`, version 17; an older record asked none);
- the number of the last agent's call held for approval (`last_tool_call`, version 29; an older
  record held none);
- the depth picked for the planner, if one was, which it asks at over its role's (version 33; an
  older record picks none; from version 36 it may be `autonomous`, and from version 37 `auto`,
  so an older orbit refuses the record as newer than it reads);
- the notes the planner is still to hear, and what it has heard of its depth: the depth it was
  last prompted at and the note of a change from it among those notes that no prompt has carried
  yet, if there's one, so a restore reads which note that is rather than telling it by its wording
  (version 35; an older record's is the last of its notes worded as a change of depth, found once
  as it's read, and without one the depth it heard isn't known, so a restored conversation takes
  the depth in effect as the one it heard);
- at the `auto` depth, where its goal stands (version 38; an older record has none, as if no goal
  were set): how many phases finished and how many of them in a row toward the cap, the tasks the
  next wake-up waits for, the summary the planner marked the goal done with, if it did, and the
  drafts of planner turns a limit or an outage cut off, with the summary one of them held. A
  session with no goal saves none. The waits to carry on aren't saved, as runs' aren't; see [The
  auto depth](../planning/auto-depth.md#switching-sessions-and-quitting);
- what its agents have spent in all, the planner and tasks since removed included (`spent`,
  version 2), the same by role (`role_spent`, version 11), and what each role caused the
  consultants it asked to spend, by asker then consultant (`caused_spent`, version 14); an older
  record's are none.

From version 34, the store keeps the record's tasks apart from the rest of it, each in a row of
its own in the `session_tasks` table, at its place in run order; an older record holds its tasks
itself until it's next saved.

The conversation window's transcript isn't in the record: every event of a session is kept in the
store's event log instead (see [The conversation a session keeps](event-log.md)). Nor does the
record hold the count of commits towards the next super review, the commit the last one reviewed,
or how many super reviews there have been and which one last sampled each file, nor the knowledge
reviews' commits and concept rotation, which belong to the repository and are kept in the store's `reviews` table, one row per workspace, or anything
from `.orbit/config.toml`, which is read at startup as before.

## Format versions

Each record carries a format version, 44 as orbit writes it now (`FORMAT_VERSION`). Older versions
are upgraded as they're read, each whose record changes by its step in `_MIGRATIONS` in
`orbit.agent.domain.sessions`, whose comment tells what every version added. This lists only the early ones (version 2 added what
the session spent, version 3 dropped the review planner's rounds, version 4 added why each task
ended badly, version 5 the tasks each review reviews, version 6 the titles the review planner has
suggested, version 7 the notes the planner is still to hear, version 8 the effort in the session's
and its tasks' settings, which a record of an older version reads as unset, version 9 the
conversation and settings of each conversational role, which an older record reads as the
planner's, version 10 the runtime each conversation ran on, which an older record reads as
`claude`, and version 11 the credits in what the session and its tasks spent, which an older record
reads as none). A record of a newer version than orbit writes, or one that isn't valid JSON or
doesn't fit the record, is unreadable. Records are kept as raw JSON text in their `sessions` row,
so an unreadable one stays as it was: it is listed with the reason, can be deleted, and is never
opened, renamed or overwritten.

## Where it's built

The domain module holds the rules (the record and its format, summaries, when a session may be
opened, renamed or deleted, crash recovery) without I/O. The application's `SessionKeeper` decides
when to save and drives switches through the `SessionStore` port, and `SqliteStore` in
`sqlite_store` is the adapter, with `sqlite_schema` to create, migrate and open the database,
`sqlite_log` for the event log's statements, `sqlite_backup` to back it up, `session_locks` for
the locks and `session_import` to import an older orbit's files once; `session_files` only names
those files. The TUI's `orbit.tui.view.sessions` holds the list's presentation rules, and
`orbit.tui.sessions` the modal.
