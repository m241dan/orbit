---
type: concept
title: Knowledge sweeps
description: How every fifty commits the knowledge reviewer reads every concept and plan of the docs bundle, and what the sweep leaves of the knowledge review's commit and rotation.
covers:
  - src/orbit/agent/domain/knowledge.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/external/triggers/knowledge-sweep.md
  - src/orbit/agent/external/skills/review-knowledge/SKILL.md
---

# Knowledge sweeps

Every 50 commits by default (the `knowledge-sweep` trigger's `every`), counting your own and the
planner's commits, not those of suggested tasks, the `knowledge-sweep` trigger queues a
`knowledge-reviewer` task (its origin `knowledge-sweep`) in a read-only snapshot of the latest
commit, under the **knowledge-review** tab. Where a [knowledge review](knowledge-reviews.md) reads
the concepts the changes since its last one touched and a rotating sample, the sweep reads every
one, asking the same question through the same `review-knowledge` skill: does the docs bundle say
what the code does?

Its task, from `knowledge-sweep.md`, lists after the tasks still queued every concept and plan the
commit tracks under `docs/`, one path per line, sorted, under `Every concept (read each):`; a file
whose front matter orbit couldn't read is listed with why (`docs/a.md (unreadable: its front matter
has no type)`). That list is the `{all_concepts}` variable (see
[Template variables](../triggers/variables.md)), read at the commit through git as a knowledge
review reads its concepts; in a repository whose `docs/` has no front matter, or when git can't
read the bundle, it's empty.

A sweep also checks every plan left `in-progress`. A plan whose every decision the code shows built
is a finding, its fix marking the plan `done`; any other plan is left alone, so a plan whose
remaining tasks were dropped stays `in-progress` until a sweep finds it built.

Like the knowledge review it's held back by `bundle-present` while the commit doesn't track
`docs/index.md`, staying due, and waits while suggested tasks or reviews are pending, as
`suggestions-pending` says (see [Guards](../triggers/guards.md)). Its trigger sets `manual = true`
and `label = "Knowledge sweep"`: `ctrl+u` (or `FireTrigger` with `knowledge-sweep`) fires it at
once, a sweep of the base branch's latest commit, its count starting again, as the
[knowledge review](knowledge-reviews.md) is fired by hand.

## Booked as a super review

Its task forms a review of kind `super`, so once it has ended with findings, `super-merge-pass`
files their fixes at the end of the queue, as it does a super review's (see
[Super reviews](super-reviews.md) and [The merge pass](merge-pass.md)). When it falls due on the
same landing as the knowledge review or the super review, each is a review of its own.

## Apart from the knowledge review

The sweep keeps the commit it last reviewed under its own trigger's name, so the knowledge review's
since-commit doesn't move: the next knowledge review still lists every commit and changed file
since its own last one. Its template names no `{concept_sample}`, so it samples nothing and leaves
the concept rotation where it was: the next knowledge review samples as it would have without it.

The [OKF bundle plan](../plans/00052-feature-okf-bundle.md) records why the bundle is kept in step
with the code this way.
