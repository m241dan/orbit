---
type: concept
title: Super reviews
description: How every ten commits three super-review lenses read the whole codebase, what their task lists, how the sample of files rotates, and their verdicts on the fixes of their own findings.
covers:
  - src/orbit/agent/domain/review_sample.py
  - src/orbit/agent/application/review_count.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/external/triggers/super-review.md
  - src/orbit/agent/external/instructions/super-lens-reviewer.md
---

# Super reviews

Every 10 commits by default (the `super-review` trigger's `every`, or `super_review_every`, its
alias for this version; see
[Changing and adding triggers](../triggers/configuring.md)), counting your own and the
planner's commits, not those of suggested tasks, the `super-review` trigger reviews the **whole
codebase** at the latest commit through three **super-review lenses**, one agent each: from one
firing and one rendering of its template, it queues a task for each of the roles it lists, the
`style-reviewer`, `drift-reviewer` and `scaling-reviewer` (Opus by default; their origin
`super-review`), each in a read-only snapshot of that commit, under the **super-review** tab.

## What the lenses read

Starting from the project's shape, its configuration, layout and guidance, each reads the
commits since the last super review and a rotating sample of other code files (below), with the
concepts covering them, found by searching the concepts' `title:` and `description:` lines before
any index (see [Finding concepts](../planning/plan-records.md#finding-concepts)), through its
one lens skill, `review-style`, `review-drift` or `review-scaling`, each asking what has built up
across commits (see [Orbit's skills](../skills/shipped.md)), and reports findings with `report_finding`,
each labelled with the kind of mistake behind it, as a per-commit lens does (see
[Lens reviews](lens-reviews.md)), rather than filing tasks. Where
code and a concept disagree, the concept is the suspect, unless the code contradicts a decision a
plan in `docs/plans/` records (`done` or `in-progress`), when the code is.

## One review, one merge pass

The three tasks form one review, of kind `super`: once they have all ended, the `super-merge-pass`
trigger queues the merge pass, from the same `merge-pass.md` and under the **super-review** tab
beside them, which checks and groups their findings and files up to `super_review_suggestions`
tasks (default 10) from them, its `{cap}`, dismissing the rest (see [The merge pass](merge-pass.md)).
Those form a batch at round 1 and carry on like any other review's (see
[Batches and rounds](batches.md)). A disabled lens reviewer is left out, so with the
`drift-reviewer` disabled a super review queues two tasks. `ctrl+g` fires the trigger by hand,
queuing them straight away, and restarts the count; before the repository's habitat is proven,
it's refused with `habitat_not_ready`, as a review's trigger is never exempt (see [Work refused before a proven habitat](../habitats/bootstrap.md#work-refused-before-a-proven-habitat)).
A project file that still overrides
`roles.super-reviewer` is refused as it loads: `super-reviewer is now style-reviewer,
drift-reviewer and scaling-reviewer.`

When that batch is reviewed, `super-fix-review` queues each super lens that raised one of its
findings (see [Batches and rounds](batches.md)), and each is briefed with its own findings the
batch fixed and gives each a verdict with `verify_finding`, `resolved` or `unresolved`, as a
per-commit lens does, without a proof, since the super review's findings aren't proved (see
[Lens reviews](lens-reviews.md#verdicts-on-your-own-findings)); its `complete_task` is refused
until each has one. An unresolved one reopens the finding for that batch's merge pass.

## What its task lists

A super review's task lists, after the tasks still queued, the subjects of the commits since the
last super review (every one, oldest first, after the commit that review reviewed up to its own)
under `Commits since the last super review:`, then the files they changed under `Files they
changed:` (sorted, the first 100 named and the rest counted); the first super review in a
repository, or one with nothing landed since the last, lists neither, and one whose lists git can't
give goes ahead without them.

It then lists, under `Sampled files (read these too):`, a sample of up to `super_review_sample`
other code files (default 10; 0 for none), sorted: files git tracks at the reviewed commit with a
source extension (`.py`, `.pyi`, `.c`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`, `.rs`, `.go`,
`.java`, `.kt`, `.js`, `.jsx`, `.ts`, `.tsx`, `.cs`, `.swift` or `.rb`), within the `[[skills]]`
paths when any are mapped (see [Mapping paths to skills](../skills/mapping.md)), and not among the files the
commits since changed, so the rest of the code comes up for review too; with none eligible, or when
git can't list the files, there's no sample.

The sample rotates, so every code file is read before any is read again: files never sampled come
first, then those sampled by the earliest super review, picking at random among files sampled by
the same one; a file git no longer tracks is forgotten.

## The count

The count, the commit the last super review reviewed, and which super review last sampled each file
belong to the repository rather than to a session, so they carry on across sessions and restarts. A
super review that falls due waits while suggested tasks (or reviews) are pending or running, as its
`suggestions-pending` guard says; it comes with your next commit once none is. A knowledge review,
booked as a super review, keeps a count of its own and moves none of this (see
[Knowledge reviews](knowledge-reviews.md)).

The [lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md)
records why the super review is three lenses whose findings go through the merge pass.
