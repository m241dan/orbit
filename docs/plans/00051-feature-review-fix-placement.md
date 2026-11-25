---
type: plan
title: Review-fix placement requirements
status: done
date: 2026-11-25
---

# Review-fix placement requirements

The decisions and plan for where the tasks a review's merge pass files go on the board, so fixes
run against code close to what was reviewed.

## Goal

Today a merge pass files its tasks at the end of the queue, so they wait behind the rest of a
plan and their prompts go stale. A trigger now says where the tasks its merge pass files go:
`place = "next"` puts them right after the running task, `place = "end"` keeps today's behaviour.
Per-commit reviews' fixes go next; super reviews' fixes go to the end.

## Behaviour

1. This lands as its own plan, before the OKF bundle (`docs/plans/00052-feature-okf-bundle.md`);
   over inside that plan (one long plan mixing two concerns) and after it (knowledge fixes go
   stale meanwhile).
2. A trigger takes `place = "next" | "end"` for the tasks its merge pass files. The shipped
   `merge-pass` trigger (commit, batch and set reviews) is `next`; `super-merge-pass` is `end`;
   over always next (sweeps' fixes would hold plans up) and blocking fixes only next (normal
   fixes still go stale).

## Edge cases

3. 1. One merge pass files several tasks: right after the running task, in the order filed (most
      severe first).
   2. Fixes from an earlier review are still queued when a new review files more: the new ones go
      behind the earlier fixes, still ahead of every other pending task.
   3. Nothing is running (between tasks, or held with `ctrl+s`): ahead of the first pending task;
      whether the run starts follows today's rules.
   4. The running task is itself a fix: after it, behind any fixes already queued.
   5. The planner's drafts are on the board: the fixes go ahead of them too.
   6. You move or remove a fix afterwards: allowed as for any task; later fixes go behind the
      remaining queued fixes.
   7. A fallback fix (❗, inserted right after a failed task): unchanged.
   8. `place` is neither `next` nor `end`: a load error, `triggers.merge-pass.place must be
      "next" or "end".`
   9. `place` on a trigger whose tasks can't suggest: accepted, no effect.
   10. A trigger without `place`: `end`, today's behaviour, so project triggers keep it.
   11. A session saved with fixes already queued: they stay where they are.

## Decided for the user

4. "Fixes already queued" are the pending review suggestions (tasks with a review batch) at the
   front of the pending queue, derived from the board rather than stored, so the session format
   doesn't change.
5. The `place` that applies is that of the suggesting merge pass's own trigger, its origin.
6. Blocking fixes that hold merges still go first, as today.

## How it will be built

1. Write this record.
2. Place review fixes by trigger: `Trigger.place`, `TaskBoard.add_suggestion_next`, `merge-pass`
   set to `next` and `super-merge-pass` to `end`, the README and the reference config.
