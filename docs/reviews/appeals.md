---
type: concept
title: Appeals
description: How a coder appeals a spec test it may never edit with appeal_spec, as behaviour for the planner or repair for a prover, how its run waits, how the planner answers with answer_appeal, keeping, changing or removing the test, how a prover's repair is confirmed and agreed, how appeals are counted, and how an appeal is saved and survives a restart.
covers:
  - src/orbit/agent/domain/appeals.py
  - src/orbit/agent/application/appeals.py
  - src/orbit/agent/application/appeal_repairs.py
---

# Appeals

A coder never edits a file of the spec folder: the claim and the landing refuse it (see
[Finding proofs](proofs.md#verifying-a-claim)). When a spec test stands in its task's way, because
the task means to change what the test expects, or the test contradicts the task, the plan or the
docs, the coder appeals it with `appeal_spec` as `behaviour`, and the planner answers with
`answer_appeal`. When the test means the right thing but can't run or fails a check, or a rule
flags correct code, the coder appeals it as `repair`, and a prover repairs it.

## Appealing

`appeal_spec(test, kind, reason)` takes the test's path from the repository's root, the kind,
`behaviour` or `repair`, and the reason. The desk offers it only to a coder whose task
carries proofs or whose project's base has the spec folder (`Appeals.is_offered`, asked as the
agent launches); every other agent is launched without it, and a call is refused with `This task
carries no proofs and the project has no spec folder, so there's no spec test to appeal.`. A base
git can't list counts as having no folder, recorded on the span.

Orbit refuses an appeal:

- when the planner role is disabled or missing, before reading anything (`Appeals.open`, in
  `orbit.agent.application.appeals`): `No planner can answer an appeal; make the test pass or
  give up.`;
- with a kind other than `behaviour` or `repair`, or an empty reason (`read_appeal`, in
  `orbit.agent.domain.appeals`);
- of a path that isn't a file of the task's Orbit copy of the spec folder, built as the coder's
  mount is (`read_base_spec_copy`) at the commit the task's running work starts on, the work
  waiting to merge beneath it included, or at the base while it isn't running (the work lane's
  `find_work_start`, which `AppealParts.work_start` hands on): that commit's files under the
  folder and the files Orbit's copy lays over them, less those an earlier appeal deleted
  (`list_copy_paths`), checked by `read_appeal`;
- of a test the task, or a task its chain fixes, already appealed with the same kind: a task
  appeals each test once per kind, checked by `read_appeal`;
- of kind `repair` when no prover can repair it: `No prover can repair a spec test; appeal it as
  behaviour if it's wrong for this task, or make it pass or give up.`, from
  `Appeals._read_request` when the `prover` role is disabled or missing, and from `Appeals.open`
  when queueing the repair finds no review lane or no checkouts to confirm it in.

A refused call leaves the coder working, as does a call cancelled while Orbit opens the appeal.
Opening is all-or-nothing: an appeal whose call is cancelled, or whose save fails, before the
planner is sent it is taken back out of the book (`drop_appeal`), so the coder may appeal the test
again and the task isn't held waiting for an answer that can't come; its number stays used, so the
next appeal still gets a new id. The book is then saved again, shielded from the cancellation, so a
session saved with the appeal open, such as when the call is cancelled while Orbit reads the test,
doesn't bring it back after a restart; a re-save that fails is recorded on the span
(`word_takeback_unsaved`), and the call still ends with its own cancellation or error.

An accepted appeal is numbered from the session's high-water mark (`A1`, `A2`, …), keeps the lens
that raised the finding whose proof holds the test, when the review still holds it
(`ReviewLane.find_lens`), saved with the session, and ends the coder's run as `needs_habitat`
does: its changes are kept, and the task goes back to pending with the reason `Waiting for the
planner's answer to appeal <id>.`, or for a `repair` appeal `Waiting for a prover's repair of the
test appeal <id> names.`. While it waits, for an answer or a repair, the work lane's run ends at it
and the user's run is refused, as for the habitat (see
[Pauses](../tasks/pauses.md#waiting-for-an-appeal)). For a `behaviour` appeal the planner is sent
one message of its own (`word_planner_appeal`) naming the appeal, the task, the test, its text in
Orbit's copy and the reason, and asking for `answer_appeal`. A `repair` appeal goes straight to a
prover instead: Orbit queues a repair task (see [Repairs](#repairs)) and the appeal is
`repairing`, waiting on it, the planner told nothing. Once its repair task is queued, a cancelled
call still leaves the appeal waiting on it.

## Answering

`answer_appeal(appeal, verdict, note)` is the planner's. It refuses an unknown appeal, one already
answered, one a prover is repairing (`Appeal <id> waits for a prover's repair.`), an empty note and
a verdict other than `keep`, `change` or `remove`; answers are taken one at a time. It also refuses an appeal whose task is no longer on the board (`refuse_answer`) with
`Task <task> was removed, so appeal <id> has nothing left to answer and <test> stands.`: the
appeal stays open, and nothing is retired or posted.

An appeal keeps the commit its task's work started on as it opened (`Appeal.start`, from
`AppealParts.work_start`), held work beneath it included, or none while the task wasn't running
in the coder's tree. Its answers read the spec folder there rather than where the task's work
starts now, since the coder's run ends as it appeals: the removal's listing, the test's text a
`change` repair is given with the files it may edit, and the text the planner is sent when a
repair is passed back. A task stacked on held work thus removes a test only that work holds, and
a `change` starts from that work's text of the test; an appeal kept with no commit reads at the
base's tip.

- `keep`: the test stands. A new agent carries on the task on its kept work, its brief ending
  `Appeal <id> of <test> was answered keep by the planner: <note>. Your code must meet the test.`
- `change`: the test means the right thing but should be written another way. Orbit queues a
  repair task with the planner's note (see [Repairs](#repairs)), and the appeal is `repairing`,
  its verdict `change` and the note kept; the reply is `Appeal <id> goes to a prover to change
  <test> as your note says; task <task> carries on once Orbit confirms the change.` The task
  carries on only once the change is agreed. With no prover to repair it, the answer is refused
  with `No prover can change the test; answer keep or remove.`, the appeal left open.
- `remove`: the test is retired. Every proof the task carries holding the test is set `retired`
  in the store, so no task carries it any more. Removing a test says the test was wrong, not the
  finding: the finding each proof proves stays `filed`, is recorded `fixed` when its fix lands as
  any finding is, and its lens is briefed on it at the fix's batch review, its proof worded
  `Retired: an appeal removed its test, so it no longer runs.`, and decides with
  `verify_finding` whether it's fixed, a proven finding's hold lifting or staying on that verdict
  (see [Blocking findings](blocking-findings.md#when-the-hold-lifts)). A test the base's folder holds is
  deleted, as the appeal's agreed change (`choose_removal`), and a `Notice` says `<test> was
  removed on appeal <id>, agreed by the planner: <note>.`. A new agent then carries on the task,
  unless the task now carries no proof, has no agreed change and holds no changes of its own,
  when it ends completed with `Nothing left to do: its proofs were removed on appeal.`
  (`is_emptied_by_appeal`). Its next
  claim reuses none of its earlier passes, even with no proof left, as a task with agreed changes
  runs every check fresh (see [Reused steps](../verification/steps.md#reused-steps)).

When the task's proofs can't be read, or retiring one fails, the appeal stays open and the planner
is told why: `Orbit couldn't remove <test>, so appeal <id> stays open: <error>`, where an unread
store's error is `Orbit couldn't read the proofs task <id> carries: <error>`. Answering again
retires the rest. Once retiring has started, a cancelled answer (the planner disconnecting or the
session closing) still runs it to the end before the cancellation goes on, so every proof read is
retired, leaving the appeal open for an answer that closes it. Each answer starts the
work lane again, the appealing task first: the task of the latest answered appeal still pending
(`find_rerun_task`), while the appeal a run waits on is the open one whose task is pending
(`find_waiting_appeal`).

## Repairs

A repair task is a `prover` task of origin `appeal`, queued first on the board, run in the review
lane but booked into no review, in a writable copy at a commit holding the coder's work so far,
which Orbit commits to `refs/orbit/appeals/<id>` without touching the coder's tree, once the
appealing task's run has ended, and deletes once the appeal no longer waits on the repair (see
[Repairing an appeal](provers.md#repairing-an-appeal)). The appeal keeps the task's id as its
`repairer`. The prover edits only the appealed test, or for a rule only that rule's files, and
hands it in with `repair_proof`, and Orbit
confirms the new version before it's agreed: a proof not yet landed must still fail on an
assertion three times at its reviewed commit, a test already in the folder must pass or fail on an
assertion on the coder's work, never fail before a test body runs, and a rule must still flag its
flag example and accept its accept example, run by a command running only that rule: its proof's,
or for a rule of the base's `lint/` folder the session's rule proof holding it, refused when none
does, or, to be tried again, when the session's proofs can't be read; a refusal is answered with why, as `attach_proof`'s
are, one for a run that failed before a test body ran naming the files that failed to collect,
such as another appeal's test in the spec folder (see [Attaching a proof](provers.md#attaching-a-proof)). When such a
file, or a change the coder's work doesn't have yet, blocks the repair, the prover gives up at
once naming it. Runs on the coder's work hold the repairs already agreed for the task beneath the repaired
test's new texts (`choose_run_files`); runs at the reviewed commit hold the test as reviewed. A
test whose proof has a hidden variant gets a new one with the repair, given as `hidden`
and confirmed as the repaired test is, which replaces the old one once both are confirmed; with
none, the old variant is dropped as the repair is agreed, and a variant refused refuses the
repair, the old one kept (see
[Repairing an appeal](provers.md#repairing-an-appeal)). The coder hears of neither.

Confirmed, the edited files' texts are the appeal's agreed change, and it's `answered`, its verdict
`change` (`agree_repair`): answered by the planner, with its note, for its `change`, and by the
prover, with the prover's note, for a `repair` appeal. A `Notice` says `<test> was changed on
appeal <id>, agreed by the <planner|prover>: <note>.`, and a new agent carries on the coder's task,
its brief ending `Appeal <id> of <test> was answered change by the <planner|prover>: <note>. The
test is changed in your spec folder; your code must meet the new version, and Orbit commits the
change with your work.`

On a `repair` appeal whose fix would change what the test means, the prover calls `refer_appeal`
instead: the appeal is open again, its repairer cleared, and the planner is sent the appeal's
message with `A prover passed it to you: <reason>`, once, to answer it as any other. A repair task
that ends without an answer, or is taken off the board, does the same, the reason saying `The
prover's repair ended without an answer: <reason>.`, and an appeal the planner answered `change`
loses its verdict and note, open for a new answer.

## Agreed changes

An answered appeal keeps `agreed`, the change to the spec folder it agreed: each path's new text,
or `None` for a deletion. The agreed changes of a task's appeals, and of the tasks its chain fixes
(`Appeals.collect_agreed`), go into Orbit's copy as `build_spec_copy`'s last layer, so the mount
leaves a deleted test out and holds a changed one's new text, the claim allows a deletion or the
base's text, or a changed test's new text, the landing allows them, the proofs run at verification
run the new text, and the work lane writes them into the worktree just before the task's commit,
so they land with the coder's work (see [Finding proofs](proofs.md#landing-with-the-fix)). Since
Orbit's copy starts from the commit a task's own work starts on, a task stacked on that commit
while it waits to merge (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)) gets the agreed
text too, as does every task once it lands, and the test stays repaired rather than being
appealed again; once the work carrying it is set aside, the next task's copy has the base's text
(see [A run's mounts](../habitats/mounts.md)).

## Saved with the session

The session record keeps the appeals, oldest first, each with its repairer, lens and the commit
its answers read at, and `last_appeal`, the number of the last one handed out (format 59; see
[What a session holds](../sessions/what-a-session-holds.md#format-versions)). After a restart, an
open appeal still holds its task waiting and is still answerable, and a repairing one still waits
on its repair task, which runs again as the session opens, whether it was pending or interrupted
running, without waiting to be asked; the planner's message isn't sent again. Removing the task
waiting on its appeal starts the run again, with the notice `Starting the run again: the task
waiting on its appeal was removed.`, and so does retiring the hidden scenario whose fix or
arbiter it is, which cancels it; the appeal stays in the session, and the planner's answer to
it, or a prover's repair of it, is refused (see [Answering](#answering)).

## Counted on spans

Each appeal is counted on its coder's task span, as the `orbit.task.spec_appealed` event, with its
kind and lens (see [Task spans](../telemetry/task-spans.md)), and each answer on the span current
as it's answered, as the `orbit.task.spec_appeal_answered` event, with the appeal's kind, verdict,
who answered it and lens (see [Review spans](../telemetry/review-spans.md)), so appeals and their
answers can be counted by lens and verdict. A `change` is counted once its repair is agreed.
