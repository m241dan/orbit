---
type: concept
title: Running the task list
description: What ctrl+r runs and in what order, which failures stop a run, and what stopping, rerunning and editing tasks do.
covers:
  - src/orbit/agent/application/work_lane.py
  - src/orbit/agent/application/work_turns.py
  - src/orbit/agent/domain/board.py
---

# Running the task list

`ctrl+r` runs the tasks that haven't completed yet, one after another, each through a fresh agent
(see [How an agent runs a task](agents.md)). Without task checks, their work lands unverified (see
[Verification steps](../verification/steps.md#without-task-checks)).

## Failures

A failed task doesn't stop the rest, but for two: a fix task that ends in error stops the run, so
the work it fixes stays in the coder's tree until the fix runs again, and so does a task whose agent
hit its runtime's usage limit or found its runtime's API not answering (see
[Usage limits](usage-limits.md) and [API outages](api-outages.md)). The next run starts with the
task it stopped at, ahead of any that failed before it, and any run, even after switching sessions
or reopening orbit, starts with a fix that ended in error or was cancelled.

## Stopping, rerunning and editing

`ctrl+s` cancels the running task (stopping its agent) and skips the remaining ones, on any tab.
Running again skips tasks that completed, failed verification or were given up on, and editing a
task makes it pending again. Tasks added while a run is going join it; the running task can't be
edited.

While the session's run waits for a coder, it stays running (see [Taking turns](taking-turns.md)).
While it waits to start again after a usage limit or an outage, `ctrl+r` starts it at once and
`ctrl+s` cancels the wait (see [Pauses](pauses.md)).

The [fix chains and usage limits plan](../plans/00016-bugfix-fix-chains-and-usage-limits.md)
records why a fix that ends in error stops the run.
