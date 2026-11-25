---
type: concept
title: Where fixes go
description: Where the tasks a merge pass files go on the board, next after the running task or at the end, as its trigger's place says.
covers:
  - src/orbit/agent/domain/board.py
  - src/orbit/agent/domain/triggers.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/external/triggers/triggers.toml
---

# Where fixes go

Each task a [merge pass](merge-pass.md) files is placed where its trigger's `place` says: the
`place` of the merge pass's own trigger, its origin.

`merge-pass` files with `place = "next"`, so the fixes run against code close to what was
reviewed: right after the running task, in the order filed, behind any review suggestions already
queued at the front, and ahead of every other pending task and the planner's drafts; with nothing
running, ahead of the first pending task. Only the suggestions at the front count: a fix you moved
behind the plan's tasks doesn't hold a new one back.

`super-merge-pass` files with `place = "end"`, at the end of the queue, as a merge pass of your own
does unless its trigger sets `place` (see [A trigger's fields](../triggers/fields.md)). A `place` other
than `next` or `end` is refused as the configuration loads, and on a trigger whose tasks can't
suggest it has no effect.

A blocking task that holds merges goes first either way (see
[Blocking findings](blocking-findings.md)), and a fallback fix still goes right after the task it
fixes (see [Fixing failed checks](../verification/fixes.md)). Fixes already queued in a saved
session stay where they are.

The [review-fix placement plan](../plans/00051-feature-review-fix-placement.md) records the
requirements.
