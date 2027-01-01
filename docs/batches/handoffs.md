---
type: concept
title: Handoffs to a batch's hub
description: How a batch with a hub hands each stage's result to it, as a task in the hub's batch session filled from the stage's handoff text, when those tasks are added, how they run, wait and fail, and how orbit batch status counts them.
covers:
  - src/orbit/agent/application/batch_hub.py
  - src/orbit/agent/application/batches.py
  - src/orbit/agent/domain/batches.py
  - src/orbit/protocol/batches.py
  - src/orbit/headless/batch_status.py
---

# Handoffs to a batch's hub

A batch may name a `hub`, a git repository that isn't one of its repositories, and give any of its
stages a `handoff` (see [Batch files](batch-files.md)). Each time such a stage ends `done` in a
repository, orbit adds the handoff, filled for that repository, as a task in the hub, which an
agent does and orbit verifies as it does any task. A batch without a hub hands nothing off and
opens no session in any hub.

## The hub's batch session

When a batch with a hub runs, the batch runner (`Hub` in `orbit.agent.application.batch_hub`,
driven by `BatchRunner`) serves the hub's workspace with `AddWorkspace` by its path, and opens
its session named `batch: <name>` as it opens a repository's (see
[Running batches](running-batches.md)): the open session already, kept; saved, activated; else
made. While another orbit owns the hub, or its open session, another one, runs work, the batch
waits for it, and opens its session once that session is idle or this orbit takes the hub over.
That holds when the session goes idle while the hub is still being served or attached to: the
runner notes it, and once that attempt ends having left the batch waiting from what it read
before, it opens the session again without waiting for anything more. Deleting a batch stops any
attempt in flight for it, so a new batch of the same name opens the hub afresh. It leaves the hub's other sessions and their work alone. The hub's planner is given no goal.

## When a task is added

When auto ends a repository's stage `done` (its `AutoEnded`) and the stage has a `handoff`, the
runner fills the text (`fill_handoff`, `queue_stage_handoff` in `orbit.agent.domain.batches`)
and queues it for the hub, in the same change that moves the repository on, so the repository goes on to its
next stage without waiting for its handoff. The placeholders are:

| Placeholder | Filled with |
|---|---|
| `{repo}` | the repository's entry in the batch's stored spec: a URL as the list writes it, a path made absolute by `read_batch` (`anchor_spec_paths`), joined to the list's directory with `.` and empty parts dropped but `..` kept, so `../one` in `/code/lists/repos.txt` arrives as `/code/lists/../one` |
| `{path}` | its workspace's path on the server, such as a URL's clone |
| `{summary}` | the planner's summary of the stage, `AutoEnded.summary` |

`{{` and `}}` stand for a brace itself. A stage without `handoff`, an ending that isn't `done`,
or a handoff that comes out blank, queues nothing.

The queue is kept in the batch's record (`BatchSummary.handoff_queue`), in order, so handoffs
queued while the hub's batch session can't open, or while the batch is stopped, survive a
restart. Once the session is open, the runner adds each queued handoff with `AddTask`, its prompt
the filled text, its role the default coder role and its settings left out, so it runs with the
coder role's settings, such as its workspace level, then starts the hub's run as `RunTasks`
does. Tasks added while that run goes join it, and the hub's tasks run one at a time, in its work
lane, as any session's do. A handoff the hub refuses, such as with the coder role disabled, is
dropped and counted failed.

## Landing and failing

The runner notes each task it added (`handoff_tasks`) and learns how it ends from the hub
session's task events (`TaskChanged`, the changed tasks of `TaskListChanged`, and `TaskMerged`), and from the tasks in the
session's snapshot each time it opens it, so a task that ended while the server was down is
counted too (`settle_handoffs`, `settle_hub_task`). The hub sessions opened are indexed by
workspace and session as well as by batch (`SessionPlaces`), so telling a hub session's event
from any other's is a lookup, however many batches have had hubs. A task that completes counts as landed once
its work is merged; one that gave up, failed verification, ended in an error or was cancelled, or
whose merge left its work off the base (`is_unmerged`: `conflict`, `blocked`, `detached`, or
`rebased`, as when the base kept moving and the work was left on the task's branch), counts as
failed. A failed one shows so in the hub as any
task does; the repository it came from isn't affected.

A task that completes while a named set holds the hub's merges (see
[Merge holds](../verification/merge-holds.md)) has its work wait in the hub's tree, and isn't counted yet: it
stays noted while the hub's open session lists it among the work `waiting_to_merge`, in its
`SessionStateChanged` and its snapshot. Once the hold lifts and its work no longer waits, it
counts as landed, or as failed if the `TaskMerged` heard for it last didn't merge
(`settle_released`, `is_unmerged`): one that didn't land, or one `rebased` but not merged, as when
its recheck after the rebase failed. The hub tells each piece's `TaskMerged` before its state
stops listing that piece, so every piece of stacked work that fails to land counts failed.

As the runner opens the hub's session, a completed task in its snapshot that no longer waits is
counted by its own `merge`, what came of merging its work last (`settle_completed`), by the same
rule as the held release: landed only if it's `merged`, and failed otherwise, `rebased` included.
So a landing that failed while the runner wasn't listening counts failed, however long ago its
`TaskMerged` was logged, as does held work whose recheck after the rebase failed before the
runner heard the hub's state stop listing it. A completed task whose `merge` says nothing, such as one saved before
tasks kept it, is counted by the merges the snapshot's transcript logged. While that transcript
couldn't be read (the snapshot's `transcript_unread`), such a task isn't counted: it stays in
`handoff_tasks`, and the runner opens the hub's session again after a wait, until it's read.

## Stopping and resuming

`StopBatch` stops handoffs being added; those queued stay in the record, and stages that end
meanwhile still queue theirs. With `mode` `now` it also cancels the hub's run, as `CancelTurn`
does, so the task running there is counted failed. `ResumeBatch` adds the queued handoffs and
starts the run. A batch that finishes still adds the handoffs it has queued.

## Status

`BatchSummary.handoffs` is a `HandoffCounts(queued, landed, failed)`; a record kept before it
existed loads with zero counts. `orbit batch status <name>` prints it after the batch's line when
the batch has a hub:

```
bug-sweep · running · 37/100 done · 4 running · 2 stuck
handoffs: 12 landed · 1 failed · 3 queued
```
