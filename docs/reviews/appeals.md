---
type: concept
title: Appeals
description: How a coder appeals a spec test it may never edit with appeal_spec, how its run waits for the planner, how the planner answers with answer_appeal, keeping the test or removing it, and how an appeal is saved and survives a restart.
covers:
  - src/orbit/agent/domain/appeals.py
  - src/orbit/agent/application/appeals.py
---

# Appeals

A coder never edits a file of the spec folder: the claim and the landing refuse it (see
[Finding proofs](proofs.md#verifying-a-claim)). When a spec test stands in its task's way, because
the task means to change what the test expects, or the test contradicts the task, the plan or the
docs, the coder appeals it with `appeal_spec`, and the planner answers with `answer_appeal`.

## Appealing

`appeal_spec(test, kind, reason)` takes the test's path from the repository's root, the kind,
which is only `behaviour` for now, and the reason. The desk offers it only to a coder whose task
carries proofs or whose project's base has the spec folder (`Appeals.is_offered`, asked as the
agent launches); every other agent is launched without it, and a call is refused with `This task
carries no proofs and the project has no spec folder, so there's no spec test to appeal.`. A base
git can't list counts as having no folder, recorded on the span.

Orbit refuses an appeal (`read_appeal`, in `orbit.agent.domain.appeals`):

- when the planner role is disabled or missing: `No planner can answer an appeal; make the test
  pass or give up.`;
- with an empty reason, or a kind other than `behaviour`;
- of a path that isn't a file of the task's Orbit copy of the spec folder: the base's files under
  the folder and the carried proofs' files, less those an earlier appeal deleted
  (`list_copy_paths`);
- of a test the task, or a task its chain fixes, already appealed with the same kind: a task
  appeals each test once per kind.

A refused call leaves the coder working, as does a call cancelled while Orbit opens the appeal.
Opening is all-or-nothing: an appeal whose call is cancelled, or whose save fails, before the
planner is sent it is taken back out of the book (`drop_appeal`), so the coder may appeal the test
again and the task isn't held waiting for an answer that can't come; its number stays used, so the
next appeal still gets a new id. The book is then saved again, shielded from the cancellation, so a
session saved with the appeal open, such as when the call is cancelled while Orbit reads the test,
doesn't bring it back after a restart; a re-save that fails is recorded on the span
(`word_takeback_unsaved`), and the call still ends with its own cancellation or error.

An accepted appeal is numbered from the session's high-water mark (`A1`, `A2`, …), saved with the
session, and ends the coder's run as `needs_habitat` does: its changes are kept, and the task goes
back to pending with the reason `Waiting for the planner's answer to appeal <id>.`. While it
waits, the work lane's run ends at it and the user's run is refused, as for the habitat (see
[Pauses](../tasks/pauses.md#waiting-for-an-appeal)). The planner is sent one message of its own
(`word_planner_appeal`) naming the appeal, the task, the test, its text in Orbit's copy and the
reason, and asking for `answer_appeal`.

## Answering

`answer_appeal(appeal, verdict, note)` is the planner's. It refuses an unknown appeal, one already
answered, an empty note and a verdict other than `keep` or `remove`; answers are taken one at a
time. It also refuses an appeal whose task is no longer on the board (`find_answer_refusal`) with
`Task <task> was removed, so appeal <id> has nothing left to answer and <test> stands.`: the
appeal stays open, and nothing is retired, dismissed or posted.

- `keep`: the test stands. A new agent carries on the task on its kept work, its brief ending
  `Appeal <id> of <test> was answered keep by the planner: <note>. Your code must meet the test.`
- `remove`: the test is retired. Every proof the task carries holding the test is set `retired`
  in the store, so no task carries it any more, and the finding of each not yet landed is
  dismissed in its review with `Removed on appeal <id>: <note>`. A test the base's folder holds is
  deleted, as the appeal's agreed change (`choose_removal`), and a `Notice` says `<test> was
  removed on appeal <id>, agreed by the planner: <note>.`. A new agent then carries on the task,
  unless the task now carries no proof, has no agreed change and holds no changes of its own,
  when it ends completed with `Nothing left to do: its proofs were removed on appeal.`
  (`is_emptied_by_appeal`). Its next
  claim reuses none of its earlier passes, even with no proof left, as a task with agreed changes
  runs every check fresh (see [Reused steps](../verification/steps.md#reused-steps)).

When the task's proofs can't be read, or retiring one fails, the appeal stays open and the planner
is told why: `Orbit couldn't remove <test>, so appeal <id> stays open: <error>`. Each proof is
retired before its finding is dismissed, so a failure partway leaves no dismissed finding whose
proof still holds, and answering again retires and dismisses the rest. Once retiring has
started, a cancelled answer (the planner disconnecting or the session closing) still runs it to
the end before the cancellation goes on, so every proof read is retired and each unlanded one's
finding dismissed, leaving the appeal open for an answer that closes it. Each answer starts the
work lane again, the appealing task first: the task of the latest answered appeal still pending
(`find_rerun_task`), while the appeal a run waits on is the open one whose task is pending
(`find_waiting_appeal`).

## Agreed changes

An answered appeal keeps `agreed`, the change to the spec folder it agreed: each path's new text,
or `None` for a deletion. The agreed changes of a task's appeals, and of the tasks its chain fixes
(`Appeals.collect_agreed`), go into Orbit's copy as `build_spec_copy`'s last layer, so the mount
leaves a deleted test out, the claim allows its deletion or its base text, the landing allows its
deletion, and the work lane deletes it from the worktree just before the task's commit, so it
lands with the coder's work (see [Finding proofs](proofs.md#landing-with-the-fix)).

## Saved with the session

The session record keeps the appeals, oldest first, and `last_appeal`, the number of the last one
handed out (format 50; see
[What a session holds](../sessions/what-a-session-holds.md#format-versions)). After a restart, an
open appeal still holds its task waiting and is still answerable; the planner's message isn't sent
again. Removing the task waiting on its appeal starts the run again, with the notice `Starting the
run again: the task waiting for the planner's answer to its appeal was removed.`; the appeal
stays open in the session, and the planner's answer to it is refused (see
[Answering](#answering)).
