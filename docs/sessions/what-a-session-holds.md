---
type: concept
title: What a session holds
description: The work in progress a session keeps, its saved record and that record's format versions.
covers:
  - src/orbit/agent/domain/sessions.py
  - src/orbit/agent/domain/landed_fixes.py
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
  work last it was merged, its `merge`, the tasks a review task reviewed, the findings it
  reported, the commit it landed as and when it and its verification started and ended, and the
  highest id handed out to a task, so that the id of a task removed, or dropped as the session
  opens, isn't handed out again;
- the review lane's state: the review jobs it queued, their rounds and what each reviews (a
  commit and the tasks it landed for, a batch with the tasks that landed in it, those that
  ended without landing and whether its review is full or a verdict-only check, the whole codebase for a super or knowledge review, or a named set's
  report), and,
  for each review with more than one task or a finding role's, while its batch is open, which of
  its tasks are lenses, which are merge passes and which have ended, the findings they reported
  with their outcomes and the task each was reported in, and whether `reviews_finished` was
  raised for it, so it fans in once after a restart, with the severity each task a merge pass
  filed was filed at;
- the verified work waiting in the coder's checkout while merges are held, in the order it lands:
  each task as it ended and how many commits it made, with their subjects, which find its commits
  after a rebase, the `Interface changed:` lines and concerns its summary gave, and whether its
  review was booked as it was committed waiting and at which commit (`reviewed` and `booked_at`, see
  [Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)), so it lands
  once no hold is left, after a restart too, reviewed then only if it wasn't already, and a
  switch leaves it with the session it belongs to;
- the paired work parked off the coder's tree until its pairs pass their integration checks, in
  the order it parked: each side's task, its pair, the task as it ended, the parked commits'
  start, tip and subjects, the base it parked on, the ref it's kept on and the task's
  `Interface changed:` lines and concerns, so it parks again after a restart or a switch back (see [Paired tasks](../habitats/pairs.md#the-hold));
- the task waiting for the habitat, if one is: its id, its needs, how often it
  asked, the habitat's slice digest and when it was last proven as it last asked, and whether
  it's paused or rerunning, so a restart is paused for it again (see
  [Habitat needs](../habitats/needs.md));
- the tasks whose finished work Orbit couldn't check, for want of a checkout of its own, kept in
  the coder's checkout to check again, oldest first (`unchecked`), so after a restart the next run
  still starts with that work, keeping it (see
  [How work lands](../tasks/landing.md#work-orbit-couldnt-check));
- the coders' appeals of spec tests, oldest first, and the number of the last one handed out,
  so an open appeal still holds its task waiting after a restart and is still answerable (see
  [Appeals](../reviews/appeals.md));
- each conversational role's conversation, the planner's and any other's, as the runtime it ran
  on and the handle that runtime carries it on by, so its next prompt resumes that conversation;
  one from another runtime than its role now runs on isn't resumed, and messages to that role are
  refused until it's reset;
- each conversational role's model, workspace level, web access and effort, the planner's also
  new tasks';
- `copies`, always empty now: an older orbit recorded there the copy each conversational role
  worked in, and a session saved with one still opens;
- the consultations pending, each with its number, the role asking, the role asked, the message's
  title and why it's interrupted as the session opens again (`consultations`), and
  the number of the last consultation asked, so a number isn't handed out twice
  (`last_consultation`);
- the number of the last agent's call held for approval (`last_tool_call`);
- the depth picked for the planner, if one was, which it asks at over its role's;
- the notes the planner is still to hear, and what it has heard of its depth: the depth it was
  last prompted at and the note of a change from it among those notes that no prompt has carried
  yet, if there's one, so a restore reads which note that is rather than telling it by its
  wording; where the depth it heard isn't known, a restored conversation takes the depth in
  effect as the one it heard;
- at the `auto` depth, where its goal stands: how many phases finished and how many of them in a
  row toward the cap, the tasks the
  next wake-up waits for, every task accepted for the goal across its phases (`delivered`, whose
  approved scenarios hold a goal marked done open), the summary the planner marked the goal done with, if it did, whether the
  goal has ended, by a stop or as done (`hold`, `ended` or `until_run`), and the
  drafts of planner turns a limit or an outage cut off, with the summary one of them held. A
  session with no goal saves none; an ended goal is saved even with nothing else to save. The waits to carry on aren't saved, as runs' aren't; see [The
  auto depth](../planning/auto-depth.md#switching-sessions-and-quitting);
- what its agents have spent in all, the planner and tasks since removed included (`spent`),
  the same by role (`role_spent`), and what each role caused the consultants it asked to spend,
  by asker then consultant (`caused_spent`).

The store keeps the record's tasks apart from the rest of it, each in a row of its own in the
`session_tasks` table, at its place in run order.

The conversation window's transcript isn't in the record: every event of a session is kept in the
store's event log instead (see [The conversation a session keeps](event-log.md)). Nor does the
record hold the count of commits towards the next super review, the commit the last one reviewed,
or how many super reviews there have been and which one last sampled each file, nor the commit each knowledge
review and each review of its own last ran at, or the concept rotation, which belong to the repository and are kept in the store's `reviews` table, one row per workspace, or anything
from `.orbit/config.toml`, which is read at startup as before.

## Format versions

Each record carries a format version, 67 as orbit writes it now (`FORMAT_VERSION` in
`orbit.agent.domain.sessions`), which saves with each piece of work waiting whose review was
booked the commit it was booked at (`booked_at`), so its landing after a restart moves only that
review to the landed commit, not the review of work its task ran before; version 66 kept none, and
its booked waiting work opens with none, moving every commit review of its task as it lands, every
other field as saved. Since version 66 it saves with each piece of work waiting whether its review was
booked as it was committed waiting (`reviewed`, `at_landing` or `booked`), so its landing after a
restart books no second review; version 65 kept nothing of it, and its waiting work opens
`at_landing`, reviewed when it lands, every other field as saved. Since version 65 it saves with
each piece of work waiting or parked the concerns its coder raised (`concerns`), so they still
reach its review when it lands after a restart or a switch back; version 64 kept none there, and
its waiting and parked work opens with none, every other field as saved. Since version 64 it saves with each commit and batch review job and each open
batch the concerns its coders raised (`concerns`, see
[Lens reviews](../reviews/lens-reviews.md#what-a-lens-reviewer-reads)); version 63 kept none, and
its jobs and batches open with none, every other field as saved. Since version 63 it saves
whether the auto goal has ended (the `autopilot`'s `hold`); version 62 kept nothing of it, and its goal opens held until the session runs, every
other field as saved. Since version 62 it saves with each finding of a task what proved it, when
proven, and why it's unproven, when unproven (`proof_kind` and `proof_reason`, see
[Finding proofs](../reviews/proofs.md#whats-kept-of-a-finding-and-shown)); version 61 kept
neither, and its findings open with both none, every other field as saved. Since version 61 it
saves with each task the hidden scenarios it works on
(`scenarios`, see [Hidden scenarios](../verification/scenarios.md#the-scenario-writer)) and the
finding a prover's task proves (`proves`, see [Provers](../reviews/provers.md)); version 60 kept
neither, and its tasks open with both empty, every other field as saved, the scenario rules then
knowing them by their titles as before. Since version 60 it saves with each task the removed
tasks its chain of fixes ran through (`fixes_removed`, see
[Recipe images](../habitats/records.md#recipe-images)); version 59 kept none, and its tasks open
with none, every other field as saved. Since version
59 it saves with each appeal the commit its task's work started
on as it appealed (`start`, see [Appeals](../reviews/appeals.md#answering)); version 58 kept
none, and its appeals open with none, answered at the base's tip. Since version 58 it saves the
tasks whose work Orbit couldn't check (`unchecked`); version 57 kept none, and opens with none,
every other field as saved. Since
version 57 it saves with each task the fix whose landed work completed
it (`landed_fix`, see [Hidden scenarios](../verification/scenarios.md)); version 56 kept none,
and its tasks open with one filled in from their chains of fixes (`fill_landed_fixes`): each
completed task with no landed work of its own names the first task in run order with landed
work that fixes it, directly or down the chain, every other field as saved. Since version 56 it saves
with each piece of work waiting or parked the
interface-change lines its task's summary gave (`interface_changes`, see [When a task changes a
declared interface](../verification/scenarios.md#when-a-task-changes-a-declared-interface));
version 55 kept none, and its work opens with no lines, every other field as saved. Since version
55 it saves with the auto depth's goal the tasks it delivered
(the `autopilot` record's `delivered`, see [Holding the goal open on its
scenarios](../planning/auto-depth.md#holding-the-goal-open-on-its-scenarios)); version 54 kept
none, and its goal opens having delivered nothing, every other field as saved. Since version 54
it saves with each batch review job its scope (`scope`, `full`
or `verdicts` for the verdict-only check of the last round, see
[Batches and rounds](../reviews/batches.md#rounds)); version 53 kept none, and its batch reviews
open as full reviews. Since version 53 it saves the findings each batch review's lens task gives a
verdict on (each review's `own`: the task, the review holding the finding and its id) and records
the outcomes `verified` and `reopened` those verdicts give (see
[Lens reviews](../reviews/lens-reviews.md#verdicts-on-your-own-findings)); version 52 kept
neither, and its reviews open with no findings to judge. Since version 52 it saves with each
review finding the kind of proof that proved it (`proof_kind`) and whether it was past `proofs_per_review` (`proof_cap`, `within_cap`
or `over_cap`); versions 44 to 51 kept neither, and their findings open with no kind of proof,
within the cap. Since version 51 it saves with each appeal of a spec test the prover task
repairing it (`repairer`) and the lens of the finding its test proves (`lens`), if known; version
50 kept neither, and its appeals open with none. Since version 50 it saves the session's appeals
(`appeals`, oldest first, each with its state, verdict, note, who answered it and the change it
agreed) and the number of the last one handed out (`last_appeal`); versions 44 to 49 kept none,
and open with no appeals (see [Appeals](../reviews/appeals.md)). Since version 49 it saves each review finding's
proof state (`proof`), the note its prover left (`proof_note`) and the prover task proving it
(`prover`), and each review's prover tasks (`provers`); versions 44 to 48 kept none, and their
findings open with no proof state, which means proving didn't run for them. Since version 48 it can save a review job of the
`own` kind, the review of its own a `commits` trigger naming `{last_commit}` or `{last_run}` makes, with that
trigger's name; versions 44 to 47 had no such kind. Since version 47 it saves each review finding's `kind`; versions 44 to 46 kept
none, and their findings open with none. Since version 46 it saves the review planner's accepted
suggestion titles (`suggested`) as an ordered list, oldest first, at most 500 of them; versions 44
and 45 saved them
as a set, whose list opens in the order it was saved, its last 500 kept. The oldest it reads is 44
(`OLDEST_READABLE_VERSION`), whose
review jobs said what they reviewed with `whole`, `batch` and `check_set` fields; opening such a
record turns each into the kind version 45 saves, a whole review into a super review, as
version 44 kept no way to tell a knowledge review from one. A record of an older version is
unreadable, and its reason names its version and the oldest one
read: an orbit from before 2026-12-21, which read every version from 1 to 44, upgrades it to
version 44 by opening it, and this orbit reads it from then on. What each version before 44
added is in git's log of `sessions.py` and in [the log](../log.md). A record of a newer version
than orbit writes, or one that isn't valid JSON or doesn't fit the record, is unreadable too.
Records are kept as raw JSON text in their `sessions` row, so an unreadable one stays as it was:
it is listed with the reason, can be deleted, and is never opened, renamed or overwritten.

## Where it's built

The domain module holds the rules (the record and its format, summaries, when a session may be
opened, renamed or deleted, crash recovery) without I/O. The application's `SessionKeeper` decides
when to save and drives switches through the `SessionStore` port, and `SqliteStore` in
`sqlite_store` is the adapter, with `sqlite_schema` to create, migrate and open the database,
`sqlite_log` for the event log's statements, `sqlite_backup` to back it up and `session_locks` for
the locks.
