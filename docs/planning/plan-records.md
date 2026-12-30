---
type: concept
title: Plan records and the docs bundle
description: The numbered plan record each plan writes in docs/plans, how tasks point at it, how a taken number moves, and how plans keep the docs bundle true.
covers:
  - src/orbit/agent/external/instructions/planner.md
  - src/orbit/agent/external/instructions/coder.md
  - src/orbit/agent/external/instructions/experimenter.md
  - src/orbit/agent/external/instructions/habitat-builder.md
  - src/orbit/agent/external/instructions/lens-reviewer.md
  - src/orbit/agent/external/instructions/lessons-writer.md
  - src/orbit/agent/external/instructions/overview-writer.md
  - src/orbit/agent/external/instructions/prover.md
  - src/orbit/agent/external/instructions/reviewer.md
  - src/orbit/agent/external/instructions/super-lens-reviewer.md
  - src/orbit/agent/application/record_moves.py
  - src/orbit/agent/domain/records.py
---

# Plan records and the docs bundle

## The plan's record

Every plan's first task writes the plan's record: a numbered requirements document in
`docs/plans/`, one above the highest number there, named like
`docs/plans/00001-feature-dark-mode.md`, with the decisions you confirmed and the tasks that carry
them out. It opens with front matter (`type: plan`, `title`, `status: in-progress`, `date`), and
the same task lists it in `docs/plans/index.md` and adds a line to `docs/log.md`, creating either when it's missing. Every plan's last task sets its
`status: done`; when a plan is replaced, the replacement plan's last task does, and no task other
than the first and the last touches the record, but one changing the declared interface, which
updates that section. Every other task's prompt opens with `Plan: docs/plans/<file>`
pointing at it, so coders and reviewers read the same record (see
[Lens reviews](../reviews/lens-reviews.md)).
A record also declares the plan's interface, the commands, events, CLI and signatures its
hidden scenarios may call and, when it has scenarios, how a test brings the system up to the
state they start from and down again: the entry point, every part it needs, their order with any
start step, what must be true first, the project's test helpers that build them and the
signatures a scenario calls. It lists each scenario's title and Given/When/Then sentence; each
task's Done part cites the sentences it helps deliver (see
[The planner's scenario lines](../verification/scenarios.md#the-planners-scenario-lines)).
The scenario writer queued beside a phase is given the record's text from the first task's
prompt, since on a plan's first phase the record hasn't landed in its copy (see
[Hidden scenarios](../verification/scenarios.md#the-scenario-writer)).

## The docs bundle

The planner reads the concepts of the project's docs bundle the goal touches before asking
anything (found as below), and each task names the concepts it updates or creates, so the
bundle describes what's built as each task lands. A project with no `docs/index.md` gets one
bootstrapped by its next plan: after the record, a survey of the code, a task per area writing its
concepts from the code, then the root index linking the areas and the plans index (with no code
yet, only the root `index.md`), the record's task having already created `docs/log.md`; the planner asks first whether docs of another shape the project already has are
converted into the bundle or kept beside it. Coders keep the concepts their change affects true,
each with front matter `type: concept`, `title`, `description` and `covers` (globs of the code it
describes), and add a dated line to `docs/log.md`.

## Finding concepts

Every agent that reads the bundle, the planner, the coder, the experimenter, the lens and super
lens reviewers, the overview writer, the merge pass, the knowledge reviewer, the habitat
builder, the prover and the lessons writer, is told the same recipe, worded for any project:
search the `title:` and `description:` lines of the bundle's front matter with the agent's own
search tool, case-insensitively, for a regex of two or three alternative words, such as
`^(title|description):.*(fix|placement)` in `docs`, read only the files that match, and browse
`docs/index.md` and the area indexes only when nothing matches. No agent starts by browsing the
indexes. Of the per-commit lens reviewers, only the fit lens reads the concepts covering the
changed code (see [Lens reviews](../reviews/lens-reviews.md)).

## When a record's number is taken

A task's record keeps its number unless another record has taken it by the time the task runs,
such as one planned in another session: orbit then gives the record the next free number, in that
task and in every task that names it and hasn't completed, and says so. The planner hears the new
path ahead of its next prompt, even after a switch or a restart, as the session saves what it's
still to hear. Orbit keeps each move in the store, so a task in any session that still names the
old path is pointed at the record where it's written, or else where the move took it, or where the
other tasks on the board name it.

The [OKF bundle plan](../plans/00052-feature-okf-bundle.md) records how the docs became a bundle.
