---
type: concept
title: Lens reviews
description: How every landed commit is reviewed through six lenses, one agent each, side by side in the review lane, and what each lens reviewer reads.
covers:
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/domain/reviews.py
  - src/orbit/agent/external/triggers/triggers.toml
  - src/orbit/agent/external/triggers/lens-review.md
  - src/orbit/agent/external/instructions/lens-reviewer.md
  - src/orbit/agent/external/skills/review-*/SKILL.md
---

# Lens reviews

Every commit from one of your tasks that merged into the base is reviewed in the background while
the next task runs (one that couldn't be merged isn't, and doesn't count toward a
[super review](super-reviews.md)). Each review looks at the change through six **lenses**, one
agent each: the `fit-review`, `bugs-review`, `tests-review`, `logic-review`, `security-review` and
`performance-review` triggers each queue a task for their lens reviewer, `fit-reviewer`,
`bugs-reviewer`, `tests-reviewer`, `logic-reviewer`, `security-reviewer` and
`performance-reviewer` (they show in the task list, each with its trigger as its origin, and their
agents share the **review** tab), carrying the commit's diff, from the `lens-review.md` template
(see [The built-in triggers](../triggers/built-in.md)).

## Side by side in the review lane

Orbit runs each in a read-only snapshot of that commit, side by side in the review lane: up to
`review_slots` (default 3, set in `.orbit/config.toml`) of the review lane's tasks run at once,
lens reviews, merge passes and super reviews alike, each taking a slot as one frees up, in the
order they wait on the board, and a lens review of one commit may run beside one of the next.
Cancelling one stops only it; a runtime's usage limit or outage leaves the task it stopped to run
again, lets the others running finish and starts no other on that runtime until the pause ends;
and `review_slots = 1` runs them one at a time. The review lane's tasks,
lens reviews, super reviews and merge passes alike, wait on the board until the repository's
habitat is proven, as only the planner's and the habitat builder's work starts before then (see
[Work refused before a proven habitat](../habitats/bootstrap.md#work-refused-before-a-proven-habitat)).

## What a lens reviewer reads

A lens reviewer judges the change against its task's prompt and, when the prompt opens with
`Plan: <path>`, against that plan's record (see
[Plan records and the docs bundle](../planning/plan-records.md)), looking only through its lens
skill (`review-fit`, `review-bugs`, `review-tests`, `review-logic`,
`review-security` or `review-performance`, each saying what it looks for and what blocks; see
[Orbit's skills](../skills/shipped.md)).

Only the fit lens reads the concepts whose `covers` include the changed code, rather than the
README, and checks the change kept them true; `review-fit` has it find them by grepping the
concepts' `title:` and `description:` lines or by matching their `covers` globs against the
changed files. Every other lens reads a concept only when a finding depends on what the code is
meant to do, found with the same grep (see
[Finding concepts](../planning/plan-records.md#finding-concepts)).

## Findings, not tasks

It files no tasks: it reports each problem worth fixing with `report_finding`, a title, a body
saying where it is, the scenario that shows it and why it matters, and the kind of mistake behind
it, its cause rather than its symptom, labelled from the kinds its instructions list (see
[Findings](findings.md)), and a lens that finds nothing
reports nothing (see [Findings](findings.md)). Only the `bugs-reviewer` and the
`security-reviewer` may report a finding as `blocking`, as their lens skills define it
(`blocking_findings = true`); the others report every finding as `normal`. The `bugs-reviewer`,
`logic-reviewer`, `security-reviewer` and `tests-reviewer` are marked `provable`, the lenses whose
findings a [prover](provers.md) reproduces in a project with task checks. Once all its lenses
have ended, and the provers queued for their findings, the [merge pass](merge-pass.md) decides
their findings.

Only the fit lens reviews every commit; the others review only commits that change code (see
[Reviewing only code changes](code-changes-only.md)).

The [lens reviews and schedules plan](../plans/00042-feature-lens-reviews-and-schedules.md) records
why each lens is an agent of its own.
