---
type: concept
title: Reviews orbit queued
description: Which tasks orbit books as reviews, how they share one review's batch and cap, and how the review lane runs tasks of other kinds.
covers:
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/domain/suggestions.py
---

# Reviews orbit queued

The reviews orbit queued, each task it booked as a review, can't be edited: remove one instead. A
trigger's task is booked as a review when it reviews what orbit picked: the commits that landed,
or the work of a planned or owner-added task committed waiting behind a merge hold (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)), for the triggers
`review-rounds` guards, or the codebase, for any `commits` trigger, a project's own
included, whatever role its task is for, an `auditor`'s too. A `reviewer` task from a trigger on
another event, such as `task_finished`, reviews nothing orbit picked, so it isn't booked: it can be
edited, a draft included, and can't suggest tasks, as a review you add can't.

## One review, one batch

The tasks one review queues are booked into it together: those the triggers `review-rounds` guards
queue for one landing or one batch, which may be any number of triggers, of any roles, or those one
`commits` firing queues. They share the review's one batch and its one cap (see
[Batches and rounds](batches.md)), any of them holding `suggest_task` suggests into it, and it keeps
filling until they have all ended. The shipped lens reviewers review by lens this way, as a
project's own roles can (see [Findings](findings.md)).

## Draft suggestions

A review whose role sets `suggestions = "draft"` (see
[A role's fields](../configuration/role-fields.md)) has each `suggest_task` suggestion added as a
draft task, replying `Added as draft task 12 for the user to accept.`, rather than queued (`Queued as task 12.`, every built-in role's way but the [lessons writer](lessons.md)'s). The draft
joins the review's batch at its round all the same, counts against the review's cap and is checked
for repeats as a queued suggestion is, and the findings a merge pass names are filed into it.
Nothing runs until you accept it. It keeps the batch open, as any of the batch's tasks does, until
you accept it and it has ended; accepted, it runs as a queued suggestion would, and the batch is
reviewed once its tasks have all ended. Removing it takes it out of the batch, as removing a
suggestion does, so a batch holding nothing else closes, as a review that suggested nothing does.

A drafting merge pass's blocking task is the exception to where a draft goes: it's added first on
the task list, in the batch of its own a fix gets, and holds merges until you accept it and a review
shows it fixed (see [Blocking findings](blocking-findings.md#the-fix)). Every other draft goes at
the end, and a `queued` role's suggestions go where they always have: a fix first, the rest next or
last as the review's trigger places them.

A saved session keeps each booking: the review's job, its batch and the template its prompt
renders from. One saved with only a job or only a batch opens as it was saved. Pruning forgets a
booking's job and batch once its batch has closed and its task can't run again, and keeps its
template, which goes when the review ends or its task is removed. A booking saved with only a job
has no batch to keep it, so its job is forgotten at the first prune, whatever its task's state.

## What a review names

A task booked as a review names the tasks it reviews, by id, in its `reviewed`: the task that
landed the commit, for a single commit's review, or the batch's tasks that landed commits, in task
order, for a batch's. A merge pass names its review's, and so does a [prover](provers.md). A super review, a knowledge review and the
review of a set's report review no particular task, so they name none, nor does a trigger's task
orbit didn't book. A task booked before orbit kept this names none (see
[Tasks](../protocol/tasks.md)).

## The review lane

Reviews run in the review roles' lane, `review`, which starts its tasks by itself: a `reviewer`
task you add starts there at once too, in its role's `workspace` (by default a fresh read-only
snapshot of the base commit), as it has no commit to review. A task of another role in that lane,
such as an `auditor` with `lane = "review"`, runs there as in any other lane rather than as a
review: in its role's `workspace`, shown as a task running in a lane of its own, and ending as
`Stopped by you` if you stop it.

Booked as a review, though, as a `commits` trigger's task is, such a task ends its batch as it
ends, as a review does, in that lane or in the work lane: whether it completes, lands a commit,
fails or is stopped, the suggestions it made run, and the batch is reviewed once they've all
finished, or closed if it suggested nothing. One its runtime's usage limit or an outage stopped is
left to run again, its batch still open for it.

A booked review runs at the commit it reviews, the last of its commits, not at the base's latest:
in a fresh read-only checkout of that commit, unless its role's `workspace` is `copy`, when it gets
a fresh writable copy at that commit instead, whose changes stay in it (`enter_review_place`). Either
is dropped when the run ends, however it ends; one that can't be made ends the task in error, and
one that can't be dropped is reported while the run's result stands. A review booked for held
work names the held commit until that work lands, and the commit it landed as from then on, for
the review, its merge pass and its provers alike; one whose held checkout can't be made because the
commit is gone reads the landed commit if the work has landed, and otherwise ends in error as any
checkout failure does. A review booked for held work whose task ran again since, as its recipe's
base moved, stays at the commit it read, and the rerun's commit gets a review of its own. The
commit a piece of held work's review was booked at is saved with that waiting piece, so a rerun
booked before a restart and landing after it moves only its own review to the landed commit; work
saved before orbit kept that commit moves every commit review of its task as it lands. Held work that
doesn't land leaves its booked review to close once its own tasks end. Every built-in review role's
workspace is `snapshot` but the [prover](provers.md)'s, which is `copy`. A role that's gone by then gets the read-only checkout.

Reviews need a git repository, and the review roles in a lane of their own; `--no-review` turns them
off, and a `reviewer` task you add then runs in its lane as any other role's task does, in its
role's `workspace`.
