---
type: concept
title: Running the task list
description: What ctrl+r runs and in what order, which failures stop a run, and what stopping, rerunning and editing tasks do.
covers:
  - src/orbit/agent/application/work_lane.py
  - src/orbit/agent/application/work_turns.py
  - src/orbit/agent/domain/board.py
  - src/orbit/agent/domain/task_times.py
  - src/orbit/agent/application/tasks.py
---

# Running the task list

`ctrl+r` runs the tasks that haven't completed yet, one after another, each through a fresh agent
(see [How an agent runs a task](agents.md)). Without task checks, their work lands unverified (see
[Verification steps](../verification/steps.md#without-task-checks)). A fix task carrying proofs
that already pass at the base ends `completed` before any agent starts (see
[Finding proofs](../reviews/proofs.md#already-fixed)).

## Failures

A failed task doesn't stop the rest, but for two: a fix task that ends in error stops the run, so
the work it fixes stays in the coder's tree until the fix runs again, and so does a task whose agent
hit its runtime's usage limit or found its runtime's API not answering (see
[Usage limits](usage-limits.md) and [API outages](api-outages.md)). The next run starts with the
task it stopped at, ahead of any that failed before it, and any run, even after switching sessions
or reopening orbit, starts with a fix that ended in error or was cancelled. A task whose claim
Orbit couldn't check, for want of a checkout of its own, stops the run too, waiting, with its work
kept; the next run, after reopening orbit too, starts with it, keeping its work, and when that
claim can't be checked either the task ends in error, which later runs leave alone until you
edit the task, and the run goes on to the next task, a fix's run too (see
[How work lands](landing.md#work-orbit-couldnt-check)).

## Stopping, rerunning and editing

`ctrl+s` cancels the running task (stopping its agent) and skips the remaining ones, on any tab.
Running again skips tasks that completed, failed verification or were given up on (the
ending statuses, `FINAL_STATUSES` in `orbit.protocol`, but for those cut short, in error or
cancelled: `CUT_SHORT_STATUSES`; the rest are `ENDED_FOR_GOOD_STATUSES`), and an arbiter's or a
fix's task cancelled as its hidden scenario was retired, which never runs again
(`is_retired_work`, in `orbit.agent.domain.scenario_judging`), and a task in error as Orbit
couldn't check its kept work again (`is_left_unchecked`, in `orbit.agent.domain.unchecked_work`);
editing a task makes it pending again. Editing or running again the fix of a blocking finding
whose hold was left unchecked puts it in a fix batch of its own, so its landing is reviewed (see
[Blocking findings](../reviews/blocking-findings.md#a-fix-run-again)). Tasks added while a run is going join it; the running task can't be
edited.

## When a task ran

As a task's status changes, orbit notes when, by its clock in UTC, on the task (see
[Tasks](../protocol/tasks.md)). Moving to running sets `started_at` and clears the other three
times, so a task run again is timed afresh; a fix asked for after a failed verification goes on
with the same run, keeping its start. Moving to verifying sets `verify_started_at` and clears
`verify_ended_at`, and leaving verifying for any other status sets `verify_ended_at`. Ending, as
completed, unverified, given up, cancelled or in error, sets `ended_at`, keeping `started_at`: a
task cancelled before it ran has an end and no start. A task left running or verifying when orbit
stopped is cancelled as its session opens again, ending, and ending its verification, when the
session was last active. Pending after an ending, as editing a task or
a retry queues it, clears `ended_at`; drafts and pending change no other times. A review's times
are its review tasks' own. Tasks saved before orbit kept times have none, and nothing fills them
in.

While the session's run waits for a coder, it stays running (see [Taking turns](taking-turns.md)).
While it waits to start again after a usage limit or an outage, `ctrl+r` starts it at once and
`ctrl+s` cancels the wait (see [Pauses](pauses.md)).

The [fix chains and usage limits plan](../plans/00016-bugfix-fix-chains-and-usage-limits.md)
records why a fix that ends in error stops the run.
