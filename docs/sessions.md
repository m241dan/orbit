---
type: concept
title: Saved sessions
description: How orbit keeps the work in progress so you can come back to it.
---

# Saved sessions

How orbit keeps the work in progress so you can come back to it, and what is deliberately left for
later. README's [Sessions](../README.md#sessions) section says how to use them.

## Goal

Quitting orbit, or a crash, shouldn't lose what you were working on, and you should be able to keep
several lines of work apart and switch between them.

## What a session holds

A session is one JSON record (`SessionRecord`, in `orbit.agent.domain.sessions`):

- its id, its name, and when it was created and last active;
- the task list, each task with its status, settings and usage, and the highest id handed out to
  a task, so that the id of a task removed, or dropped as the session opens, isn't handed out
  again (version 32; an older record's is the highest among its saved tasks);
- the review lane's state: the review jobs it queued, their batches and rounds, the named set
  whose report a job reviews, if it reviews one (version 27; an older record's review none), and, for each
  review with more than one task or a finding role's, while its batch is open, which of its tasks
  are lenses, which are merge passes and which have ended, the findings they reported with their
  outcomes and whether `reviews_finished` was raised for it, so it fans in once after a restart,
  with the severity each task a merge pass filed was filed at;
- the verified work waiting in the coder's worktree while merges are held, in the order it lands:
  each task as it ended and how many commits it made, with their subjects, which find its commits
  after a rebase, so it lands, and is reviewed, once no hold is left, after a restart too, and a
  switch leaves it with the session it belongs to;
- each conversational role's conversation, the planner's and any other's, as the runtime it ran
  on and the handle that runtime carries it on by, so its next prompt resumes that conversation;
  one from another runtime than its role now runs on isn't resumed, and messages to that role are
  refused until it's reset;
- each conversational role's model, tool access and effort, the planner's also new tasks'.
- the depth picked for the planner, if one was, which it asks at over its role's (version 33;
  an older record picks none).

From version 34, the store keeps the record's tasks apart from the rest of it, each in a row of
its own in the `session_tasks` table, at its place in run order; an older record holds its tasks
itself until it's next saved.

The conversation window's transcript isn't in the record: every event of a session is kept in the
store's event log instead, and a reopened session shows its last 500 events, paging back to its
start, or, once the log was trimmed, to the line "Older events were removed (session_log_mb)" (see
README's [Sessions](../README.md#sessions)). Proposals of checks an older orbit logged
(`checks_proposed` and `proposal_decided`, from before version 31) are skipped as the log is read.
Nor does the record hold the count of commits towards
the next super review, the commit the last one reviewed, or how many super reviews there have been
and which one last sampled each file, which belong to the repository and are kept in the store's
`reviews` table, one row per workspace, or anything from `.orbit/config.toml`, which is read at
startup as before.

## Design

- **Where.** `SqliteStore` keeps them in `orbit.db` in the state directory: `--state-dir`, else
  `$ORBIT_STATE_DIR`, else `$XDG_STATE_HOME/orbit`, else `~/.local/state/orbit`. One database
  serves every repository, with each session keyed by its workspace, so the checkout never sees
  them. Sessions an older orbit saved as files are imported once, at startup (see README's
  [Where orbit keeps things](../README.md#where-orbit-keeps-things)).
- **Writes.** Each save is one SQLite transaction, so a crash leaves the old record or the new one,
  never half of either. One connection serves the database, in WAL mode, owned by a single thread
  that runs every call. Saves run one at a time, the newest last, and only when something changed.
  A turn's usage alone isn't saved: it's saved with its task's next change, such as its status's
  or its end, or with any other change to the session (version 30), so that a turn costs the
  same however long the task list grows; a crash loses at most what a running task's turns cost
  since its last change. A save writes the record without its tasks, and the rows of only the
  tasks added, changed, moved or taken off since the last save, which the task list keeps track
  of (version 34), so saving a change to one task costs the same however many tasks the session
  has had; a task only moved, as a task added or taken off before it moves it, has just its
  position written. A session's first save, as when it's opened or started, writes every task's
  row.
  A failed write to the store, whether the record, the event log or the review count, halts the
  session rather than carrying on: events that couldn't be saved are parked in a fallback file
  until "Try again" (`ResumeStorage`) succeeds and appends them to the log (see README's
  [Storage failures](../README.md#storage-failures)).
- **When.** A session is saved after every change, but only once it's used: once it has a task
  or you prompt the planner. Starting orbit and quitting leaves nothing behind.
- **Format.** Each record carries a format version. Older versions are upgraded as they're read
  (version 2 added what the session spent, version 3 dropped the review planner's rounds,
  version 4 added why each task ended badly, version 5 the tasks each review reviews,
  version 6 the titles the review planner has suggested, version 7 the notes the planner is
  still to hear, version 8 the effort in the session's and its tasks' settings, which a
  record of an older version reads as unset, version 9 the conversation and settings of each
  conversational role, which an older record reads as the planner's, version 10 the runtime
  each conversation ran on, which an older record reads as `claude`, and version 11 the credits
  in what the session and its tasks spent, which an older record reads as none); a newer one, or a record
  that isn't
  valid JSON or doesn't fit the record, is unreadable. Records are kept as raw JSON text in their `sessions`
  row, so an unreadable one stays as it was: it is listed with the reason, can be deleted, and is
  never opened, renamed or overwritten.
- **Lifetime.** Sessions are kept until you delete one; no session is pruned, but a session's
  event log is trimmed of its oldest events once it grows past `session_log_mb` (see
  [Where orbit keeps things](../README.md#where-orbit-keeps-things)). Deleting removes the record,
  its event log and its lock, not Claude's own conversation files.
- **Locks.** An orbit locks a session from its first save until it closes or switches away, with
  an exclusive `flock` on `<state dir>/locks/<workspace id>/<session id>.lock`, so two orbits can't
  both take it. Another orbit lists the session as open elsewhere and won't open, rename or delete
  it. The kernel drops the lock when its process ends, so a crash leaves no stale lock. Renaming or
  deleting a session that isn't open takes its lock for as long as that takes.
- **Switching.** The session picker, at startup and on `ctrl+p`, opens a saved session or starts a
  new one. Switching
  is refused while tasks run, a review runs or a conversational role answers, so nothing is running when the
  session's contents are replaced; the refusal says what runs, naming the roles answering (`Can't
  switch: the architect is answering. Press ctrl+x to stop it.`). Opening a session never starts work. Drafts orbit added before
  you picked at startup carry over into the session you pick, and the session they were added to
  is then deleted.
- **Crash recovery.** Tasks saved as running or verifying come back cancelled, so the next run
  picks them up again, and orbit says how many. An interrupted review ends as a cancelled one
  does: if its batch is then due a review, one is queued for the next run.
- **Reviews from before the lens reviewers.** Version 26 is the first whose reviews are the lens
  reviewers' and the merge pass's. Upgrading an older record cancels each review it had still to
  start, as their prompts are for the reviewer as it was (`Cancelled: queued for the reviewer
  before lens reviewers`); the session opened ends them as if they suggested nothing, closing
  their batches, and orbit names the commits they leave unreviewed (`Reviews queued before lens
  reviewers were cancelled; unreviewed: 1a2b3c4.`). A review that was running is interrupted, as
  above, and one that ended is left as it was.
- **Settings.** A session's saved model, tool access and effort, each conversational role's, come
  back when it opens, except those given on the command line with `--model` or `--tools`, which
  hold for the whole run; a role with none saved starts with those given.
- **Layers.** The domain module holds the rules (the record and its format, summaries, when a
  session may be opened, renamed or deleted, crash recovery) without I/O. The application's
  `SessionKeeper` decides when to save and drives switches through the `SessionStore` port, and
  `SqliteStore` in `sqlite_store` is the adapter, with `sqlite_schema` to create, migrate and
  open the database, `sqlite_log` for the events' log's statements, `sqlite_backup` to back it up, `session_locks` for the locks and
  `session_import` to import an older orbit's files once; `session_files` only names those
  files. The TUI's `orbit.tui.view.sessions`
  holds the list's presentation rules, and `orbit.tui.sessions` the modal.

## Deferred (to do later)

- **Copying tasks between sessions**, such as moving unfinished work into a new session.
- **Two orbits running tasks at once in one repository.** Locks protect sessions only. Every orbit
  on a repository shares the coder's worktree, `.git/orbit/coder`, and its branch `orbit/coder`, so
  two orbits running tasks at the same time, even in different sessions, would work in the same
  tree. Making that safe needs a lock on the worktree, or a worktree per orbit.
